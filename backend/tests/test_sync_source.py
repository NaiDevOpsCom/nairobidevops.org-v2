"""Tests for the L08C ``sync_source`` command (issue #538).

Database tests use MySQL 8 because the command writes ``SyncRun`` rows and
persists companies, jobs and postings through the L08B dedupe stage.
"""

from __future__ import annotations

import contextlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from django.core.management import call_command
from django.core.management.base import CommandError
from pydantic import HttpUrl

from apps.catalog.models import Company, Job, Posting, Source, SyncRun
from apps.ingest.dedupe import DedupeResult, record_job
from apps.ingest.pipeline import ProcessedJob
from apps.sources.collector import HttpResponse
from apps.sources.management.commands.sync_source import Command
from apps.sources.schemas import SourceConfig

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "remotive"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def load_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_source(slug: str = "remotive", limit: int = 4, enabled: bool = True) -> Source:
    return Source.objects.create(
        slug=slug,
        name=slug.title(),
        kind=Source.Kind.API_JSON,
        daily_fetch_limit=limit,
        enabled=enabled,
    )


class FakeHttpClient:
    """Injectable fake: returns queued responses or raises queued errors."""

    def __init__(self, queue: list[HttpResponse | Exception]) -> None:
        self._queue = list(queue)
        self.calls: list[dict[str, object]] = []

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        self.calls.append({"url": url, "timeout": timeout, "max_bytes": max_bytes})
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run_command(slug: str = "remotive", **options: Any) -> dict[str, Any]:
    """Instantiate the command and run it directly (bypasses MonitoredCommand handle)."""
    cmd = Command()
    result = cmd.run(slug=slug, **options)
    return result if result is not None else {}


# ── happy path ──────────────────────────────────────────────────────────


def test_full_run_creates_sync_run_and_records() -> None:
    source = make_source()
    body = load_fixture("live.json")  # 3 valid jobs
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    run = SyncRun.objects.get(source=source)
    assert run.status == SyncRun.Status.SUCCESS
    assert run.complete is True
    assert run.fetched == 3
    assert run.accepted == 3
    assert run.rejected == 0
    assert run.http_requests == 1
    assert run.finished_at is not None
    assert run.error == ""
    assert run.anomaly == ""

    source.refresh_from_db()
    assert source.health == Source.Health.OK
    assert source.last_success_at is not None

    assert result["source"] == "remotive"
    assert result["outcome"] == "success"
    assert result["run_id"] == run.run_id
    assert result["complete"] is True


def test_full_run_persists_jobs_and_postings() -> None:
    make_source()
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        run_command("remotive")

    from apps.catalog.models import Company, Job, Posting

    assert Company.objects.count() == 3
    assert Job.objects.count() == 3
    assert Posting.objects.count() == 3
    assert Job.objects.filter(status=Job.Status.PENDING_REVIEW).count() == 3


# ── malformed records are rejected, never fail the batch ────────────────


