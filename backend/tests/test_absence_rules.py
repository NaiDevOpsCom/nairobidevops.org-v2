"""Tests for L09 absence-based expiry (issue #540).

Covers:
- missing_runs increments when a complete-snapshot posting is omitted from a
  complete, non-anomalous sync run.
- gone_at is set once missing_runs >= 2 (two consecutive complete runs omit it).
- Rolling-window sources (complete_snapshot=False) never expire by absence.
- A run with complete=False never changes missing_runs / gone_at.
- When all postings of a job are gone, the job becomes expired.
- One source failing leaves another source's jobs untouched.

Database tests need MySQL 8.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from apps.catalog.models import Job, Posting, Source
from apps.sources.collector import CollectionResult, HttpResponse
from apps.sources.management.commands.sync_source import Command
from apps.sources.models import NormalizedJob

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=3)
EVEN_LATER = LATER + timedelta(hours=3)


def make_source(
    slug: str = "remotive",
    *,
    complete_snapshot: bool = True,
    enabled: bool = True,
    kind: str = Source.Kind.API_JSON,
) -> Source:
    return Source.objects.create(
        slug=slug,
        name=slug.title(),
        kind=kind,
        complete_snapshot=complete_snapshot,
        enabled=enabled,
    )


class FakeHttpClient:
    """Injectable fake: returns queued responses or raises queued errors."""

    def __init__(self, queue: list[HttpResponse | Exception]) -> None:
        self._queue = list(queue)
        self.calls: list[dict[str, Any]] = []

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        self.calls.append({"url": url, "timeout": timeout, "max_bytes": max_bytes})
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run_command(slug: str = "remotive", **options: Any) -> dict[str, Any]:
    cmd = Command()
    result = cmd.run(slug=slug, **options)
    return result if result is not None else {}


def _normalized_job(
    external_id: str,
    title: str,
    company: str,
    *,
    source_slug: str = "remotive",
    posted_at: datetime = NOW,
) -> NormalizedJob:
    return NormalizedJob(
        external_id=external_id,
        title=title,
        company_name=company,
        location="Nairobi, Kenya",
        url="https://example.com/apply/1",
        description="A role.",
        posted_at=posted_at,
        is_remote=True,
        source_slug=source_slug,
        tags=[],
        salary_raw=None,
    )


def _make_result(jobs: list[NormalizedJob]) -> CollectionResult:
    return CollectionResult(
        jobs=tuple(jobs),
        fetched=len(jobs),
        accepted=len(jobs),
        rejected=0,
        errors=(),
    )


# ── complete run: seen postings reset, unseen incremented ───────────────


@pytest.mark.django_db
def test_complete_run_creates_postings_with_missing_runs_zero() -> None:
    _source = make_source(complete_snapshot=True)
    jobs = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("2", "Job Two", "Co B"),
    ]

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs),
    ):
        result = run_command("remotive")

    assert result["complete"] is True
    assert Posting.objects.filter(source=_source).count() == 2
    for posting in Posting.objects.all():
        assert posting.missing_runs == 0
        assert posting.gone_at is None


@pytest.mark.django_db
def test_second_complete_run_omitting_a_posting_increments_missing_runs() -> None:
    make_source(complete_snapshot=True)
    # 4 jobs: omitting 1 (25%) stays under the 30% mass-expiry breaker.
    jobs_run1 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("2", "Job Two", "Co B"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]
    jobs_run2 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]  # omit job 2

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run1),
    ):
        run_command("remotive")

    posting_2 = Posting.objects.get(external_id="2")
    assert posting_2.missing_runs == 0
    assert posting_2.gone_at is None

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run2),
    ):
        run_command("remotive")

    posting_2.refresh_from_db()
    assert posting_2.missing_runs == 1  # omitted once
    assert posting_2.gone_at is None  # not gone yet (needs 2 omissions)


@pytest.mark.django_db
def test_third_complete_run_omitting_same_posting_sets_gone_at() -> None:
    make_source(complete_snapshot=True)
    jobs_run1 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("2", "Job Two", "Co B"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]
    jobs_run2 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]  # omit job 2

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run1),
    ):
        run_command("remotive")
    for _ in range(2):
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_run2),
        ):
            run_command("remotive")

    posting_2 = Posting.objects.get(external_id="2")
    posting_2.refresh_from_db()
    assert posting_2.missing_runs == 2
    assert posting_2.gone_at is not None


# ── all postings gone -> job expires ────────────────────────────────────


@pytest.mark.django_db
def test_job_expires_when_all_its_postings_are_gone() -> None:
    make_source(complete_snapshot=True)
    # 4 jobs: omitting job 2 (25%) stays under the 30% mass-expiry breaker.
    jobs_run1 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("2", "Job Two", "Co B"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]
    jobs_run2 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]  # omit job 2's only posting

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run1),
    ):
        run_command("remotive")

    # Jobs start as PENDING_REVIEW; only ACTIVE jobs expire by absence.
    Job.objects.all().update(status=Job.Status.ACTIVE)

    for _ in range(2):
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_run2),
        ):
            run_command("remotive")

    job_two = Job.objects.get(title="Job Two")
    job_one = Job.objects.get(title="Job One")
    assert job_two.status == Job.Status.EXPIRED
    assert job_two.expired_at is not None
    assert job_one.status == Job.Status.ACTIVE  # still present


@pytest.mark.django_db
def test_job_stays_active_when_one_posting_still_present() -> None:
    """A job whose posting is still present is not expired while the other
    job's posting is omitted twice."""
    make_source(complete_snapshot=True)
    jobs_run1 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("2", "Job Two", "Co B"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]
    jobs_run2 = [
        _normalized_job("1", "Job One", "Co A"),
        _normalized_job("3", "Job Three", "Co C"),
        _normalized_job("4", "Job Four", "Co D"),
    ]  # omit job 2 only (25%)

    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run1),
    ):
        run_command("remotive")

    # Only ACTIVE jobs expire by absence.
    Job.objects.all().update(status=Job.Status.ACTIVE)

    for _ in range(2):
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_run2),
        ):
            run_command("remotive")

    job_one = Job.objects.get(title="Job One")
    job_two = Job.objects.get(title="Job Two")
    assert job_one.status == Job.Status.ACTIVE  # still present
    assert job_two.status == Job.Status.EXPIRED  # its only posting gone
    assert job_two.expired_at is not None


