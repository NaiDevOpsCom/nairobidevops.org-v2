"""Run history for cron commands (Task Plan DASH04).

``MonitoredCommand`` calls ``start`` and ``finish`` (or ``skipped``) around every
run. Each write is best-effort: it catches every error, logs a warning and returns,
so a missing table, a lost connection or a full disk can never fail the command or
change its exit code. The JSON log line stays the record of last resort.

Reading: ``last_run(command)`` is one query on the ``(command, started_at)`` index.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from .models import CommandRun

logger = logging.getLogger("commands")

RETENTION_DAYS = 90
#: A run still ``running`` after this long is taken to have died.
STALE_AFTER = timedelta(hours=2)
#: The purge does not know each command's own limit, so it uses one no command exceeds.
PURGE_STALE_AFTER = timedelta(hours=24)
PURGE_BATCH = 500
MAX_ERROR_LENGTH = 1000
MAX_COUNTS_LENGTH = 4000
STALE_ERROR = "did not finish: the process died or was killed"


def _json_safe(details: dict[str, Any]) -> dict[str, Any]:
    """``details`` as something a JSON column accepts, bounded in size."""
    text = json.dumps(details, default=str)
    if len(text) > MAX_COUNTS_LENGTH:
        return {"truncated": True}
    safe: dict[str, Any] = json.loads(text)
    return safe


def start(command: str, run_id: str) -> int | None:
    """Record that a run began. Returns the row id, or None if it could not be written."""
    try:
        with transaction.atomic():
            row = CommandRun.objects.create(
                command=command, run_id=run_id, started_at=timezone.now()
            )
        return int(row.pk)
    except Exception:
        logger.warning("run history: could not record the start of %s %s", command, run_id)
        return None


def finish(
    row_id: int | None,
    *,
    outcome: str,
    duration_s: float,
    details: dict[str, Any] | None = None,
    error: str = "",
) -> bool:
    """Record how a run ended. Returns False if nothing was written.

    A row already marked stale is overwritten: the stale mark is a guess that the
    process died, and a run that reports its own end has proved the guess wrong.
    """
    if row_id is None:
        return False
    try:
        with transaction.atomic():
            updated = CommandRun.objects.filter(pk=row_id).update(
                outcome=outcome,
                finished_at=timezone.now(),
                duration_ms=max(round(duration_s * 1000), 0),
                counts=_json_safe(details or {}),
                error=error[:MAX_ERROR_LENGTH],
            )
        return updated == 1
    except Exception:
        logger.warning("run history: could not record the end of run row %s", row_id)
        return False


def skipped(command: str, run_id: str) -> bool:
    """Record a run that exited at once because another one holds the lock."""
    try:
        now = timezone.now()
        with transaction.atomic():
            CommandRun.objects.create(
                command=command,
                run_id=run_id,
                started_at=now,
                finished_at=now,
                outcome=CommandRun.Outcome.SKIPPED_LOCKED,
                duration_ms=0,
            )
        return True
    except Exception:
        logger.warning("run history: could not record the skipped run %s %s", command, run_id)
        return False


def mark_stale(
    command: str | None = None,
    *,
    older_than: timedelta = STALE_AFTER,
    now: datetime | None = None,
) -> int:
    """Turn runs that started long ago and never finished into ``failed``.

    Without this a process that was killed would show as ``running`` for ever and
    hide the failure. Returns the number of rows changed. Raises on a database error:
    call it through ``mark_stale_quietly`` from code that must not fail.
    """
    cutoff = (now or timezone.now()) - older_than
    stale = CommandRun.objects.filter(outcome=CommandRun.Outcome.RUNNING, started_at__lt=cutoff)
    if command is not None:
        stale = stale.filter(command=command)
    return stale.update(outcome=CommandRun.Outcome.FAILED, error=STALE_ERROR)


def mark_stale_quietly(command: str, older_than: timedelta = STALE_AFTER) -> None:
    """``mark_stale`` for ``MonitoredCommand``: never raises."""
    try:
        with transaction.atomic():
            mark_stale(command, older_than=older_than)
    except Exception:
        logger.warning("run history: could not mark stale runs of %s", command)


def purge_old(
    *, days: int = RETENTION_DAYS, now: datetime | None = None, batch: int = PURGE_BATCH
) -> int:
    """Delete rows that started more than ``days`` ago, in short batches.

    Also marks runs stale first, so a command whose cron has stopped altogether does
    not keep a ``running`` row. It uses ``PURGE_STALE_AFTER`` (24 hours), not each
    command's own limit, which only the command knows.
    """
    if days < 1 or batch < 1:
        raise ValueError("days and batch must be at least 1")
    moment = now or timezone.now()
    mark_stale(older_than=PURGE_STALE_AFTER, now=moment)
    cutoff = moment - timedelta(days=days)
    deleted = 0
    while True:
        ids = list(
            CommandRun.objects.filter(started_at__lt=cutoff)
            .order_by("pk")
            .values_list("pk", flat=True)[:batch]
        )
        if not ids:
            return deleted
        with transaction.atomic():
            deleted += CommandRun.objects.filter(pk__in=ids).delete()[0]


def last_run(command: str) -> CommandRun | None:
    """The most recent run of ``command``: one query on the (command, started_at) index."""
    return CommandRun.objects.filter(command=command).order_by("-started_at", "-pk").first()
