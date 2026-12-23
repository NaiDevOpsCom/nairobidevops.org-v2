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

A request is counted on the UTC day its run started. Runs last seconds, so this only
matters for a run that is in flight at midnight UTC; do not schedule one then.

System Design v2.1 section 5 (Fetch budget), Task Plan v3.1 L7.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time

from django.db import transaction
from django.db.models import F, Sum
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
        self.source_slug = source.slug
        self.used = used
        self.allowance = allowance
        self.reserved = reserved
        kind = "retry or manual" if reserved else "scheduled"
        super().__init__(
            f"{source.slug}: {used} of {allowance} {kind} fetches already used today (UTC)"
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
    total = SyncRun.objects.filter(source=source, started_at__gte=start_of_utc_day(now)).aggregate(
        total=Sum("http_requests")
    )["total"]
    return int(total or 0)


def remaining(source: Source, *, reserved: bool = False, now: datetime | None = None) -> int:
    """Requests this kind of request may still make today. Never negative."""
    return max(allowance(source, reserved=reserved) - used_today(source, now), 0)


def consume(run: SyncRun, *, reserved: bool = False, now: datetime | None = None) -> int:
    """Take one fetch from the budget of ``run.source`` and count it on ``run``.

    Call this before every HTTP request. Pass ``reserved=True`` for a retry within a
    run and for every request of a manual run; only those may use the last fetch of
    the day. Returns what is left for this kind of request afterwards.

    Raises ``BudgetExhaustedError`` and counts nothing when the allowance is spent.

    The check and the count happen under a lock on the source row, so a manual run
    started while a scheduled run is in flight cannot both take the last fetch.
    """
    with transaction.atomic():
        source = Source.objects.select_for_update().get(pk=run.source_id)
        limit = allowance(source, reserved=reserved)
        used = used_today(source, now)
        if used >= limit:
            raise BudgetExhaustedError(source, used=used, allowance=limit, reserved=reserved)
        SyncRun.objects.filter(pk=run.pk).update(http_requests=F("http_requests") + 1)
    run.refresh_from_db(fields=["http_requests"])
    return limit - used - 1


def consecutive_skips(source: Source) -> int:
    """How many of the source's most recent runs, counting back, were budget skips."""
    recent = SyncRun.objects.filter(source=source).order_by("-started_at", "-pk")
    count = 0
    for status in recent.values_list("status", flat=True)[: SKIPS_BEFORE_ALERT + 8]:
        if status != SyncRun.Status.SKIPPED_BUDGET:
            break
        count += 1
    return count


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
