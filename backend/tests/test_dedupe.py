"""Tests for the L08B deduplication stage.

Database tests use MySQL 8 because the dedupe rules rely on the Posting unique
constraint, row locks and transactions.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from django.db import close_old_connections, connection

from apps.catalog.models import Company, Job, Posting, Source
from apps.ingest.dedupe import DedupeAction, record_job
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
    assert len(posting.payload_hash) == 64
    assert all(c in "0123456789abcdef" for c in posting.payload_hash)


# ── concurrency ─────────────────────────────────────────────────────────────


@pytest.mark.django_db(transaction=True)
def test_concurrent_cross_source_records_create_one_job() -> None:
    make_source("remotive")
    make_source("weworkremotely")
    processed_a = make_processed(source_slug="remotive", external_id="a1")
    processed_b = make_processed(source_slug="weworkremotely", external_id="b1")

    outcomes: list[DedupeAction] = []
    errors: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(2)

    def worker(slug: str, processed: ProcessedJob) -> None:
        try:
            source = Source.objects.get(slug=slug)
            start.wait(timeout=30)
            result = record_job(processed, source, now=NOW)
            with lock:
                outcomes.append(result.action)
        except BaseException as exc:  # pragma: no cover - only on failure
            with lock:
                errors.append(repr(exc))
        finally:
            close_old_connections()
            connection.close()

    threads = [
        threading.Thread(target=worker, args=("remotive", processed_a)),
        threading.Thread(target=worker, args=("weworkremotely", processed_b)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert sorted(outcomes) == sorted([DedupeAction.NEW, DedupeAction.EXACT_MATCH])
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_source_records_create_one_posting() -> None:
    make_source("remotive")
    processed = make_processed(source_slug="remotive", external_id="a1")

    outcomes: list[DedupeAction] = []
    errors: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(2)

    def worker() -> None:
        try:
            source = Source.objects.get(slug="remotive")
            start.wait(timeout=30)
            result = record_job(processed, source, now=NOW)
            with lock:
                outcomes.append(result.action)
        except BaseException as exc:  # pragma: no cover - only on failure
            with lock:
                errors.append(repr(exc))
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert sorted(outcomes) == sorted([DedupeAction.NEW, DedupeAction.SAME_SOURCE])
    assert Job.objects.count() == 1
    assert Posting.objects.count() == 1