def test_malformed_records_are_rejected_and_counted() -> None:
    source = make_source()
    # truncated.json: 2 valid + 1 malformed (None) record
    body = load_fixture("truncated.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    run = SyncRun.objects.get(source=source)
    # 1 of 3 fetched records rejected (33%) exceeds the 20% reject-ratio
    # breaker, so the run is anomalous: held, incomplete, and nothing expires.
    assert run.status == SyncRun.Status.PARTIAL
    assert run.complete is False
    assert run.anomaly == SyncRun.Anomaly.REJECT_RATIO
    assert run.fetched == 3  # what arrived, not the limit
    assert run.accepted == 2
    assert run.rejected == 1  # the malformed None record
    assert result["rejected"] == 1
    assert result["outcome"] == "partial"

    # Records that normalized are still stored; only expiry is suppressed.
    from apps.catalog.models import Job, Posting

    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2

    # No expiry was applied: no posting was marked gone and missing_runs is unchanged.
    for posting in Posting.objects.all():
        assert posting.gone_at is None
        assert posting.missing_runs == 0


def test_healthy_live_run_has_no_anomaly() -> None:
    source = make_source()
    body = load_fixture("live.json")  # 3 valid jobs
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    run = SyncRun.objects.get(source=source)
    assert run.status == SyncRun.Status.SUCCESS
    assert run.complete is True
    assert run.anomaly == ""
    assert result["outcome"] == "success"


# ── idempotency ─────────────────────────────────────────────────────────


def test_idempotent_re_run_creates_no_duplicates() -> None:
    source = make_source()
    body = load_fixture("live.json")
    # One response per run (two runs).
    client = FakeHttpClient([HttpResponse(200, body), HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        run_command("remotive")
        run_command("remotive")  # second run, same fixture

    from apps.catalog.models import Job, Posting

    assert Job.objects.count() == 3
    assert Posting.objects.count() == 3

    # All postings were re-sighted (last_seen_at updated), no new rows.
    runs = SyncRun.objects.filter(source=source).order_by("pk")
    assert runs.count() == 2
    assert runs.filter(status=SyncRun.Status.SUCCESS).count() == 2


def test_idempotent_re_run_advances_last_seen_at() -> None:
    """A re-sighting must advance posting.last_seen_at (P2 requirement)."""
    make_source()
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        run_command("remotive")

    from apps.catalog.models import Posting

    posting = Posting.objects.first()
    assert posting is not None
    first_seen_at = posting.last_seen_at

    # Second run re-sights the same postings.
    client2 = FakeHttpClient([HttpResponse(200, body)])
    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client2):
        run_command("remotive")

    posting.refresh_from_db()
    assert posting.last_seen_at > first_seen_at


# ── partial failure ─────────────────────────────────────────────────────


def test_unexpected_dedupe_error_marks_run_partial_but_batch_continues() -> None:
    source = make_source()
    body = load_fixture("live.json")  # 3 valid jobs
    client = FakeHttpClient([HttpResponse(200, body)])

    original = record_job
    call_count = 0

    def flaky_record_job(processed: ProcessedJob, source: Source, **kwargs: Any) -> DedupeResult:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("transient dedupe failure")
        return original(processed, source, **kwargs)

    with (
        patch("apps.sources.management.commands.sync_source.record_job", flaky_record_job),
        patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client),
    ):
        result = run_command("remotive")

    run = SyncRun.objects.get(source=source)
    assert call_count == 3  # record_job was called for all 3 records
    assert run.status == SyncRun.Status.PARTIAL
    assert run.complete is False
    assert run.fetched == 3
    assert run.accepted == 2  # one record failed dedupe
    assert run.rejected == 1  # the unexpected error counts as rejected
    assert result["outcome"] == "partial"

    # Batch continued: 2 jobs/postings still created.
    from apps.catalog.models import Job, Posting

    assert Job.objects.count() == 2
    assert Posting.objects.count() == 2


# ── source validation ───────────────────────────────────────────────────


def test_unknown_source_raises_command_error() -> None:
    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="does-not-exist")
    assert "unknown source slug" in str(exc_info.value)


def test_disabled_source_raises_command_error() -> None:
    make_source(slug="disabled", enabled=False)
    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="disabled")
    assert "is disabled" in str(exc_info.value)


def test_no_source_config_raises_command_error() -> None:
    Source.objects.create(
        slug="ghost",
        name="Ghost",
        kind=Source.Kind.API_JSON,
        daily_fetch_limit=4,
    )
    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="ghost")
    assert "no source config found" in str(exc_info.value)


def test_config_slug_mismatch_raises_command_error() -> None:
    """A config whose declared slug differs from the requested slug is rejected."""
    Source.objects.create(
        slug="remotive",
        name="Remotive",
        kind=Source.Kind.API_JSON,
        daily_fetch_limit=4,
    )
    # Write a config file whose slug is different from the requested slug.
    with tempfile.TemporaryDirectory() as tmpdir:
        config_path = Path(tmpdir) / "remotive.yml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "slug": "other-slug",
                    "name": "Other",
                    "kind": "api_json",
                    "schedule": "0 8 * * *",
                    "daily_fetch_limit": 4,
                    "freshness_limit_hours": 7,
                    "urls": ["https://example.com/api/remote-jobs"],
                    "response_key": "jobs",
                }
            ),
            encoding="utf-8",
        )
        cmd = Command()
        with pytest.raises(CommandError) as exc_info:
            cmd.run(slug="remotive", sources_dir=tmpdir)
    assert "does not match requested slug" in str(exc_info.value)


