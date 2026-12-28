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
from apps.sources.collector import HttpResponse, RemotiveCollector
from apps.sources.models import NormalizedJob, RemotiveResponse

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


def test_fetched_counts_records_arrived_not_limit() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    body = load_fixture("live.json")  # 3 jobs arrive
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RemotiveCollector("remotive", run, client)

    result = collector.collect("https://remotive.com/api/remote-jobs")

    # budget allowance for limit=4 is 3 scheduled, but fetched = what arrived
    assert result.fetched == 3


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