# ── rolling-window sources never expire by absence ──────────────────────


@pytest.mark.django_db
def test_rolling_window_source_does_not_increment_missing_runs() -> None:
    make_source(complete_snapshot=False)  # RSS-style rolling window
    jobs_run1 = [_normalized_job("1", "Job One", "Co A")]
    jobs_run2: list[NormalizedJob] = []  # omit the job

    for jobs in (jobs_run1, jobs_run2, jobs_run2):
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs),
        ):
            run_command("remotive")

    posting = Posting.objects.get(external_id="1")
    posting.refresh_from_db()
    assert posting.missing_runs == 0
    assert posting.gone_at is None


# ── complete=false guard ────────────────────────────────────────────────


@pytest.mark.django_db
def test_non_complete_run_never_changes_missing_runs() -> None:
    """An incomplete run (processing error -> complete=False) never changes
    missing_runs or gone_at, even when postings are omitted."""
    make_source(complete_snapshot=True)
    jobs_run1 = [_normalized_job("1", "Job One", "Co A")]
    with patch(
        "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
        return_value=_make_result(jobs_run1),
    ):
        run_command("remotive")

    # Seed state: one prior omission, not yet at the gone threshold.
    posting = Posting.objects.get(external_id="1")
    posting.missing_runs = 1
    posting.gone_at = None
    posting.save(update_fields=["missing_runs", "gone_at"])

    # Run 2 omits the posting but a processing error makes the run incomplete
    # (complete=False). Absence rules must not run.
    with (
        patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result([]),  # omit the posting
        ),
        patch(
            "apps.ingest.pipeline.process",
            side_effect=RuntimeError("processing error"),
        ),
    ):
        run_command("remotive")

    posting.refresh_from_db()
    # The run was incomplete, so missing_runs/gone_at are unchanged.
    assert posting.missing_runs == 1
    assert posting.gone_at is None


# ── source isolation ────────────────────────────────────────────────────


@pytest.mark.django_db
def test_one_source_failing_leaves_another_source_jobs_untouched() -> None:
    """Absence rules are per-source: source A's omissions never touch source B."""
    source_a = make_source(slug="remotive", complete_snapshot=True)
    # Source B must be api_json (complete_snapshot=True is invalid for RSS).
    # Use a temp YAML file so the slug doesn't collide with weworkremotely.yml.
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        config_path = Path(tmpdir) / "test-source-b.yml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "slug": "test-source-b",
                    "name": "Test Source B",
                    "kind": "api_json",
                    "schedule": "0 6 * * *",
                    "daily_fetch_limit": 4,
                    "freshness_limit_hours": 7,
                    "urls": ["https://example.com/rss"],
                    "response_key": "jobs",
                    "complete_snapshot": True,
                }
            ),
            encoding="utf-8",
        )
        source_b = make_source(
            slug="test-source-b", complete_snapshot=True, kind=Source.Kind.API_JSON
        )
        # Source A has 4 jobs so omitting 1 (25%) stays under the 30% breaker.
        jobs_a = [
            _normalized_job("1", "Job A1", "Co A", source_slug="remotive"),
            _normalized_job("2", "Job A2", "Co A", source_slug="remotive"),
            _normalized_job("3", "Job A3", "Co A", source_slug="remotive"),
            _normalized_job("4", "Job A4", "Co A", source_slug="remotive"),
        ]
        jobs_b = [_normalized_job("10", "Job B", "Co B", source_slug="test-source-b")]

        # Run both sources once.
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_a),
        ):
            run_command("remotive")
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_b),
        ):
            run_command("test-source-b", sources_dir=tmpdir)

    # Source A omits job 2 twice (25% each time, under the breaker).
    jobs_a_minus_one = [j for j in jobs_a if j.external_id != "2"]
    for _ in range(2):
        with patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            return_value=_make_result(jobs_a_minus_one),
        ):
            run_command("remotive")

    # Source A's collection fails on a subsequent run -> source B untouched.
    with (
        patch(
            "apps.sources.management.commands.sync_source.RemotiveCollector.collect",
            side_effect=RuntimeError("source A down"),
        ),
        pytest.raises(RuntimeError),
    ):
        run_command("remotive")

    posting_a2 = Posting.objects.get(source=source_a, external_id="2")
    posting_b = Posting.objects.get(source=source_b, external_id="10")
    posting_a2.refresh_from_db()
    posting_b.refresh_from_db()
    assert posting_a2.missing_runs == 2
    assert posting_a2.gone_at is not None
    assert posting_b.missing_runs == 0  # untouched by source A's absence/failure
    assert posting_b.gone_at is None