def test_unsupported_source_kind_raises_command_error() -> None:
    """Non-API_JSON and non-RSS sources are rejected before a run is created."""
    Source.objects.create(
        slug="wwr",
        name="WWR",
        kind=Source.Kind.GREENHOUSE,
        daily_fetch_limit=4,
    )
    # Provide a greenhouse config so the source row is found before the kind check.
    with tempfile.TemporaryDirectory() as tmpdir:
        config_path = Path(tmpdir) / "wwr.yml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "slug": "wwr",
                    "name": "WWR",
                    "kind": "greenhouse",
                    "schedule": "0 6 * * *",
                    "daily_fetch_limit": 4,
                    "freshness_limit_hours": 7,
                    "urls": ["https://example.com/rss"],
                    "complete_snapshot": False,
                }
            ),
            encoding="utf-8",
        )
        cmd = Command()
        with pytest.raises(CommandError) as exc_info:
            cmd.run(slug="wwr", sources_dir=tmpdir)
    assert "is not supported by sync_source" in str(exc_info.value)


# ── budget exhaustion ───────────────────────────────────────────────────


def test_budget_exhaustion_records_skipped_budget() -> None:
    source = make_source(limit=4)
    now = datetime.now(UTC)
    # Spend all 3 scheduled fetches today (limit - 1 reserved).
    for _ in range(3):
        SyncRun.objects.create(source=source, started_at=now, http_requests=1)

    client = FakeHttpClient([HttpResponse(200, load_fixture("live.json"))])
    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    latest = SyncRun.objects.filter(source=source).latest("pk")
    assert latest.status == SyncRun.Status.SKIPPED_BUDGET
    assert latest.complete is False
    assert latest.http_requests == 0  # refusal counts nothing
    assert latest.would_expire == 0
    assert result["outcome"] == "skipped_budget"
    assert result["status"] == SyncRun.Status.SKIPPED_BUDGET


# ── anomaly acceptance ──────────────────────────────────────────────────


def test_accept_anomaly_marks_run() -> None:
    source = make_source()
    run = SyncRun.objects.create(
        source=source,
        status=SyncRun.Status.PARTIAL,
        complete=False,
        anomaly=SyncRun.Anomaly.COUNT_DROP,
    )

    result = run_command("remotive", accept_anomaly=run.run_id)

    run.refresh_from_db()
    assert run.accepted_by == "sync_source"
    assert run.complete is False  # anomalous run stays incomplete
    assert result["outcome"] == "anomaly_accepted"
    assert result["run_id"] == run.run_id
    assert result["accepted_by"] == "sync_source"


def test_accept_anomaly_is_idempotent() -> None:
    """A second acceptance changes nothing and complete stays false."""
    source = make_source()
    run = SyncRun.objects.create(
        source=source,
        status=SyncRun.Status.PARTIAL,
        complete=False,
        anomaly=SyncRun.Anomaly.REJECT_RATIO,
        would_expire=7,
    )

    # First acceptance records the operator, keeps the run incomplete, and
    # releases the held would_expire exactly once (pending expiry applied).
    result1 = run_command("remotive", accept_anomaly=run.run_id, operator="alice")
    run.refresh_from_db()
    assert result1["outcome"] == "anomaly_accepted"
    assert run.accepted_by == "alice"
    assert run.complete is False  # anomalous run stays incomplete
    assert run.would_expire == 0  # held expiry released exactly once on acceptance

    # Second acceptance: idempotent, no state change.
    result2 = run_command("remotive", accept_anomaly=run.run_id, operator="bob")
    run.refresh_from_db()
    assert result2["outcome"] == "anomaly_already_accepted"
    assert run.accepted_by == "alice"  # unchanged by second acceptance
    assert run.complete is False
    assert run.would_expire == 0  # remains released after first acceptance


def test_accept_anomaly_requires_operator_identity() -> None:
    """accepted_by records the operator, not a fixed string."""
    source = make_source()
    run = SyncRun.objects.create(
        source=source,
        status=SyncRun.Status.PARTIAL,
        complete=False,
        anomaly=SyncRun.Anomaly.COUNT_DROP,
    )

    result = run_command("remotive", accept_anomaly=run.run_id, operator="deploy-bot")

    run.refresh_from_db()
    assert run.accepted_by == "deploy-bot"
    assert result["accepted_by"] == "deploy-bot"


def test_accept_anomaly_rejects_non_anomalous_run() -> None:
    source = make_source()
    run = SyncRun.objects.create(
        source=source,
        status=SyncRun.Status.SUCCESS,
        complete=True,
        anomaly="",
    )

    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="remotive", accept_anomaly=run.run_id)
    assert "is not anomalous" in str(exc_info.value)


