"""Tests for the L08B deduplication stage.

Database tests use MySQL 8 because the dedupe rules rely on the Posting unique
constraint, row locks and transactions.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from django.db import OperationalError, close_old_connections, connection

from apps.catalog.models import Company, Job, Posting, Source
from apps.ingest import dedupe
from apps.ingest.dedupe import DedupeAction, DedupeResult, finalize_seen_postings, record_job
from apps.ingest.pipeline import ProcessedJob, process
from apps.sources.models import NormalizedJob

POSTED_AT = datetime(2026, 12, 17, 8, 53, 56, tzinfo=UTC)
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def make_source(slug: str = "remotive") -> Source:
    return Source.objects.create(slug=slug, name=slug.title(), kind=Source.Kind.API_JSON)


def make_processed(**overrides: object) -> ProcessedJob:
    data: dict[str, object] = {
        "external_id": "1",
        "title": "Senior DevOps Engineer",
        "company_name": "Safaricom",
        "location": "Nairobi, Kenya",
        "url": "https://example.com/apply/1",
        "description": "Join our platform team.",
        "posted_at": POSTED_AT,
        "is_remote": True,
        "source_slug": "remotive",
        "tags": ["kubernetes", "terraform"],
        "salary_raw": "$75k - $95k monthly",
    }
    data.update(overrides)
    source_slug = str(data["source_slug"])
    result = process(NormalizedJob.model_validate(data), source_slug)
    assert isinstance(result, ProcessedJob)
    return result


def run_in_threads(
    workers: list[Callable[[], DedupeAction]],
) -> tuple[list[DedupeAction], list[str]]:
    """Run worker callables behind one barrier, closing each thread's DB connection."""
    outcomes: list[DedupeAction] = []
    errors: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(len(workers))

    def run(worker: Callable[[], DedupeAction]) -> None:
        try:
            start.wait(timeout=30)
            action = worker()
            with lock:
                outcomes.append(action)
        except BaseException as exc:  # pragma: no cover - only on failure
            with lock:
                errors.append(repr(exc))
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=run, args=(worker,)) for worker in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes, errors


# ── same source ─────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_repeat_sighting_updates_last_seen_and_resets_missing_runs() -> None:
    source = make_source()
    first = record_job(make_processed(external_id="1"), source, now=NOW)
    assert first.action == DedupeAction.NEW
    assert first.created_job is True and first.created_posting is True

    original_first_seen = NOW - timedelta(days=1)
    Posting.objects.filter(pk=first.posting.pk).update(
        missing_runs=2,
        gone_at=NOW,
        first_seen_at=original_first_seen,
    )

    later = NOW + timedelta(hours=3)
    second = record_job(
        make_processed(
            external_id="1",
            title="A different title on the same source",
            location="Berlin, Germany",
        ),
        source,
        now=later,
    )

    assert second.action == DedupeAction.SAME_SOURCE
    assert second.created_job is False
    assert second.created_posting is False
    assert second.job.pk == first.job.pk
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 1

    posting = Posting.objects.get(pk=first.posting.pk)
    assert posting.last_seen_at == later
    assert posting.missing_runs == 0
    assert posting.gone_at is None
    assert posting.first_seen_at == original_first_seen
    assert posting.job_id == first.job.pk
    assert Job.objects.get(pk=first.job.pk).title == "Senior DevOps Engineer"


@pytest.mark.django_db
def test_incomplete_run_does_not_reset_expiry_state() -> None:
    source = make_source()
    first = record_job(make_processed(external_id="1"), source, now=NOW)
    Posting.objects.filter(pk=first.posting.pk).update(missing_runs=2, gone_at=NOW)
    Job.objects.filter(pk=first.job.pk).update(
        status=Job.Status.EXPIRED,
        expired_at=NOW,
    )

    later = NOW + timedelta(hours=1)
    second = record_job(
        make_processed(external_id="1"),
        source,
        now=later,
        reset_expiry_state=False,
    )

    assert second.action == DedupeAction.SAME_SOURCE
    posting = Posting.objects.get(pk=first.posting.pk)
    job = Job.objects.get(pk=first.job.pk)
    assert posting.last_seen_at == later
    assert posting.missing_runs == 2
    assert posting.gone_at == NOW
    assert job.status == Job.Status.EXPIRED
    assert job.expired_at == NOW


