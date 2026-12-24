"""Fetch budget: how many HTTP requests a source may still receive today.

Some sources publish a daily limit (Remotive: 4). Using all of it on scheduled runs
leaves nothing for a retry, so one fetch is always held back:

* a **scheduled** request may use ``daily_fetch_limit - 1`` a day;
* a **retry** inside a run, or a **manual** run (``sync_source --manual``), may also
  use the last one.

The budget is not stored anywhere of its own. What has been spent is the sum of
``SyncRun.http_requests`` for the source since 00:00 UTC, so it survives a restart
or a crash and needs no cache. ``consume`` adds to that count *before* the request
is made: a request that then fails, or a process that dies mid-request, has still
used its fetch, which is how the source counts it too.

Rules for collectors:

* call ``consume(run)`` before **every** HTTP request, and make the request only if
  it returns;
* on ``BudgetExhaustedError`` stop fetching. If nothing was fetched, call
  ``record_skip(run)``: the run is stored as ``skipped_budget`` and is not complete,
  so expiry by absence never acts on it.

A request is counted on its run, and a run belongs to the UTC day it started on, so
a run may only fetch on that day. ``consume`` refuses a run that is still going at
midnight UTC (``RunOutsideBudgetDayError``): counting its later requests on the old
day would hide them from the new day's total. The collector ends such a run as
partial and the next scheduled run starts a fresh count. Runs last seconds; do not
schedule one across midnight.

``consume`` commits on its own and must be called outside any transaction. Inside
one, a later rollback would erase the count of a request that was really sent.

System Design v2.1 section 5 (Fetch budget), Task Plan v3.1 L7.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time, timedelta

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.catalog.models import Source, SyncRun

logger = logging.getLogger(__name__)

# For a source with no published limit. Also the model default.
DEFAULT_DAILY_FETCH_LIMIT = 24
RESERVED_FETCHES = 1
# Two skipped runs in a row mean the schedule and the limit disagree: warn someone.
SKIPS_BEFORE_ALERT = 2


class BudgetExhaustedError(Exception):
    """The source's allowance for this kind of request is spent for the UTC day."""

    def __init__(self, source: Source, *, used: int, allowance: int, reserved: bool) -> None:
        """Keep the source slug, the count and the allowance for the caller's log line."""
        self.source_slug = source.slug
        self.used = used
        self.allowance = allowance
        self.reserved = reserved
        kind = "retry or manual" if reserved else "scheduled"
        super().__init__(
            f"{source.slug}: {used} of {allowance} {kind} fetches already used today (UTC)"
        )


class RunOutsideBudgetDayError(Exception):
    """The run did not start on the current UTC day, so it may not fetch now."""

    def __init__(self, run: SyncRun, now: datetime) -> None:
        """Keep the run id and both days for the caller's log line."""
        self.run_id = run.run_id
        self.run_day = run.started_at.astimezone(UTC).date()
        self.today = now.astimezone(UTC).date()
        super().__init__(
            f"run {run.run_id} started on {self.run_day} (UTC) and cannot fetch on {self.today}"
        )


def start_of_utc_day(now: datetime | None = None) -> datetime:
    """Return 00:00 UTC of the day containing ``now``."""
    moment = (now or timezone.now()).astimezone(UTC)
    return datetime.combine(moment.date(), time.min, tzinfo=UTC)


def daily_limit(source: Source) -> int:
    """The source's daily limit, or the conservative default where none is set."""
    return source.daily_fetch_limit or DEFAULT_DAILY_FETCH_LIMIT


def allowance(source: Source, *, reserved: bool = False) -> int:
    """How many requests a day this kind of request may use in total."""
    limit = daily_limit(source)
    return limit if reserved else max(limit - RESERVED_FETCHES, 0)


def used_today(source: Source, now: datetime | None = None) -> int:
    """Requests already counted against ``source`` since 00:00 UTC, across all runs."""
    start = start_of_utc_day(now)
    total = SyncRun.objects.filter(
        source=source, started_at__gte=start, started_at__lt=start + timedelta(days=1)
    ).aggregate(total=Sum("http_requests"))["total"]
    return int(total or 0)


def remaining(source: Source, *, reserved: bool = False, now: datetime | None = None) -> int:
    """Requests this kind of request may still make today. Never negative."""
    return max(allowance(source, reserved=reserved) - used_today(source, now), 0)


def consume(run: SyncRun, *, reserved: bool = False, now: datetime | None = None) -> int:
    """Take one fetch from the budget of ``run.source`` and count it on ``run``.

    Call this before every HTTP request. Pass ``reserved=True`` for a retry within a
    run and for every request of a manual run; only those may use the last fetch of
    the day. Returns what is left for this kind of request afterwards.

    Raises ``BudgetExhaustedError`` and counts nothing when the allowance is spent,
    and ``RunOutsideBudgetDayError`` when the run did not start on the current UTC day.

    The check and the count happen under a lock on the source row, so a manual run
    started while a scheduled run is in flight cannot both take the last fetch. The
    count is committed before this returns; calling it inside another transaction
    raises ``RuntimeError``, because a rollback there would undo it.
    """
    moment = now or timezone.now()
    if start_of_utc_day(run.started_at) != start_of_utc_day(moment):
        raise RunOutsideBudgetDayError(run, moment)
    with transaction.atomic(durable=True):
        source = Source.objects.select_for_update().get(pk=run.source_id)
        limit = allowance(source, reserved=reserved)
        used = used_today(source, moment)
        if used >= limit:
            raise BudgetExhaustedError(source, used=used, allowance=limit, reserved=reserved)
        SyncRun.objects.filter(pk=run.pk).update(http_requests=F("http_requests") + 1)
    run.refresh_from_db(fields=["http_requests"])
    return limit - used - 1


def consecutive_skips(source: Source) -> int:
    """How many of the source's most recent runs, counting back, were budget skips."""
    runs = SyncRun.objects.filter(source=source)
    skipped = runs.filter(status=SyncRun.Status.SKIPPED_BUDGET)
    last_other = (
        runs.exclude(status=SyncRun.Status.SKIPPED_BUDGET).order_by("-started_at", "-pk").first()
    )
    if last_other is None:
        return skipped.count()
    return skipped.filter(
        Q(started_at__gt=last_other.started_at)
        | Q(started_at=last_other.started_at, pk__gt=last_other.pk)
    ).count()


def record_skip(run: SyncRun, *, now: datetime | None = None) -> bool:
    """Store ``run`` as skipped because the budget was spent before it fetched anything.

    The run is not complete and proposes no expiry, so nothing can expire because of
    it. Returns True when this is at least the second skip in a row for the source,
    in which case a warning is logged for the alerting layer to pick up.
    """
    run.status = SyncRun.Status.SKIPPED_BUDGET
    run.complete = False
    run.would_expire = 0
    run.finished_at = now or timezone.now()
    run.save(update_fields=["status", "complete", "would_expire", "finished_at"])

    skips = consecutive_skips(run.source)
    alert = skips >= SKIPS_BEFORE_ALERT
    if alert:
        logger.warning(
            "fetch budget: %s skipped %d runs in a row (limit %d a day); "
            "check the schedule against the source's limit",
            run.source.slug,
            skips,
            daily_limit(run.source),
        )
    return alert