def test_accept_anomaly_scoped_to_source() -> None:
    """The run lookup is scoped to the supplied source slug."""
    make_source(slug="remotive")
    make_source(slug="other")
    run_a = SyncRun.objects.create(
        source=Source.objects.get(slug="remotive"),
        status=SyncRun.Status.PARTIAL,
        complete=False,
        anomaly=SyncRun.Anomaly.COUNT_DROP,
    )

    # Looking up run_a's id under a different source slug must fail.
    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="other", accept_anomaly=run_a.run_id)
    assert "unknown run id" in str(exc_info.value)


def test_accept_anomaly_unknown_run_raises() -> None:
    cmd = Command()
    with pytest.raises(CommandError) as exc_info:
        cmd.run(slug="remotive", accept_anomaly="00000000000000000000000000000000")
    assert "unknown run id" in str(exc_info.value)


# ── anomaly breaker rules (issue #539, L08D) ────────────


def _make_posting(source: Source, external_id: str, now: datetime) -> Posting:
    company = Company.objects.create(name=external_id, normalized_name=external_id.lower())
    job = Job.objects.create(
        company=company,
        company_name=external_id,
        title=f"Job {external_id}",
        slug=f"job-{external_id}",
        dedup_key=f"dedup-{external_id}",
        posted_at=now,
    )
    return Posting.objects.create(
        job=job,
        source=source,
        external_id=external_id,
        source_url=f"https://example.com/{external_id}",
        apply_url=f"https://example.com/{external_id}",
    )


def _seed_baseline_runs(source: Source, now: datetime, accepted: int = 10, count: int = 5) -> None:
    for _ in range(count):
        SyncRun.objects.create(
            source=source,
            status=SyncRun.Status.SUCCESS,
            complete=True,
            accepted=accepted,
            fetched=accepted,
            started_at=now,
        )


def test_count_drop_trips_when_accepted_well_below_baseline_and_holds_expiry() -> None:
    source = make_source()
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    # 10 active postings keeps the source out of the small-source exemption.
    for i in range(10):
        _make_posting(source, f"ext-{i}", now)
    _seed_baseline_runs(source, now, accepted=10, count=5)

    # This run accepts only 3 jobs (< 60% of the 10-job median) with no
    # rejections, so reject_ratio stays quiet and count_drop trips.
    body = load_fixture("live.json")  # 3 valid jobs -> accepted=3, rejected=0
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    run = SyncRun.objects.get(run_id=result["run_id"])
    assert run.anomaly == SyncRun.Anomaly.COUNT_DROP
    assert run.complete is False
    assert run.status == SyncRun.Status.PARTIAL
    assert result["outcome"] == "partial"

    # Nothing expired: pre-existing postings are untouched.
    for posting in Posting.objects.filter(source=source, external_id__startswith="ext-"):
        posting.refresh_from_db()
        assert posting.gone_at is None
        assert posting.missing_runs == 0


def test_small_source_exempt_from_count_drop() -> None:
    source = make_source()
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    # Only 3 active postings -> below the 10-posting small-source exemption.
    for i in range(3):
        _make_posting(source, f"ext-{i}", now)
    _seed_baseline_runs(source, now, accepted=10, count=5)

    # This run accepts only 3 jobs (< 60% of the 10-job median) but the source
    # is small, so count_drop is skipped and the run stays clean.
    body = load_fixture("live.json")  # 3 valid jobs
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        result = run_command("remotive")

    run = SyncRun.objects.get(run_id=result["run_id"])
    assert run.anomaly == ""
    assert run.complete is True
    assert result["outcome"] == "success"


def test_detect_anomaly_count_drop_threshold_boundary() -> None:
    source = make_source()
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    for i in range(10):
        _make_posting(source, f"ext-{i}", now)
    _seed_baseline_runs(source, now, accepted=10, count=5)
    run = SyncRun.objects.create(source=source, started_at=now)
    config = SourceConfig(
        slug="remotive",
        name="Remotive",
        kind="api_json",
        schedule="0 8 * * *",
        daily_fetch_limit=4,
        freshness_limit_hours=9,
        urls=[HttpUrl("https://remotive.com/api/remote-jobs")],
        response_key="jobs",
    )
    cmd = Command()

    # At the boundary: accepted == 60% of the 10-job median does NOT trip
    # (the rule uses strict "below").
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=6,
            rejected=0,
            unexpected_errors=0,
            accepted=6,
            config=config,
            active_postings=10,
        )
        is None
    )
    # Just below the boundary trips count_drop.
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=5,
            rejected=0,
            unexpected_errors=0,
            accepted=5,
            config=config,
            active_postings=10,
        )
        == SyncRun.Anomaly.COUNT_DROP
    )