@pytest.mark.django_db
def test_finalize_seen_postings_resets_expiry_and_reopens_expired_job() -> None:
    source = make_source()
    first = record_job(make_processed(external_id="1"), source, now=NOW)
    Posting.objects.filter(pk=first.posting.pk).update(missing_runs=2, gone_at=NOW)
    Job.objects.filter(pk=first.job.pk).update(
        status=Job.Status.EXPIRED,
        expired_at=NOW,
    )
    record_job(
        make_processed(external_id="1"),
        source,
        now=NOW + timedelta(hours=1),
        reset_expiry_state=False,
    )

    updated = finalize_seen_postings([first.posting.pk])

    assert updated == 1
    posting = Posting.objects.get(pk=first.posting.pk)
    job = Job.objects.get(pk=first.job.pk)
    assert posting.missing_runs == 0
    assert posting.gone_at is None
    assert job.status == Job.Status.PENDING_REVIEW
    assert job.expired_at is None


@pytest.mark.django_db
def test_repeat_sighting_reopens_expired_job_to_pending_review() -> None:
    source = make_source()
    first = record_job(make_processed(external_id="1"), source, now=NOW)
    Job.objects.filter(pk=first.job.pk).update(
        status=Job.Status.EXPIRED,
        expired_at=NOW,
    )

    repeat = record_job(
        make_processed(external_id="1"),
        source,
        now=NOW + timedelta(hours=1),
    )

    assert repeat.action == DedupeAction.SAME_SOURCE
    job = Job.objects.get(pk=first.job.pk)
    assert job.status == Job.Status.PENDING_REVIEW
    assert job.expired_at is None


@pytest.mark.django_db
@pytest.mark.parametrize("status", [Job.Status.REJECTED, Job.Status.ARCHIVED])
def test_closed_jobs_stay_closed_on_repeat_sighting(status: str) -> None:
    source = make_source()
    first = record_job(make_processed(external_id="1"), source, now=NOW)
    Job.objects.filter(pk=first.job.pk).update(status=status)

    repeat = record_job(
        make_processed(external_id="1"),
        source,
        now=NOW + timedelta(hours=1),
    )

    assert repeat.action == DedupeAction.SAME_SOURCE
    assert Job.objects.get(pk=first.job.pk).status == status


@pytest.mark.django_db
def test_running_the_same_fixture_twice_creates_no_duplicates() -> None:
    source = make_source()
    records = [
        make_processed(external_id="1"),
        make_processed(external_id="2", title="Platform Engineer", location="Kenya"),
    ]

    first_run = [record_job(record, source, now=NOW) for record in records]
    assert all(result.action == DedupeAction.NEW for result in first_run)
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2

    second_run = [record_job(record, source, now=NOW + timedelta(hours=1)) for record in records]
    assert all(result.action == DedupeAction.SAME_SOURCE for result in second_run)
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2
    assert all(
        posting.last_seen_at == NOW + timedelta(hours=1) for posting in Posting.objects.all()
    )


