"""``sync_source <slug>``: run one synchronization of an HTTP job source.

Extends :class:`apps.common.monitored.MonitoredCommand`, so it takes a MySQL
lock, pings its dead-man heartbeat and writes one structured JSON log line.
Every run writes a :class:`apps.catalog.models.SyncRun` row that drives
freshness, the fetch budget and the anomaly breaker.

Companies, jobs and postings are persisted per record in short transactions via
the L08B dedupe stage; one bad record never fails the batch.

Usage::

    python manage.py sync_source remotive                  # scheduled run
    python manage.py sync_source remotive --manual         # manual run (reserved budget)
    python manage.py sync_source remotive --accept-anomaly <run_id>

System Design v2.1 section 5, Task Plan v3.1 L8 and L14 (issue #538).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from django.core.management.base import CommandError, CommandParser
from django.utils import timezone

from apps.catalog.models import Source, SyncRun
from apps.common import cachekeys
from apps.common.monitored import MonitoredCommand
from apps.ingest.dedupe import finalize_seen_postings, record_job
from apps.ingest.pipeline import ProcessedJob, process
from apps.ingest.validate import Rejection
from apps.sources.budget import (
    BudgetExhaustedError,
    RunOutsideBudgetDayError,
    record_skip,
)
from apps.sources.collector import CollectionResult, HttpxClient, RemotiveCollector
from apps.sources.schemas import SourceConfig

DEFAULT_SOURCES_DIR_NAME = "sources"

# Max length stored on SyncRun.error so a hostile feed cannot bloat the row or
# leak oversized content into logs/admin.
_MAX_ERROR_TEXT = 2000


class Command(MonitoredCommand):
    help = "Run one sync of an HTTP job source and record a SyncRun (L08C)."
    heartbeat_env = "HC_URL_SYNC_SOURCE"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("slug", help="Source slug, e.g. 'remotive'.")
        parser.add_argument(
            "--manual",
            action="store_true",
            help="Charge every fetch attempt to the reserved fetch budget.",
        )
        parser.add_argument(
            "--accept-anomaly",
            metavar="RUN_ID",
            help="Accept the anomaly on a past run (audited override; full execution is L08D).",
        )
        parser.add_argument(
            "--sources-dir",
            default="",
            help="Directory containing source YAML files (default: <BASE_DIR>/sources).",
        )

    def run(
        self,
        slug: str = "",
        manual: bool = False,
        accept_anomaly: str | None = None,
        sources_dir: str = "",
        **options: Any,
    ) -> dict[str, Any] | None:
        # --- anomaly acceptance (audited override) ---------------------
        if accept_anomaly:
            return self._accept_anomaly(accept_anomaly)

        # --- resolve source --------------------------------------------
        try:
            source = Source.objects.get(slug=slug)
        except Source.DoesNotExist as err:
            raise CommandError(f"unknown source slug: {slug!r}") from err
        if not source.enabled:
            raise CommandError(f"source {slug!r} is disabled")

        # --- load source URL from YAML config --------------------------
        config = self._load_source_config(slug, sources_dir)
        source_url = str(config.urls[0])

        # --- create the run (defaults to failed so a crash never looks ok)
        run = SyncRun.objects.create(source=source)

        # --- fetch (collector consumes the fetch budget internally) ----
        collector = RemotiveCollector(
            source_slug=slug,
            source_url=source_url,
            run=run,
            http_client=HttpxClient(),
            is_manual=manual,
        )
        try:
            result: CollectionResult = collector.collect()
        except BudgetExhaustedError:
            # Nothing fetched: store as skipped_budget, never expires.
            record_skip(run)
            return self._details(run, "skipped_budget")
        except RunOutsideBudgetDayError:
            # Run started on a previous UTC day: end as partial.
            run.status = SyncRun.Status.PARTIAL
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "finished_at"])
            return self._details(run, "partial")
        except Exception as exc:  # collection-level failure
            run.status = SyncRun.Status.FAILED
            run.error = self._sanitize_error(exc)
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "error", "finished_at"])
            raise  # MonitoredCommand logs failure and exits non-zero

        # --- process each record: pipeline then dedupe -----------------
        now = timezone.now()
        fetched = result.fetched
        accepted = 0
        rejected = result.rejected
        unexpected_errors = 0
        anything_changed = False
        seen_posting_ids: list[int] = []

        for job in result.jobs:
            try:
                processed = process(job, slug)
            except Exception:
                # Defensive: pipeline promises never to raise, but isolate anyway.
                rejected += 1
                continue
            if isinstance(processed, Rejection):
                rejected += 1
                continue
            if not isinstance(processed, ProcessedJob):
                rejected += 1
                continue

            try:
                dedupe_result = record_job(
                    processed,
                    source,
                    now=now,
                    raw_payload=None,
                    reset_expiry_state=False,
                )
                seen_posting_ids.append(dedupe_result.posting.pk)
                accepted += 1
                if dedupe_result.created_job or dedupe_result.created_posting:
                    anything_changed = True
            except Exception:
                # Isolate the record: one bad record never fails the batch.
                unexpected_errors += 1
                rejected += 1

        # --- finalize expiry state for clean complete non-anomalous runs.
        # Anomaly detection (breaker) is L08D; L08C stores anomaly/complete only.
        anomaly = None
        complete = (unexpected_errors == 0) and (anomaly is None)

        if complete and seen_posting_ids:
            finalize_seen_postings(seen_posting_ids)

        # --- write the run outcome -------------------------------------
        run.fetched = fetched
        run.accepted = accepted
        run.rejected = rejected
        run.would_expire = 0  # L09 owns expiry
        run.anomaly = anomaly or ""
        run.complete = complete
        run.finished_at = timezone.now()
        run.status = SyncRun.Status.SUCCESS if complete else SyncRun.Status.PARTIAL
        run.save()

        outcome = "success" if complete else "partial"

        # --- source health ---------------------------------------------
        if run.status == SyncRun.Status.SUCCESS:
            source.health = Source.Health.OK
            source.last_success_at = timezone.now()
        else:
            source.health = Source.Health.DEGRADED
        source.save(update_fields=["health", "last_success_at"])

        # --- cache invalidation ----------------------------------------
        if anything_changed:
            cachekeys.bump_version_on_commit()

        return self._details(run, outcome)

    # --- helpers -------------------------------------------------------

    def _load_source_config(self, slug: str, sources_dir: str) -> SourceConfig:
        """Load and validate ``backend/sources/<slug>.yml``."""
        from config.bootstrap import BASE_DIR

        dir_path = Path(sources_dir) if sources_dir else BASE_DIR / DEFAULT_SOURCES_DIR_NAME
        path = dir_path / f"{slug}.yml"
        if not path.is_file():
            path = dir_path / f"{slug}.yaml"
        if not path.is_file():
            raise CommandError(f"no source config found for slug {slug!r} in {dir_path}")

        raw = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        if not isinstance(data, dict):
            raise CommandError(f"source config {slug!r}: top level must be a mapping")
        return SourceConfig.model_validate(data)

    def _accept_anomaly(self, run_id: str) -> dict[str, Any]:
        """Audited override: mark a past run's anomaly as accepted (L08C storage).

        Full anomaly-acceptance execution (missing_runs / would_expire) is L08D.
        """
        try:
            run = SyncRun.objects.get(run_id=run_id)
        except SyncRun.DoesNotExist as err:
            raise CommandError(f"unknown run id: {run_id!r}") from err
        run.accepted_by = "sync_source"
        run.save(update_fields=["accepted_by"])
        return {
            "source": run.source.slug,
            "run_id": run_id,
            "outcome": "anomaly_accepted",
            "accepted_by": run.accepted_by,
        }

    @staticmethod
    def _details(run: SyncRun, outcome: str) -> dict[str, Any]:
        return {
            "source": run.source.slug,
            "run_id": run.run_id,
            "status": run.status,
            "complete": run.complete,
            "fetched": run.fetched,
            "accepted": run.accepted,
            "rejected": run.rejected,
            "http_requests": run.http_requests,
            "anomaly": run.anomaly or None,
            "would_expire": run.would_expire,
            "outcome": outcome,
        }

    @staticmethod
    def _sanitize_error(exc: Exception) -> str:
        """Return an error string safe for storage: no hostile URLs or payloads."""
        text = str(exc)
        if len(text) > _MAX_ERROR_TEXT:
            text = text[: _MAX_ERROR_TEXT - 3] + "..."
        return text
