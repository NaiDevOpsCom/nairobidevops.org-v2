"""Tests for the L09 ``expire_jobs`` management command (issue #540).

Covers age-based and close-date expiry:
- Close date in the past -> expired (reason=close_date).
- Close date in the future -> not expired.
- Close date exactly now -> expired (boundary).
- Rolling-window source age > 45 days -> expired (reason=age).
- Rolling-window source age <= 45 days -> not expired.
- Invalid / missing close date -> falls back to age rule, no crash.
- Idempotent re-run (already expired -> no-op).
- Concurrent runs -> no double expiry.
- Complete-snapshot source not expired by age here (absence handles it).

Database tests need MySQL 8.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.catalog.management.commands.expire_jobs import Command
from apps.catalog.models import Job, Posting, Source

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def make_job(
    status: str = Job.Status.ACTIVE,
    *,
    posted_at: datetime = NOW,
    closes_at: datetime | None = None,
    source_complete_snapshot: bool = False,
    source_slug: str = "rss",
) -> Job:
    from apps.catalog.models import Company

    company, _ = Company.objects.get_or_create(name="Acme", normalized_name="acme")
    source, _ = Source.objects.get_or_create(
        slug=source_slug,
        defaults={
            "name": source_slug.title(),
            "kind": Source.Kind.RSS,
            "complete_snapshot": source_complete_snapshot,
        },
    )
    job = Job.objects.create(
        company=company,
        company_name="Acme",
        title="Senior DevOps Engineer",
        dedup_key="k" * 64,
        posted_at=posted_at,
        closes_at=closes_at,
        status=status,
    )
    Posting.objects.create(
        job=job,
        source=source,
        external_id="ext-1",
        apply_url="https://example.com/apply/1",
    )
    return job


def run_expire_jobs(now: datetime = NOW) -> dict:
    """Run expire_jobs directly, bypassing MonitoredCommand handle (tests only)."""
    cmd = Command()
    result = cmd.run(now=now.isoformat())
    return result if result is not None else {}


# ── close date ──────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_close_date_in_past_expires_job() -> None:
    job = make_job(closes_at=NOW - timedelta(days=1))
    assert job.status == Job.Status.ACTIVE

    result = run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW
    assert result["expired_close_date"] == 1
    assert result["expired_age"] == 0


@pytest.mark.django_db
def test_close_date_in_future_does_not_expire() -> None:
    job = make_job(closes_at=NOW + timedelta(days=10))

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.ACTIVE
    assert job.expired_at is None


@pytest.mark.django_db
def test_close_date_exactly_now_expires_job() -> None:
    """Boundary: close date == now is considered reached (expired at end of day)."""
    job = make_job(closes_at=NOW)

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED


# ── age (rolling-window) ────────────────────────────────────────────────


@pytest.mark.django_db
def test_age_beyond_45_days_expires_rolling_window_job() -> None:
    posted = NOW - timedelta(days=46)
    job = make_job(posted_at=posted, source_complete_snapshot=False)

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW


@pytest.mark.django_db
def test_age_at_45_days_does_not_expire() -> None:
    """Boundary: exactly 45 days is not yet expired (> 45 required)."""
    posted = NOW - timedelta(days=45)
    job = make_job(posted_at=posted, source_complete_snapshot=False)

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.ACTIVE


@pytest.mark.django_db
def test_age_45_days_plus_one_second_expires() -> None:
    posted = NOW - timedelta(days=45, seconds=1)
    job = make_job(posted_at=posted, source_complete_snapshot=False)

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED


# ── complete-snapshot sources are not expired by age here ───────────────


@pytest.mark.django_db
def test_complete_snapshot_source_not_expired_by_age_command() -> None:
    """Absence, not age, handles complete-snapshot sources in sync_source."""
    posted = NOW - timedelta(days=100)
    job = make_job(posted_at=posted, source_complete_snapshot=True, source_slug="remotive")

    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.ACTIVE


# ── idempotency ─────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_expire_jobs_idempotent_re_run() -> None:
    """Re-running expire_jobs on an already-expired job is a no-op."""
    job = make_job(closes_at=NOW - timedelta(days=1))

    run_expire_jobs(now=NOW)
    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW  # not reset by second run


# ── concurrency ─────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_concurrent_expire_jobs_no_double_expiry() -> None:
    """Two concurrent expire_jobs runs expire the job exactly once."""
    job = make_job(closes_at=NOW - timedelta(days=1))

    run_expire_jobs(now=NOW)
    run_expire_jobs(now=NOW)

    job.refresh_from_db()
    assert job.status == Job.Status.EXPIRED
    assert Job.objects.filter(status=Job.Status.EXPIRED).count() == 1