# ── cross source ────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_cross_source_match_attaches_posting_to_existing_job() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    first = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Nairobi, Kenya"),
        remotive,
        now=NOW,
    )
    second = record_job(
        make_processed(
            source_slug="weworkremotely",
            external_id="b1",
            location="Kenya",
            description="A different description from the second source.",
        ),
        wwr,
        now=NOW + timedelta(days=1),
    )

    assert first.action == DedupeAction.NEW
    assert second.action == DedupeAction.EXACT_MATCH
    assert second.created_job is False
    assert second.created_posting is True
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 2
    assert second.job.pk == first.job.pk
    assert second.job.slug == first.job.slug
    assert second.job.title == "Senior DevOps Engineer"
    assert second.job.company_name == "Safaricom"
    assert second.job.description == "Join our platform team."
    assert second.posting.job_id == first.job.pk
    assert set(second.job.postings.values_list("source__slug", flat=True)) == {
        "remotive",
        "weworkremotely",
    }


@pytest.mark.django_db
def test_cross_source_match_is_inclusive_at_the_14_day_boundary() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    first = record_job(
        make_processed(source_slug="remotive", external_id="a1"),
        remotive,
        now=NOW - timedelta(days=14),
    )
    second = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1"),
        wwr,
        now=NOW,
    )

    assert first.action == DedupeAction.NEW
    assert second.action == DedupeAction.EXACT_MATCH
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 2


@pytest.mark.django_db
def test_cross_source_match_does_not_attach_after_14_days() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    first = record_job(
        make_processed(source_slug="remotive", external_id="a1"),
        remotive,
        now=NOW - timedelta(days=14, seconds=1),
    )
    second = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1"),
        wwr,
        now=NOW,
    )

    assert first.action == DedupeAction.NEW
    assert second.action == DedupeAction.NEW
    assert second.job.pk != first.job.pk
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2


@pytest.mark.django_db
def test_cross_source_match_does_not_attach_to_a_future_dated_job() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    future = record_job(
        make_processed(source_slug="remotive", external_id="a1"),
        remotive,
        now=NOW + timedelta(seconds=1),
    )
    current = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1"),
        wwr,
        now=NOW,
    )

    assert future.action == DedupeAction.NEW
    assert current.action == DedupeAction.NEW
    assert current.job.pk != future.job.pk
    assert Job.objects.count() == 2


@pytest.mark.django_db
def test_same_source_distinct_external_ids_create_separate_jobs() -> None:
    source = make_source("remotive")

    first = record_job(make_processed(source_slug="remotive", external_id="a1"), source, now=NOW)
    second = record_job(make_processed(source_slug="remotive", external_id="b1"), source, now=NOW)

    assert first.action == DedupeAction.NEW
    assert second.action == DedupeAction.NEW
    assert second.job.pk != first.job.pk
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2


@pytest.mark.django_db
def test_cross_source_chooses_earliest_exact_candidate() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")
    other = make_source("other")

    first = record_job(
        make_processed(source_slug="remotive", external_id="a1"),
        remotive,
        now=NOW - timedelta(days=2),
    )
    # Temporarily close the first job so the second record creates a second
    # canonical job with the same dedup_key inside the 14-day window.
    Job.objects.filter(pk=first.job.pk).update(status=Job.Status.REJECTED)
    second = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1"),
        wwr,
        now=NOW - timedelta(days=1),
    )
    assert second.action == DedupeAction.NEW
    assert second.job.pk != first.job.pk
    Job.objects.filter(pk=first.job.pk).update(status=Job.Status.ACTIVE)

    third = record_job(
        make_processed(source_slug="other", external_id="c1"),
        other,
        now=NOW,
    )

    assert third.action == DedupeAction.EXACT_MATCH
    assert third.job.pk == first.job.pk
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 3


@pytest.mark.django_db
def test_company_name_is_normalized_when_reused() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    first = record_job(
        make_processed(source_slug="remotive", external_id="a1", company_name="Acme  Ltd"),
        remotive,
        now=NOW,
    )
    second = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1", company_name=" acme ltd "),
        wwr,
        now=NOW,
    )

    assert first.action == DedupeAction.NEW
    assert second.action == DedupeAction.EXACT_MATCH
    assert Company.objects.count() == 1
    assert Job.objects.count() == 1


# ── ambiguous matches ───────────────────────────────────────────────────────


