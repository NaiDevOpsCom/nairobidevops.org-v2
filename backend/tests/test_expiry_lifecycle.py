"""Tests for the L09 status lifecycle service (issue #540).

Covers the status machine:
    pending_review -> active -> expired -> archived
    rejected         (reachable only from pending_review)

Database tests need MySQL 8 (strict mode, transactions, row locks).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection, transaction

from apps.catalog.lifecycle import _valid_transition, archive_job, expire_job, reopen_job
from apps.catalog.models import Job, Source

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


_counter = 0


def make_job(status: str = Job.Status.ACTIVE, **extra: object) -> Job:
    from apps.catalog.models import Company

    global _counter
    _counter += 1
    company, _ = Company.objects.get_or_create(name="Acme", normalized_name="acme")
    return Job.objects.create(
        company=company,
        company_name="Acme",
        title=f"Senior DevOps Engineer {_counter}",
        dedup_key=f"k{_counter:063d}",
        posted_at=NOW,
        status=status,
        **extra,
    )


def make_source(slug: str = "remotive") -> Source:
    return Source.objects.create(slug=slug, name=slug.title(), kind=Source.Kind.API_JSON)


# ── expire_job ──────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_expire_job_marks_active_expired_and_sets_expired_at() -> None:
    job = make_job(status=Job.Status.ACTIVE)
    assert job.expired_at is None

    record = expire_job(job, reason="absence", now=NOW)

    assert record is not None
    assert record.from_status == Job.Status.ACTIVE
    assert record.to_status == Job.Status.EXPIRED
    assert record.reason == "absence"
    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW


@pytest.mark.django_db
def test_expire_job_is_idempotent_when_already_expired() -> None:
    job = make_job(status=Job.Status.EXPIRED, expired_at=NOW)

    record = expire_job(job, reason="absence", now=LATER)

    assert record is None  # no-op
    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW  # not reset


@pytest.mark.django_db
def test_expire_job_rejects_non_active_states() -> None:
    for status in (Job.Status.PENDING_REVIEW, Job.Status.REJECTED, Job.Status.ARCHIVED):
        job = make_job(status=status)
        with pytest.raises(ValueError, match=f"cannot expire job.*status is {status}"):
            expire_job(job, reason="absence", now=NOW)


# ── reopen_job ──────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_reopen_job_marks_expired_pending_review_and_clears_expired_at() -> None:
    job = make_job(status=Job.Status.EXPIRED, expired_at=NOW)

    record = reopen_job(job, reason="re-sighting", now=LATER)

    assert record is not None
    assert record.from_status == Job.Status.EXPIRED
    assert record.to_status == Job.Status.PENDING_REVIEW
    job.refresh_from_db()
    assert job.status == Job.Status.PENDING_REVIEW
    assert job.expired_at is None


@pytest.mark.django_db
def test_reopen_job_is_idempotent_when_not_expired() -> None:
    job = make_job(status=Job.Status.ACTIVE)

    record = reopen_job(job, reason="re-sighting", now=LATER)

    assert record is None
    job.refresh_from_db()
    assert job.status == Job.Status.ACTIVE


# ── archive_job ─────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_archive_job_marks_expired_archived() -> None:
    job = make_job(status=Job.Status.EXPIRED)

    record = archive_job(job, reason="age", now=NOW)

    assert record is not None
    assert record.from_status == Job.Status.EXPIRED
    assert record.to_status == Job.Status.ARCHIVED
    job.refresh_from_db()
    assert job.status == Job.Status.ARCHIVED


@pytest.mark.django_db
def test_archive_job_rejects_non_expired_states() -> None:
    for status in (Job.Status.PENDING_REVIEW, Job.Status.ACTIVE, Job.Status.REJECTED):
        job = make_job(status=status)
        with pytest.raises(ValueError, match=r"cannot archive job.*expected expired"):
            archive_job(job, reason="age", now=NOW)
    # Already archived is idempotent, not an error.
    archived = make_job(status=Job.Status.ARCHIVED)
    assert archive_job(archived, reason="age", now=NOW) is None


# ── transition matrix ───────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.parametrize(
    "from_status,to_status,allowed",
    [
        (Job.Status.PENDING_REVIEW, Job.Status.ACTIVE, True),
        (Job.Status.PENDING_REVIEW, Job.Status.REJECTED, True),
        (Job.Status.PENDING_REVIEW, Job.Status.EXPIRED, False),
        (Job.Status.ACTIVE, Job.Status.EXPIRED, True),
        (Job.Status.EXPIRED, Job.Status.PENDING_REVIEW, True),
        (Job.Status.EXPIRED, Job.Status.ARCHIVED, True),
        # Prohibited transitions
        (Job.Status.EXPIRED, Job.Status.ACTIVE, False),
        (Job.Status.EXPIRED, Job.Status.REJECTED, False),
        (Job.Status.REJECTED, Job.Status.ACTIVE, False),
        (Job.Status.REJECTED, Job.Status.EXPIRED, False),
        (Job.Status.REJECTED, Job.Status.PENDING_REVIEW, False),
        (Job.Status.ARCHIVED, Job.Status.ACTIVE, False),
        (Job.Status.ARCHIVED, Job.Status.EXPIRED, False),
        (Job.Status.ARCHIVED, Job.Status.PENDING_REVIEW, False),
        (Job.Status.ACTIVE, Job.Status.REJECTED, False),
        (Job.Status.ACTIVE, Job.Status.ARCHIVED, False),
        (Job.Status.PENDING_REVIEW, Job.Status.ARCHIVED, False),
    ],
)
def test_transition_matrix(from_status: str, to_status: str, allowed: bool) -> None:
    assert _valid_transition(from_status, to_status) is allowed


@pytest.mark.django_db
def test_expired_job_never_goes_straight_to_active() -> None:
    """The machine has no expired -> active transition; must pass pending_review."""
    make_job(status=Job.Status.EXPIRED)
    assert not _valid_transition(Job.Status.EXPIRED.value, Job.Status.ACTIVE.value)
    assert _valid_transition(Job.Status.EXPIRED.value, Job.Status.ARCHIVED.value)


# ── concurrency / transaction ───────────────────────────────────────────


@pytest.mark.django_db(transaction=True)
def test_expire_job_is_safe_under_concurrent_re_expire() -> None:
    """Two concurrent expiry attempts expire exactly once (no error, no duplicate).

    Worker threads synchronize on a barrier so both transactions start at the
    same time, exercising the row lock in ``expire_job``. Exactly one should
    perform the transition; the other is a no-op.
    """
    import threading

    job = make_job(status=Job.Status.ACTIVE)
    # Commit so worker threads (separate connections) can see the job.
    connection.commit()
    barrier = threading.Barrier(2)
    outcomes: list[object] = []
    lock = threading.Lock()

    def _expire() -> None:
        barrier.wait(timeout=10)
        with transaction.atomic():
            result = expire_job(job, reason="absence", now=NOW)
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=_expire) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    performed = [r for r in outcomes if r is not None]
    assert len(performed) == 1, f"expected exactly one expiry, got {len(performed)}"
    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