def test_detect_anomaly_reject_ratio() -> None:
    source = make_source()
    run = SyncRun.objects.create(source=source)
    config = SourceConfig(
        slug="remotive",
        name="Remotive",
        kind="api_json",
        schedule="0 8 * * *",
        daily_fetch_limit=4,
        freshness_limit_hours=9,
        urls=[HttpUrl("https://remotive.com/api/remote-jobs")],
        response_key="jobs",
        anomaly_reject_ratio_threshold=0.20,
    )
    cmd = Command()

    # 1 of 10 rejected (10%) is below 20% -> no trip.
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=10,
            rejected=1,
            unexpected_errors=0,
            accepted=9,
            config=config,
            active_postings=0,
        )
        is None
    )
    # 3 of 10 rejected (30%) exceeds 20% -> reject_ratio trips.
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=10,
            rejected=3,
            unexpected_errors=0,
            accepted=7,
            config=config,
            active_postings=0,
        )
        == SyncRun.Anomaly.REJECT_RATIO
    )
    # fetched == 0 never trips reject_ratio (avoid division by zero).
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=0,
            rejected=0,
            unexpected_errors=0,
            accepted=0,
            config=config,
            active_postings=0,
        )
        is None
    )


def test_detect_anomaly_mass_expiry() -> None:
    source = make_source()
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    # 20 active postings, 10 already at risk (missing_runs >= 1) -> would_expire=10,
    # which is 50% of active postings and exceeds the 30% mass-expiry threshold.
    for i in range(20):
        _make_posting(source, f"ext-{i}", now)
    Posting.objects.filter(source=source, external_id__in=[f"ext-{i}" for i in range(10)]).update(
        missing_runs=1
    )
    run = SyncRun.objects.create(source=source, started_at=now, would_expire=10)
    config = SourceConfig(
        slug="remotive",
        name="Remotive",
        kind="api_json",
        schedule="0 8 * * *",
        daily_fetch_limit=4,
        freshness_limit_hours=9,
        urls=[HttpUrl("https://remotive.com/api/remote-jobs")],
        response_key="jobs",
    )
    cmd = Command()

    # 10 of 20 active postings would expire (50%) > 30% -> mass_expiry trips.
    assert (
        cmd._detect_anomaly(
            source,
            run,
            fetched=0,
            rejected=0,
            unexpected_errors=0,
            accepted=0,
            config=config,
            active_postings=20,
        )
        == SyncRun.Anomaly.MASS_EXPIRY
    )

    # Below the threshold does not trip.
    run2 = SyncRun.objects.create(source=source, started_at=now, would_expire=5)
    assert (
        cmd._detect_anomaly(
            source,
            run2,
            fetched=0,
            rejected=0,
            unexpected_errors=0,
            accepted=0,
            config=config,
            active_postings=20,
        )
        is None
    )


# ── call_command integration ────────────────────────────────────────────


def test_call_command_integration_succeeds() -> None:
    make_source()
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    with patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client):
        call_command("sync_source", "remotive")

    run = SyncRun.objects.latest("pk")
    assert run.status == SyncRun.Status.SUCCESS
    assert run.complete is True


# ── observability / log line ────────────────────────────────────────────


def test_log_line_contains_required_fields(caplog: pytest.LogCaptureFixture) -> None:
    """MonitoredCommand writes one JSON log line: run_id, source, counts, duration, outcome."""
    make_source()
    body = load_fixture("live.json")
    client = FakeHttpClient([HttpResponse(200, body)])

    with (
        caplog.at_level("INFO"),
        patch("apps.sources.management.commands.sync_source.HttpxClient", return_value=client),
    ):
        call_command("sync_source", "remotive")

    log_messages = [rec for rec in caplog.records if rec.name == "commands"]
    assert log_messages, "expected a structured log line from the commands logger"

    payloads = []
    for rec in log_messages:
        with contextlib.suppress(json.JSONDecodeError, ValueError):
            payloads.append(json.loads(rec.getMessage()))
    assert payloads, "expected at least one JSON-parsable log line"

    payload = payloads[-1]  # most recent sync_source run
    assert payload["command"] == "sync_source"
    assert payload["source"] == "remotive"
    assert "run_id" in payload
    assert payload["outcome"] == "success"
    assert payload["fetched"] == 3
    assert payload["accepted"] == 3
    assert payload["rejected"] == 0
    assert "duration_s" in payload
