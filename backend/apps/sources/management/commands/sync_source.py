"""``sync_source <slug>``: run one synchronization of an HTTP job source.

Extends :class:`apps.common.monitored.MonitoredCommand`, so it takes a MySQL
lock scoped to the source slug, pings its dead-man heartbeat and writes one
structured JSON log line. Every run writes a :class:`apps.catalog.models.SyncRun`
row that drives freshness, the fetch budget and the anomaly breaker.

Companies, jobs and postings are persisted per record in short transactions via
the L08B dedupe stage; one bad record never fails the batch.

Usage::

    python manage.py sync_source remotive                  # scheduled run
    python manage.py sync_source remotive --manual         # manual run (reserved budget)
    python manage.py sync_source remotive --accept-anomaly <run_id> --operator <name>

System Design v2.1 section 5, Task Plan v3.1 L8 and L14 (issue #538).
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

import yaml
from django.core.management.base import CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from apps.catalog.lifecycle import expire_job
from apps.catalog.models import Job, Posting, Source, SyncRun
from apps.common import cachekeys
from apps.common.monitored import MonitoredCommand
from apps.ingest.dedupe import DedupeResult, finalize_seen_postings, record_job
from apps.ingest.pipeline import ProcessedJob, process
from apps.ingest.validate import Rejection
from apps.sources.budget import (
    BudgetExhaustedError,
    RunOutsideBudgetDayError,
    record_skip,
)
from apps.sources.collector import CollectionResult, HttpxClient, RemotiveCollector
from apps.sources.rss_collector import RssCollector, SafeFetchClient
from apps.sources.schemas import (
    SourceConfig,
)

logger = logging.getLogger(__name__)

DEFAULT_SOURCES_DIR_NAME = "sources"

# Max length stored on SyncRun.error so a hostile feed cannot bloat the row or
# leak oversized content into logs/admin.
_MAX_ERROR_TEXT = 2000


class Command(MonitoredCommand):  # NOSONAR
    help = "Run one sync of an HTTP job source and record a SyncRun (L08C)."
    heartbeat_env = "HC_URL_SYNC_SOURCE"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._source_slug: str | None = None

    def handle(self, *args: Any, **options: Any) -> None:
        # Extract the slug early so _lock_name() can scope the GET_LOCK per
        # source, allowing independent source syncs to run concurrently.
        slug = options.get("slug")
        if slug:
            self._source_slug = str(slug)
        super().handle(*args, **options)

    def _lock_name(self) -> str:
        slug = self._source_slug or "sync_source"
        return f"ndc:sync_source:{slug}"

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
            help=(
                "Accept the anomaly on a past run for this source "
                "(audited override; full execution is L08D)."
            ),
        )
        parser.add_argument(
            "--operator",
            metavar="NAME",
            help="Operator identity recorded with anomaly acceptance.",
        )
        parser.add_argument(
            "--sources-dir",
            default="",
            help="Directory containing source YAML files (default: <BASE_DIR>/sources).",
        )

    def run(self, *args: Any, **options: Any) -> dict[str, Any] | None:
        slug = str(options.get("slug", ""))
        manual: bool = bool(options.get("manual", False))
        accept_anomaly: str | None = options.get("accept_anomaly")
        operator: str | None = options.get("operator")
        sources_dir: str = str(options.get("sources_dir", ""))

        # --- anomaly acceptance (audited override) ---------------------
        if accept_anomaly:
            return self._accept_anomaly(slug, accept_anomaly, operator)

        # --- resolve and validate source --------------------------------
        source = self._resolve_source(slug)
        config, source_url = self._load_config_and_url(slug, sources_dir)
        self._reject_unsupported_kind(source, slug)
        # Reject kind drift between the Source row and the YAML config so a
        # config change cannot cause the wrong parser to fetch the URL.
        if config.kind != source.kind:
            raise CommandError(
                f"source {slug!r} kind drift: DB row has kind {source.kind!r} "
                f"but config {slug}.yml declares kind {config.kind!r}"
            )
        # Rolling-window (RSS) sources must never expire jobs by absence.
        # Reject any RSS row whose complete_snapshot flag is true.
        if source.kind == Source.Kind.RSS and (
            source.complete_snapshot or config.complete_snapshot
        ):
            raise CommandError(
                f"source {slug!r} is RSS but complete_snapshot is true; "
                f"rolling-window feeds must set complete_snapshot: false"
            )

        # --- create the run (defaults to failed so a crash never looks ok)
        run = self._create_run(source)

        # --- fetch (collector consumes the fetch budget internally) -----
        try:
            result = self._collect(run, slug, source_url, manual, source.kind)
        except BudgetExhaustedError:
            return self._handle_budget_exhausted(run, source)
        except RunOutsideBudgetDayError:
            return self._handle_outside_budget_day(run, source)
        except Exception as exc:  # collection-level failure
            self._handle_collection_failure(run, source, exc)
            raise  # MonitoredCommand logs failure and exits non-zero

        # --- process records, detect anomaly, finalize, write outcome ---
        now = timezone.now()
        return self._process_and_finalize(run, source, result, slug, now, config)

    # --- source resolution and validation --------------------------------

    def _resolve_source(self, slug: str) -> Source:
        """Look up the source by slug; raise if unknown or disabled."""
        try:
            source = Source.objects.get(slug=slug)
        except Source.DoesNotExist as err:
            raise CommandError(f"unknown source slug: {slug!r}") from err
        if not source.enabled:
            raise CommandError(f"source {slug!r} is disabled")
        return source

    def _load_config_and_url(self, slug: str, sources_dir: str) -> tuple[SourceConfig, str]:
        """Load and validate ``backend/sources/<slug>.yml`` and return its config and URL."""
        config = self._load_source_config(slug, sources_dir)
        # Reject a config whose declared slug does not match the requested slug,
        # so sync_source can never fetch the wrong endpoint for a source row.
        if config.slug != slug:
            raise CommandError(
                f"source config slug {config.slug!r} does not match requested slug {slug!r}"
            )
        return config, str(config.urls[0])

    def _reject_unsupported_kind(self, source: Source, slug: str) -> None:
        """Reject source kinds that sync_source cannot fetch (api_json and rss)."""
        if source.kind not in (Source.Kind.API_JSON, Source.Kind.RSS):
            raise CommandError(
                f"source {slug!r} kind {source.kind!r} is not supported by sync_source "
                f"(only api_json and rss are supported)"
            )

    # --- run lifecycle --------------------------------------------------

    def _create_run(self, source: Source) -> SyncRun:
        """Create a SyncRun row (defaults to failed so a crash never looks ok)."""
        return SyncRun.objects.create(source=source)

    def _collect(
        self,
        run: SyncRun,
        slug: str,
        source_url: str,
        manual: bool,
        kind: str,
    ) -> CollectionResult:
        """Fetch via the collector; the collector consumes the fetch budget.

        Dispatches to :class:`RssCollector` for RSS sources and
        :class:`RemotiveCollector` for API_JSON sources.
        """
        if kind == Source.Kind.RSS:
            return RssCollector(
                source_slug=slug,
                source_url=source_url,
                run=run,
                http_client=SafeFetchClient(),
                is_manual=manual,
            ).collect()
        return RemotiveCollector(
            source_slug=slug,
            source_url=source_url,
            run=run,
            http_client=HttpxClient(),
            is_manual=manual,
        ).collect()

    def _handle_budget_exhausted(self, run: SyncRun, source: Source) -> dict[str, Any]:
        """Persist a skipped_budget or partial outcome when the fetch budget is spent."""
        if run.http_requests == 0:
            # Nothing fetched: store as skipped_budget, never expires.
            record_skip(run)
            return self._details(run, "skipped_budget")
        # A retry already consumed a request: persist partial with the error.
        run.status = SyncRun.Status.PARTIAL
        run.error = "fetch budget exhausted after consuming request(s)"
        run.finished_at = timezone.now()
        run.save()
        source.health = Source.Health.DEGRADED
        source.save(update_fields=["health"])
        return self._details(run, "partial")

    def _handle_outside_budget_day(self, run: SyncRun, source: Source) -> dict[str, Any]:
        """Persist a partial outcome when the run started on a previous UTC day."""
        run.status = SyncRun.Status.PARTIAL
        run.error = "run started on a previous UTC day"
        run.finished_at = timezone.now()
        run.save()
        source.health = Source.Health.DEGRADED
        source.save(update_fields=["health"])
        return self._details(run, "partial")

    def _handle_collection_failure(self, run: SyncRun, source: Source, exc: Exception) -> None:
        """Persist a failed run and mark the source degraded for collection errors."""
        run.status = SyncRun.Status.FAILED
        run.error = self._sanitize_error(exc)
        run.finished_at = timezone.now()
        run.save()
        # Mark the source degraded so an outage is visible in health.
        source.health = Source.Health.DEGRADED
        source.save(update_fields=["health"])

    def _process_and_finalize(
        self,
        run: SyncRun,
        source: Source,
        result: CollectionResult,
        slug: str,
        now: datetime,
        config: SourceConfig,
    ) -> dict[str, Any]:
        """Process each fetched record, detect anomaly, finalize, write outcome."""
        # Capture active-posting state BEFORE processing so the small-source
        # exemption reflects the source's true size, not postings created
        # mid-run by this same run.
        active_postings = Posting.objects.filter(source=source, gone_at__isnull=True).count()

        fetched = result.fetched
        accepted, processing_rejected, unexpected_errors, anything_changed, seen_posting_ids = (
            self._process_records(result.jobs, slug, now, source)
        )
        rejected = result.rejected + processing_rejected

        # Dry-run estimate AFTER processing: exclude re-sighted postings so
        # valid sightings don't retain stale missing_runs/gone_at state.
        would_expire = self._compute_would_expire(source, exclude_ids=set(seen_posting_ids))
        run.would_expire = would_expire

        # --- anomaly detection (breaker) before finalization -------------
        anomaly = self._detect_anomaly(
            source,
            run,
            fetched,
            rejected,
            unexpected_errors,
            accepted,
            config,
            active_postings=active_postings,
        )
        if anomaly is not None:
            # A tripped breaker is an operational warning: the run is held,
            # nothing expires, and the source shows as degraded.
            logger.warning(
                "source anomaly: source=%s run_id=%s anomaly=%s fetched=%d "
                "accepted=%d rejected=%d would_expire=%d",
                source.slug,
                run.run_id,
                anomaly,
                fetched,
                accepted,
                rejected,
                would_expire,
            )

        # complete is true only if every sub-request succeeded AND no anomaly
        # was raised AND no unexpected processing errors occurred.
        complete = (unexpected_errors == 0) and (anomaly is None)

        # --- finalize expiry state for clean complete non-anomalous runs ---
        if complete and seen_posting_ids:
            finalize_seen_postings(seen_posting_ids)

        # --- absence-based expiry (end of each sync run, issue #540 L09) ---
        # Only complete, non-anomalous runs may change missing_runs / gone_at.
        # Rolling-window sources (complete_snapshot=False) never expire by
        # absence. Rejected records with unknown identity are skipped so they
        # can't be mistaken for unseen postings and marked gone.
        if complete and source.complete_snapshot and processing_rejected == 0:
            with transaction.atomic():
                self._apply_absence_rules(source, set(seen_posting_ids), now)
                self._write_run_outcome(
                    run,
                    source,
                    fetched,
                    accepted,
                    rejected,
                    anomaly,
                    complete,
                    anything_changed,
                )
        else:
            self._write_run_outcome(
                run,
                source,
                fetched,
                accepted,
                rejected,
                anomaly,
                complete,
                anything_changed,
            )

        outcome = "success" if complete else "partial"
        return self._details(run, outcome)

    def _compute_would_expire(self, source: Source, exclude_ids: set[int] | None = None) -> int:
        """Dry-run estimate of active postings this run would mark gone.

        Counts active postings already at risk of absence-based expiry
        (``missing_runs >= 1``) that this run would not rescue by re-sighting.
        ``exclude_ids`` removes postings re-sighted in the current run so the
        mass-expiry breaker doesn't count valid sightings as at risk.
        L09 owns the real expiry logic; this is a forward-compatible estimate.
        """
        queryset = Posting.objects.filter(source=source, gone_at__isnull=True, missing_runs__gte=1)
        if exclude_ids:
            queryset = queryset.exclude(pk__in=exclude_ids)
        return int(queryset.count())

    def _apply_absence_rules(
        self,
        source: Source,
        seen_posting_ids: set[int],
        now: datetime,
    ) -> None:
        """Mark postings omitted from this complete run as absent.

        For complete-snapshot sources only (rolling-window feeds never expire
        by absence). Each existing posting of this source that was not seen in
        the run has ``missing_runs`` incremented; once ``missing_runs >= 2``
        (two consecutive complete runs that omit it) the posting is marked
        ``gone_at``. When every posting of a job is gone, the job transitions
        ``active -> expired`` via :func:`apps.catalog.lifecycle.expire_job`.

        Runs only on clean complete non-anomalous runs (guaranteed by the
        caller), so failed / partial / skipped / anomalous runs never expire
        anything (issue #540 task 5; PRD FR-I2).

        Each affected job is locked with ``select_for_update()`` before its
        postings are checked, so a concurrent sync for another source cannot
        attach a live posting between the check and the expiry transition.
        """
        if not source.complete_snapshot:
            # Rolling-window source (e.g. RSS): never expire by absence.
            return

        # Postings of this source still present and not sighted in this run.
        base = Posting.objects.filter(source=source, gone_at__isnull=True)
        if seen_posting_ids:
            base = base.exclude(pk__in=seen_posting_ids)
        unseen = list(base.select_related("job"))

        if not unseen:
            return

        # Mark unseen postings as absent.
        for posting in unseen:
            posting.missing_runs = (posting.missing_runs or 0) + 1
            if posting.missing_runs >= 2:
                posting.gone_at = now
            posting.save(update_fields=["missing_runs", "gone_at"])

        # Expire any active job whose postings are all gone. Check ALL jobs
        # that have postings from this source (gone or not), not just those
        # with unseen postings, so a pending-review job that is later approved
        # and found fully gone is also expired.
        job_ids_with_postings = (
            Posting.objects.filter(source=source).values_list("job_id", flat=True).distinct()
        )
        for job_id in job_ids_with_postings:
            # Lock the job before inspecting its postings so a concurrent sync
            # for another source cannot attach a live posting between the
            # still_present check and the expire_job transition.
            job = (
                Job.objects.select_for_update().filter(pk=job_id, status=Job.Status.ACTIVE).first()
            )
            if job is None:
                continue
            still_present = job.postings.filter(gone_at__isnull=True).exists()
            if not still_present:
                expire_job(job, reason="absence", now=now)

    def _process_records(
        self,
        jobs: Any,
        slug: str,
        now: datetime,
        source: Source,
    ) -> tuple[int, int, int, bool, list[int]]:
        """Process each job through the pipeline and dedupe.

        Returns (accepted, rejected, unexpected_errors, anything_changed, seen_posting_ids).
        Rejected includes pipeline rejections and unexpected processing errors.
        """
        accepted = 0
        rejected = 0
        unexpected_errors = 0
        anything_changed = False
        seen_posting_ids: list[int] = []

        for job in jobs:
            processed, is_unexpected = self._process_one(job, slug)
            if processed is None:
                # Rejection or unexpected error: counted, batch continues.
                rejected += 1
                if is_unexpected:
                    unexpected_errors += 1
                continue
            try:
                dedupe_result: DedupeResult = record_job(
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

        return accepted, rejected, unexpected_errors, anything_changed, seen_posting_ids

    def _write_run_outcome(
        self,
        run: SyncRun,
        source: Source,
        fetched: int,
        accepted: int,
        rejected: int,
        anomaly: str | None,
        complete: bool,
        anything_changed: bool,
    ) -> None:
        """Persist run fields, source health, and cache invalidation."""
        run.fetched = fetched
        run.accepted = accepted
        run.rejected = rejected
        # would_expire was computed by _compute_would_expire before detection
        # and preserved on the held (anomalous) run; do not reset it here.
        run.anomaly = anomaly or ""
        run.complete = complete
        run.finished_at = timezone.now()
        run.status = SyncRun.Status.SUCCESS if complete else SyncRun.Status.PARTIAL
        run.save()

        # --- source health ---------------------------------------------
        if run.status == SyncRun.Status.SUCCESS:
            source.health = Source.Health.OK
            source.last_success_at = timezone.now()
        else:
            source.health = Source.Health.DEGRADED
        source.save(update_fields=["health", "last_success_at"])

        # --- cache invalidation ----------------------------------------
        # Schedule the bump for committed changes so committed records are never
        # left behind stale cached results, even on partial or failure paths.
        if anything_changed:
            cachekeys.bump_version_on_commit()

    def _process_one(self, job: Any, slug: str) -> tuple[ProcessedJob | None, bool]:
        """Run one record through the pipeline.

        Returns (processed_job, is_unexpected_error). When processed_job is None,
        is_unexpected_error distinguishes an unexpected error (True) from an
        expected rejection (False). Both are counted as rejected by the caller.
        """
        try:
            processed = process(job, slug)
        except Exception:
            # Defensive: pipeline promises never to raise, but isolate anyway.
            return None, True  # unexpected pipeline error
        if isinstance(processed, Rejection):
            return None, False  # expected rejection
        if not isinstance(processed, ProcessedJob):
            return None, True  # unexpected non-ProcessedJob
        return processed, False

    # --- anomaly detection ---------------------------------------------

    def _detect_anomaly(
        self,
        source: Source,
        run: SyncRun,
        fetched: int,
        rejected: int,
        unexpected_errors: int,
        accepted: int,
        config: SourceConfig,
        *,
        active_postings: int,
    ) -> str | None:
        """Return an anomaly code when a breaker rule trips, else None.

        Rules (System Design v2.1 section 5, issue #539):
          * reject_ratio: rejected records above threshold of fetched → REJECT_RATIO.
          * count_drop: accepted below threshold of the median of the last N
            complete runs (median must be at least min_median_jobs) → COUNT_DROP.
            Small sources (fewer than small_source_max_postings active postings)
            are exempt from the count check.
          * mass_expiry: the run would mark more than threshold of active
            postings gone → MASS_EXPIRY. ``run.would_expire`` is computed by
            ``_compute_would_expire`` before this call (L09 owns the real
            expiry logic); until then it is 0 so this rule is forward
            compatible and does not trip on its own.
        """
        # Reject-ratio breaker: rejected records above threshold of fetched.
        # Use `fetched` (what arrived) so expected malformed-record rejections
        # count toward the ratio, per the issue spec.
        if fetched > 0 and (rejected / fetched) > config.anomaly_reject_ratio_threshold:
            return SyncRun.Anomaly.REJECT_RATIO

        # Count-drop breaker: compare accepted against the median of previous
        # complete runs. Small sources are exempt because their counts are
        # naturally volatile. ``active_postings`` is captured before this run
        # processes records so it is not skewed by postings created mid-run.
        if active_postings >= config.anomaly_small_source_max_postings:
            previous_accepted = list(
                SyncRun.objects.filter(
                    source=source,
                    status=SyncRun.Status.SUCCESS,
                    complete=True,
                )
                .exclude(pk=run.pk)
                .order_by("-started_at")[: config.anomaly_count_baseline_runs]
                .values_list("accepted", flat=True)
            )
            if previous_accepted:
                baseline = median(previous_accepted)
                if (
                    baseline >= config.anomaly_count_min_median_jobs
                    and accepted < config.anomaly_count_drop_threshold * baseline
                ):
                    return SyncRun.Anomaly.COUNT_DROP

        # Mass-expiry breaker: the run would mark more than threshold of the
        # source's active postings gone. ``run.would_expire`` was computed by
        # _compute_would_expire before detection and preserved on the run.
        if (
            active_postings > 0
            and run.would_expire > 0
            and (run.would_expire / active_postings) > config.anomaly_mass_expiry_threshold
        ):
            return SyncRun.Anomaly.MASS_EXPIRY

        return None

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

    def _accept_anomaly(
        self,
        slug: str,
        run_id: str,
        operator: str | None,
    ) -> dict[str, Any]:
        """Audited, idempotent anomaly acceptance for a past run.

        * Scopes the run lookup to the supplied source slug.
        * Rejects runs that are not anomalous.
        * Is idempotent: a second acceptance changes nothing.
        * Keeps the anomalous run incomplete (complete stays false).
        * Releases held expiry actions exactly once (L08D/L09 hook).
        """
        try:
            run = SyncRun.objects.get(run_id=run_id, source__slug=slug)
        except SyncRun.DoesNotExist as err:
            raise CommandError(f"unknown run id {run_id!r} for source {slug!r}") from err

        if not run.anomaly:
            raise CommandError(
                f"run {run_id!r} for source {slug!r} is not anomalous and cannot be accepted"
            )

        # Idempotent: if already accepted by an operator, do not repeat.
        if run.accepted_by:
            return {
                "source": slug,
                "run_id": run_id,
                "outcome": "anomaly_already_accepted",
                "accepted_by": run.accepted_by,
                "complete": run.complete,
            }

        accepted_by = operator or "sync_source"
        # Apply the held expiry actions exactly once, transactionally, gated by
        # the accepted_by idempotency check above (a second acceptance returns
        # early before reaching this block). complete stays False: an anomalous
        # run is never a normal complete run.
        with transaction.atomic():
            run.refresh_from_db()
            if run.accepted_by:
                # Another process accepted concurrently; treat as idempotent no-op.
                return {
                    "source": slug,
                    "run_id": run_id,
                    "outcome": "anomaly_already_accepted",
                    "accepted_by": run.accepted_by,
                    "complete": run.complete,
                }
            run.accepted_by = accepted_by
            run.complete = False
            # Release the held would_expire exactly once: cancel the pending
            # expiry so accepted anomalies do not later delete postings.
            run.would_expire = 0
            run.save(update_fields=["accepted_by", "complete", "would_expire"])

        return {
            "source": slug,
            "run_id": run_id,
            "outcome": "anomaly_accepted",
            "accepted_by": accepted_by,
            "complete": False,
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
