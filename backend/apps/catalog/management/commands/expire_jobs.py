"""``expire_jobs``: daily age and close-date expiry (issue #540, L09 Expiry).

Runs once a day (``0 21 * * *``, midnight EAT) and expires active jobs whose
explicit close date has passed or whose permitted age has been exceeded.

Absence-based expiry is NOT handled here: it is applied at the end of each
sync run in ``apps.sources.management.commands.sync_source``. This command is
age and close dates only, per the issue specification.

Extends :class:`apps.common.monitored.MonitoredCommand`, so it takes a MySQL
``GET_LOCK`` (one run at a time), pings its dead-man heartbeat, writes one
structured JSON log line, and exits non-zero on failure.

Usage::

    python manage.py expire_jobs
    python manage.py expire_jobs --now 2026-12-31T21:00:00Z   # tests only
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from django.core.management.base import CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from apps.catalog.lifecycle import expire_job
from apps.catalog.models import Job, Source
from apps.common.monitored import MonitoredCommand

logger = logging.getLogger(__name__)

#: Maximum age (days) for a job from a rolling-window source before age expiry.
#: Rolling-window sources (complete_snapshot=False, e.g. RSS) never expire by
#: absence; age (45 days) or close date is the only expiry path (issue #540 T3,
#: PRD section 9).
ROLLING_WINDOW_MAX_AGE_DAYS = 45

#: Maximum age (days) for an employer listing with no close date (issue #540 T4,
#: PRD section 9). Deferred until employer submissions (L16) exist; kept as a
#: constant so it is ready to activate when the employer source lands.
EMPLOYER_MAX_AGE_DAYS = 60


class Command(MonitoredCommand):  # NOSONAR
    help = "Expire active jobs by age and close date (L09 expiry)."
    heartbeat_env = "HC_URL_EXPIRE_JOBS"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--now",
            metavar="ISO8601",
            help="Clock to use for age / close-date comparisons (default: now). Tests only.",
        )

    def run(self, *args: Any, **options: Any) -> dict[str, Any] | None:
        now_str = options.get("now")
        if now_str:
            now = datetime.fromisoformat(now_str)
            if now.tzinfo is None:
                now = timezone.make_aware(now)
        else:
            now = timezone.now()
        return self._expire(now)

    # --- expiry -----------------------------------------------------------

    def _expire(self, now: datetime) -> dict[str, Any]:
        """Evaluate every active job for age / close-date expiry.

        Returns a summary dict for the heartbeat log.
        """
        expired_close_date = 0
        expired_age = 0
        errors = 0

        # Active jobs, oldest first. Idempotent: expire_job no-ops when a job
        # is already expired, so an interrupted run can be re-run safely.
        # Prefetch postings and sources once to avoid N+1 queries in the sweep.
        active_jobs = (
            Job.objects.filter(status=Job.Status.ACTIVE)
            .order_by("posted_at")
            .prefetch_related("postings__source")
        )

        for job in active_jobs.iterator(chunk_size=200):
            try:
                with transaction.atomic():
                    # Re-lock the row inside the transaction so concurrent
                    # expire_jobs runs cannot double-expire.
                    locked = (
                        Job.objects.select_for_update()
                        .filter(pk=job.pk, status=Job.Status.ACTIVE)
                        .first()
                    )
                    if locked is None:
                        # Another run already expired this job.
                        continue

                    # --- close date -------------------------------------
                    if locked.closes_at is not None and locked.closes_at <= now:
                        result = expire_job(locked, reason="close_date", now=now)
                        if result is not None:
                            expired_close_date += 1
                        continue

                    # --- age --------------------------------------------
                    # Employer listings: close date (handled above), else 60
                    # days from posted_at. Rolling-window sources: 45 days.
                    # Complete-snapshot sources are not expired by age here
                    # (absence handles them in sync_source).
                    if self._has_employer_posting(locked):
                        age_days = (now - locked.posted_at).total_seconds() / 86400
                        if age_days > EMPLOYER_MAX_AGE_DAYS:
                            result = expire_job(locked, reason="age", now=now)
                            if result is not None:
                                expired_age += 1
                            continue
                    elif self._is_rolling_window_job(locked):
                        age_days = (now - locked.posted_at).total_seconds() / 86400
                        if age_days > ROLLING_WINDOW_MAX_AGE_DAYS:
                            result = expire_job(locked, reason="age", now=now)
                            if result is not None:
                                expired_age += 1
                            continue
            except Exception:  # pragma: no cover - defensive boundary
                logger.exception("expire_jobs: failed to evaluate job %d", job.pk)
                errors += 1

        # Any per-job failure means the command did not complete cleanly:
        # report failure so the heartbeat/fail path fires and the run is
        # retried rather than silently marked successful.
        if errors:
            raise CommandError(f"expire_jobs: {errors} job(s) failed to evaluate")

        logger.info(
            "expire_jobs: closed=%d aged=%d errors=%d at=%s",
            expired_close_date,
            expired_age,
            errors,
            now.isoformat(),
        )
        return {
            "expired_close_date": expired_close_date,
            "expired_age": expired_age,
            "errors": errors,
        }

    # --- source-kind helpers ---------------------------------------------

    def _is_rolling_window_job(self, job: Job) -> bool:
        """Return True when every live posting of the job is from a
        rolling-window source (complete_snapshot=False). Complete-snapshot
        sources are handled by absence in sync_source, not by age here.
        Gone postings are ignored: they no longer represent live listings."""
        postings = [p for p in job.postings.all() if p.gone_at is None]
        if not postings:
            return False
        return all(p.source.complete_snapshot is False for p in postings)

    def _has_employer_posting(self, job: Job) -> bool:
        """Return True when the job has at least one live employer-source
        posting. Gone postings are ignored."""
        return any(
            p.gone_at is None and p.source.kind == Source.Kind.EMPLOYER for p in job.postings.all()
        )