@pytest.mark.django_db
def test_same_title_and_company_different_location_goes_to_pending_review() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    existing = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Nairobi, Kenya"),
        remotive,
        now=NOW - timedelta(days=1),
    )
    ambiguous = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1", location="Berlin, Germany"),
        wwr,
        now=NOW,
    )

    assert ambiguous.action == DedupeAction.AMBIGUOUS
    assert ambiguous.created_job is True
    assert ambiguous.job.pk != existing.job.pk
    assert ambiguous.job.status == Job.Status.PENDING_REVIEW
    assert ambiguous.ambiguous_with == (existing.job.pk,)
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2
    assert existing.job.postings.count() == 1
    assert ambiguous.job.postings.count() == 1


@pytest.mark.django_db
def test_ambiguity_outside_14_day_window_is_a_new_job() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    existing = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Kenya"),
        remotive,
        now=NOW - timedelta(days=14, seconds=1),
    )
    fresh = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1", location="Germany"),
        wwr,
        now=NOW,
    )

    assert fresh.action == DedupeAction.NEW
    assert fresh.ambiguous_with == ()
    assert fresh.job.pk != existing.job.pk
    assert Job.objects.count() == 2


@pytest.mark.django_db
def test_ambiguity_does_not_use_a_future_dated_candidate() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    future = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Kenya"),
        remotive,
        now=NOW + timedelta(seconds=1),
    )
    current = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1", location="Germany"),
        wwr,
        now=NOW,
    )

    assert current.action == DedupeAction.NEW
    assert current.ambiguous_with == ()
    assert current.job.pk != future.job.pk
    assert Job.objects.count() == 2


@pytest.mark.django_db
def test_ambiguous_comparison_uses_normalized_title() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    existing = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Kenya"),
        remotive,
        now=NOW,
    )
    ambiguous = record_job(
        make_processed(
            source_slug="weworkremotely",
            external_id="b1",
            title="senior devops engineer",
            location="Germany",
        ),
        wwr,
        now=NOW,
    )

    assert ambiguous.action == DedupeAction.AMBIGUOUS
    assert ambiguous.ambiguous_with == (existing.job.pk,)
    assert ambiguous.job.status == Job.Status.PENDING_REVIEW


@pytest.mark.django_db
def test_different_company_or_title_is_not_ambiguous() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")
    other = make_source("other")

    record_job(
        make_processed(
            source_slug="remotive",
            external_id="a1",
            company_name="Acme",
            location="Kenya",
        ),
        remotive,
        now=NOW,
    )
    different_company = record_job(
        make_processed(
            source_slug="weworkremotely",
            external_id="b1",
            company_name="OtherCo",
            location="Germany",
        ),
        wwr,
        now=NOW,
    )
    different_title = record_job(
        make_processed(
            source_slug="other",
            external_id="c1",
            company_name="Acme",
            title="Platform Engineer",
            location="Germany",
        ),
        other,
        now=NOW,
    )

    assert different_company.action == DedupeAction.NEW
    assert different_title.action == DedupeAction.NEW
    assert Job.objects.count() == 3


@pytest.mark.django_db
def test_exact_match_takes_precedence_over_ambiguous_candidate() -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")
    other = make_source("other")

    kenya = record_job(
        make_processed(source_slug="remotive", external_id="a1", location="Kenya"),
        remotive,
        now=NOW,
    )
    germany = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1", location="Germany"),
        wwr,
        now=NOW,
    )
    assert germany.action == DedupeAction.AMBIGUOUS

    exact = record_job(
        make_processed(source_slug="other", external_id="c1", location="Nairobi, Kenya"),
        other,
        now=NOW + timedelta(hours=1),
    )

    assert exact.action == DedupeAction.EXACT_MATCH
    assert exact.job.pk == kenya.job.pk
    assert Job.objects.count() == 2
    assert Posting.objects.count() == 3


