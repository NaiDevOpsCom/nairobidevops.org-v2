"""Data freshness and outbox backlog, for ``/job/health/freshness``.

Kept apart from ``/job/health`` on purpose: the deploy gate reads ``/job/health``, and
a source that has gone stale must never fail a deploy. An outside monitor polls this
endpoint instead and alerts on a 503.

The report is public. It holds source slugs, ages and counts only: no ids, no email
addresses, no job data, no error text.

System Design v2.1 sections 4 (Health endpoints) and 10 (SLOs and alerts).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.models import Count, Max, Min, Q

from apps.common.diskusage import disk_warnings
from apps.notify.models import EmailOutbox

from .models import Source, SyncRun

SOURCE_STALE = "source_stale"
OUTBOX_DEAD = "outbox_dead"


def _hours(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 3600


def source_freshness(now: datetime) -> list[dict[str, Any]]:
    """One entry per enabled source that is synced, ordered by slug.

    Age is measured from the end of the newest run that both succeeded and was
    complete (every sub-request succeeded and no anomaly was raised). A source that
    has never had such a run is measured from when it was created, so a new source
    gets one freshness limit of grace and then counts as stale.

    The employer source is left out: submissions arrive through the form and it is
    never synced, so it has no runs to be fresh or stale.
    """
    complete_success = Q(runs__status=SyncRun.Status.SUCCESS, runs__complete=True)
    rows = (
        Source.objects.filter(enabled=True)
        .exclude(kind=Source.Kind.EMPLOYER)
        .annotate(last_complete=Max("runs__finished_at", filter=complete_success))
        .order_by("slug")
        .values("slug", "freshness_limit_hours", "created_at", "last_complete")
    )
    report = []
    for row in rows:
        last = row["last_complete"]
        age = _hours(now, last or row["created_at"])
        report.append(
            {
                "source": row["slug"],
                "hours_since_complete_run": None if last is None else round(age, 1),
                "limit_hours": row["freshness_limit_hours"],
                # Judged on the exact age: rounding first would call a source that
                # is a few minutes past its limit fresh.
                "fresh": age <= row["freshness_limit_hours"],
            }
        )
    return report


def outbox_backlog(now: datetime) -> dict[str, Any]:
    """Counts of unsent email outbox rows by state, and the age of the oldest pending one."""
    status = EmailOutbox.Status
    totals = EmailOutbox.objects.aggregate(
        pending=Count("pk", filter=Q(status=status.PENDING)),
        failed=Count("pk", filter=Q(status=status.FAILED)),
        dead=Count("pk", filter=Q(status=status.DEAD)),
        oldest_pending=Min("created_at", filter=Q(status=status.PENDING)),
    )
    oldest = totals.pop("oldest_pending")
    oldest_hours = None if oldest is None else round(_hours(now, oldest), 1)
    return {**totals, "oldest_pending_hours": oldest_hours}


def freshness_report(now: datetime) -> tuple[dict[str, Any], bool]:
    """Return the report and whether everything is inside its limits.

    Not healthy when any source is past its ``freshness_limit_hours`` or any outbox
    row is dead. Disk and inode warnings are reported but never change the result:
    they are warnings for a person, not a reason to page.
    """
    sources = source_freshness(now)
    outbox = outbox_backlog(now)
    problems = []
    if any(not source["fresh"] for source in sources):
        problems.append(SOURCE_STALE)
    if outbox["dead"]:
        problems.append(OUTBOX_DEAD)
    report = {
        "status": "stale" if problems else "ok",
        "problems": problems,
        "sources": sources,
        "outbox": outbox,
        "warnings": disk_warnings(),
    }
    return report, not problems
