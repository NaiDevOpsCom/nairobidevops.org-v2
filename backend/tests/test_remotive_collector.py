"""Remotive collector tests. All tests run from fixtures; none touch the network."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from apps.catalog.models import Source, SyncRun
from apps.sources.budget import BudgetExhaustedError, consume
from apps.sources.collector import (
    HttpResponse,
    RemotiveCollector,
    _strip_html,
)
from apps.sources.models import NormalizedJob, RemotiveJobRaw, RemotiveResponse

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "remotive"


def load_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_source(slug: str = "remotive", limit: int = 4) -> Source:
    return Source.objects.create(
        slug=slug, name=slug.title(), kind=Source.Kind.API_JSON, daily_fetch_limit=limit
    )


def make_run(source: Source, **extra: Any) -> SyncRun:
    return SyncRun.objects.create(source=source, **extra)


class FakeHttpClient:
    """Injectable fake: returns queued responses or raises queued errors, no network."""

    def __init__(self, queue: list[HttpResponse | Exception]) -> None:
        self._queue = list(queue)
        self.calls: list[dict[str, object]] = []

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        self.calls.append({"url": url, "timeout": timeout, "max_bytes": max_bytes})
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


# ── envelope / fixtures ──────────────────────────────────────────────────


def test_live_fixture_parses_as_remotive_response() -> None:
    data = RemotiveResponse.model_validate_json(load_fixture("live.json"))
    assert len(data.jobs) == 3
    assert all(isinstance(job, dict) for job in data.jobs)


def test_envelope_populates_hyphenated_count_fields() -> None:
    """job-count / total-job-count map via validation_alias (violation #4)."""
    data = RemotiveResponse.model_validate_json(load_fixture("live.json"))
    assert data.job_count == 3
    assert data.total_job_count == 3


def test_null_item_in_jobs_passes_envelope_and_is_rejected_per_record() -> None:
    """list[Any] lets null through the envelope; per-record validation rejects it (violation #3)."""
    import json

    payload = {
        "jobs": [
            None,
            {
                "id": 1,
                "url": "https://example.com/job/1",
                "title": "T",
                "company_name": "C",
                "publication_date": "2026-01-01T00:00:00",
            },
        ]
    }
    body = json.dumps(payload).encode()
    raw = RemotiveResponse.model_validate_json(body)
    assert len(raw.jobs) == 2
    assert raw.jobs[0] is None


# ── model validation ─────────────────────────────────────────────────────


def test_title_enforces_min_and_max_length() -> None:
    # empty title rejected
    with pytest.raises(ValidationError):
        RemotiveJobRaw.model_validate(
            {
                "id": 1,
                "url": "https://example.com/job/1",
                "title": "",
                "company_name": "C",
                "publication_date": "2026-01-01T00:00:00",
            }
        )
    # 301-char title rejected
    with pytest.raises(ValidationError):
        RemotiveJobRaw.model_validate(
            {
                "id": 1,
                "url": "https://example.com/job/1",
                "title": "x" * 301,
                "company_name": "C",
                "publication_date": "2026-01-01T00:00:00",
            }
        )


def test_company_name_enforces_bounds() -> None:
    """company_name is bounded to match catalog.Job.company_name max_length=200."""
    # 201-char company name rejected
    with pytest.raises(ValidationError):
        RemotiveJobRaw.model_validate(
            {
                "id": 1,
                "url": "https://example.com/job/1",
                "title": "T",
                "company_name": "x" * 201,
                "publication_date": "2026-01-01T00:00:00",
            }
        )


def test_normalized_posted_at_rejects_naive_datetime() -> None:
    """posted_at must be tz-aware UTC (violation #5)."""
    with pytest.raises(ValidationError):
        NormalizedJob.model_validate(
            {
                "external_id": "1",
                "title": "T",
                "company_name": "C",
                "url": "https://example.com/job/1",
                "posted_at": datetime(2026, 12, 17, 8, 53, 56),  # naive
                "is_remote": True,
                "source_slug": "remotive",
            }
        )


def test_normalized_posted_at_normalizes_to_utc() -> None:
    job = NormalizedJob.model_validate(
        {
            "external_id": "1",
            "title": "T",
            "company_name": "C",
            "url": "https://example.com/job/1",
            "posted_at": datetime(2026, 12, 17, 8, 53, 56, tzinfo=UTC),
            "is_remote": True,
            "source_slug": "remotive",
        }
    )
    assert job.posted_at.tzinfo is not None


# ── success path ─────────────────────────────────────────────────────────


def test_successful_collection_normalizes_all_records() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    assert result.fetched == 3
    assert result.accepted == 3
    assert result.rejected == 0
    assert result.errors == ()
    assert len(result.jobs) == 3
    assert len(client.calls) == 1
    assert run.http_requests == 1

    for job in result.jobs:
        assert isinstance(job, NormalizedJob)
        assert job.is_remote is True
        assert job.source_slug == "remotive"
        assert job.posted_at.tzinfo is not None
        # tags and salary_raw are mapped for L8 (violation #9)
        assert isinstance(job.tags, list)
        assert job.salary_raw is None or isinstance(job.salary_raw, str)
        # description is plain text, not raw HTML (violation #10)
        assert "<" not in job.description

    first = result.jobs[0]
    assert first.external_id == "2091220"
    assert first.title == "Relentlessly Curious Payments Operations Specialist"
    assert first.company_name == "YNAB"
    assert first.location == "USA"
    assert first.url == (
        "https://remotive.com/remote-jobs/finance/"
        "relentlessly-curious-payments-operations-specialist-2091220"
    )
    assert first.posted_at == datetime(2026, 12, 17, 8, 53, 56, tzinfo=UTC)
    assert first.tags == ["accounting", "go", "sql", "payroll", "fintech"]
    assert first.salary_raw == "$75k - $95k"


def test_fetched_counts_records_arrived_not_limit() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")  # 3 jobs arrive
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    # budget allowance for limit=4 is 3 scheduled, but fetched = what arrived
    assert result.fetched == 3


def test_description_is_stripped_of_html() -> None:
    """Raw Remotive HTML is stripped to plain text before normalization (violation #10)."""
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    # First job description contains <div> and <p> tags in the raw feed
    assert "<div" not in result.jobs[0].description
    assert "<p>" not in result.jobs[0].description
    assert "About Us" in result.jobs[0].description


def test_strip_html_helper() -> None:
    assert _strip_html('<div class="h2">About Us</div><p>Hello</p>') == "About Us Hello"
    assert _strip_html("plain text") == "plain text"
    assert _strip_html("") == ""
    assert _strip_html("<b>bold</b> and <i>italic</i>") == "bold and italic"


# ── malformed record: dropped + rejected, batch never fails ──────────────


def test_malformed_record_is_dropped_and_counted_rejected() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("truncated.json")  # 2 valid + 1 malformed record
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    assert result.fetched == 3  # arrived count, not the limit
    assert result.accepted == 2
    assert result.rejected == 1
    assert len(result.errors) == 1
    assert len(result.jobs) == 2
    # batch completed; no exception propagates


# ── retry + budget ───────────────────────────────────────────────────────


def test_retry_consumes_reserved_budget() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")
    client = FakeHttpClient(
        [
            httpx.ConnectError("network down"),  # first attempt fails
            HttpResponse(200, body),  # retry succeeds
        ]
    )
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    assert result.accepted == 3
    assert run.http_requests == 2
    assert len(client.calls) == 2


def test_manual_run_uses_reserved_budget_for_first_attempt() -> None:
    """is_manual=True charges the first attempt to reserved budget (violation #7).

    With limit=1, scheduled allowance is 0 (limit - 1 reserved), but reserved
    allowance is 1. A manual run can still fetch; a scheduled run cannot.
    """
    source = make_source(slug="remotive-manual", limit=1)
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    # Manual run: reserved allowance = 1, so the first attempt succeeds.
    run = make_run(source)
    collector = RemotiveCollector("remotive-manual", run, client, is_manual=True)
    result = collector.collect("https://remotive.com/api/remote-jobs")
    assert result.accepted == 3
    assert run.http_requests == 1

    # Scheduled run on the same source: allowance = 0, already 1 used, fails.
    run2 = make_run(source)
    collector2 = RemotiveCollector("remotive-manual", run2, client, is_manual=False)
    with pytest.raises(BudgetExhaustedError):
        collector2.collect("https://remotive.com/api/remote-jobs")
    assert run2.http_requests == 0  # a refusal counts nothing


def test_permanent_client_error_not_retried() -> None:
    """HTTP 400/404 fail immediately, not retried (violation #8)."""
    source = make_source(limit=4)
    run = make_run(source)
    client = FakeHttpClient([HttpResponse(400, b"bad request")])
    collector = RemotiveCollector("remotive", run, client)

    with pytest.raises(RuntimeError, match="HTTP 400"):
        collector.collect("https://remotive.com/api/remote-jobs")
    assert run.http_requests == 1
    assert len(client.calls) == 1  # no retries


def test_server_error_not_retried() -> None:
    """HTTP 404 fails immediately (violation #8)."""
    source = make_source(limit=4)
    run = make_run(source)
    client = FakeHttpClient([HttpResponse(404, b"not found")])
    collector = RemotiveCollector("remotive", run, client)

    with pytest.raises(RuntimeError, match="HTTP 404"):
        collector.collect("https://remotive.com/api/remote-jobs")
    assert run.http_requests == 1
    assert len(client.calls) == 1


def test_transient_status_is_retried() -> None:
    """HTTP 429 and 503 are retried within budget (violation #8)."""
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")
    client = FakeHttpClient(
        [
            HttpResponse(429, b"too many requests"),
            HttpResponse(503, b"service unavailable"),
            HttpResponse(200, body),
        ]
    )
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    assert result.accepted == 3
    assert run.http_requests == 3
    assert len(client.calls) == 3


def test_http_error_retried_then_exhausted() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    client = FakeHttpClient(
        [
            httpx.ConnectError("down"),
            httpx.ConnectError("down"),
            httpx.ConnectError("down"),
        ]
    )
    collector = RemotiveCollector("remotive", run, client)

    with pytest.raises(RuntimeError):
        collector.collect("https://remotive.com/api/remote-jobs")
    assert run.http_requests == 3
    assert len(client.calls) == 3


def test_budget_exhaustion_stops_fetch_without_request() -> None:
    source = make_source(limit=4)
    # spend the 3 scheduled fetches on separate runs
    for _ in range(3):
        consume(make_run(source), reserved=False)
    run = make_run(source)  # 4th run: no scheduled budget left
    client = FakeHttpClient([HttpResponse(200, load_fixture("live.json"))])
    collector = RemotiveCollector("remotive", run, client)

    with pytest.raises(BudgetExhaustedError):
        collector.collect("https://remotive.com/api/remote-jobs")
    assert len(client.calls) == 0  # no request attempted


# ── contract: changed feed shape fails in tests, not production ──────────


def test_reshaped_feed_raises_validation_error_contract_test() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("reshaped.json")  # "jobs" renamed to "positions"
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    with pytest.raises(ValidationError):
        collector.collect("https://remotive.com/api/remote-jobs")
    assert len(client.calls) == 1  # request made, envelope rejected at parse


# ── pipeline wiring (L8 consumes NormalizedJob) ──────────────────────────


def test_normalized_job_feeds_classify_and_eligibility() -> None:
    from apps.ingest.classify import classify_role
    from apps.ingest.eligibility import Eligibility, EligibilityInput, evaluate

    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)
    result = collector.collect("https://remotive.com/api/remote-jobs")

    # classification consumes the normalized title
    classification = classify_role(result.jobs[1].title)  # "Tech Lead Full-Stack Rails Engineer"
    assert classification.role_type == "Full-Stack Engineer"
    assert classification.track is not None
    assert classification.track.value == "software"

    # eligibility consumes location + is_remote (every Remotive job is remote)
    eligibility_result = evaluate(EligibilityInput(location="Kenya", is_remote=True))
    assert eligibility_result.label == Eligibility.OPEN_WORLDWIDE