@pytest.mark.django_db
@pytest.mark.parametrize("status", [Job.Status.REJECTED, Job.Status.EXPIRED, Job.Status.ARCHIVED])
def test_closed_jobs_are_not_match_candidates(status: str) -> None:
    remotive = make_source("remotive")
    wwr = make_source("weworkremotely")

    existing = record_job(
        make_processed(source_slug="remotive", external_id="a1"),
        remotive,
        now=NOW,
    )
    Job.objects.filter(pk=existing.job.pk).update(status=status)

    fresh = record_job(
        make_processed(source_slug="weworkremotely", external_id="b1"),
        wwr,
        now=NOW,
    )

    assert fresh.action == DedupeAction.NEW
    assert fresh.job.pk != existing.job.pk
    assert Job.objects.count() == 2


# ── model mapping and payloads ──────────────────────────────────────────────


@pytest.mark.django_db
def test_uncategorised_job_keeps_model_default_track() -> None:
    source = make_source()
    result = record_job(
        make_processed(title="Underwater Basket Weaver", external_id="1"),
        source,
        now=NOW,
    )

    assert result.action == DedupeAction.NEW
    assert result.job.role_type == "Uncategorised"
    assert result.job.track == Job.Track.CORE


@pytest.mark.django_db
def test_raw_payload_hash_is_stored_when_payload_is_supplied() -> None:
    source = make_source()
    result = record_job(
        make_processed(external_id="1"),
        source,
        now=NOW,
        raw_payload={"b": 2, "a": 1},
    )

    posting = result.posting
    assert posting.raw_payload == {"b": 2, "a": 1}
    assert posting.payload_hash == hashlib.sha256(b'{"a":1,"b":2}').hexdigest()


# ── concurrency ─────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_record_job_retries_mysql_deadlock_once(monkeypatch: pytest.MonkeyPatch) -> None:
    source = make_source()
    processed = make_processed(external_id="1")
    record_job(processed, source, now=NOW)
    calls = 0
    original = dedupe._record_job_once

    def flaky(
        processed: ProcessedJob,
        source: Source,
        now: datetime,
        raw_payload: dict[str, object] | None,
        *,
        reset_expiry_state: bool,
    ) -> DedupeResult:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OperationalError(1213, "Deadlock found when trying to get lock")
        return original(
            processed,
            source,
            now,
            raw_payload,
            reset_expiry_state=reset_expiry_state,
        )

    monkeypatch.setattr(dedupe, "_record_job_once", flaky)
    result = record_job(processed, source, now=NOW + timedelta(hours=1))

    assert calls == 2
    assert result.action == DedupeAction.SAME_SOURCE


@pytest.mark.django_db(transaction=True)
def test_concurrent_cross_source_records_create_one_job() -> None:
    make_source("remotive")
    make_source("weworkremotely")
    processed_a = make_processed(source_slug="remotive", external_id="a1")
    processed_b = make_processed(source_slug="weworkremotely", external_id="b1")

    def worker(slug: str, processed: ProcessedJob) -> Callable[[], DedupeAction]:
        def run() -> DedupeAction:
            source = Source.objects.get(slug=slug)
            return record_job(processed, source, now=NOW).action

        return run

    outcomes, errors = run_in_threads(
        [
            worker("remotive", processed_a),
            worker("weworkremotely", processed_b),
        ]
    )

    assert errors == []
    assert sorted(outcomes) == sorted([DedupeAction.NEW, DedupeAction.EXACT_MATCH])
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_source_records_create_one_posting() -> None:
    make_source("remotive")
    processed = make_processed(source_slug="remotive", external_id="a1")

    def worker() -> DedupeAction:
        source = Source.objects.get(slug="remotive")
        return record_job(processed, source, now=NOW).action

    outcomes, errors = run_in_threads([worker, worker])

    assert errors == []
    assert sorted(outcomes) == sorted([DedupeAction.NEW, DedupeAction.SAME_SOURCE])
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 1
