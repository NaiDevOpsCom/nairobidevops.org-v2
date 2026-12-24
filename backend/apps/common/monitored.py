"""Base class for every cron-run management command (Task Plan L14).

Subclasses implement ``run(*args, **options)``. The base class pings the
command's dead-man check (start, success, fail), takes a MySQL ``GET_LOCK`` so
overlapping runs exit quietly, writes one JSON log line, records the run in
``CommandRun`` (best-effort, see ``runlog``), and exits non-zero on failure.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand
from django.db import connection

from . import heartbeat, runlog

logger = logging.getLogger("commands")


class MonitoredCommand(BaseCommand):
    #: Env var holding this command's dead-man URL, e.g. "HC_URL_EXPIRE_JOBS".
    heartbeat_env: str = ""
    #: Set False for commands that must not take a database lock.
    use_lock: bool = True
    #: A run of this command still unfinished after this long is recorded as failed.
    stale_after: timedelta = runlog.STALE_AFTER

    def _command_name(self) -> str:
        return self.__class__.__module__.rsplit(".", 1)[-1]

    def run(self, *args: Any, **options: Any) -> dict[str, Any] | None:
        raise NotImplementedError

    def _lock_name(self) -> str:
        return f"ndc:{self._command_name()}"

    def _acquire_lock(self) -> bool:
        if not self.use_lock or connection.vendor != "mysql":
            return True
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, 0)", [self._lock_name()])
            row = cursor.fetchone()
        return bool(row and row[0] == 1)

    def _release_lock(self) -> None:
        if not self.use_lock or connection.vendor != "mysql":
            return
        with connection.cursor() as cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s)", [self._lock_name()])

    def handle(self, *args: Any, **options: Any) -> None:
        run_id = uuid.uuid4().hex[:12]
        started = time.monotonic()
        outcome = "success"
        details: dict[str, Any] = {}
        name = self._command_name()
        if not self._acquire_lock():
            runlog.skipped(name, run_id)
            self._log(run_id, "skipped_locked", started, {})
            return
        # Run history is best-effort: none of these calls can raise or change the exit code.
        runlog.mark_stale_quietly(name, self.stale_after)
        row_id = runlog.start(name, run_id)
        heartbeat.ping(self.heartbeat_env, "/start")
        try:
            details = self.run(*args, **options) or {}
            # Recorded here, before the lock is released: if the release fails the run
            # itself still succeeded and must not be left showing as running.
            runlog.finish(
                row_id, outcome=outcome, duration_s=time.monotonic() - started, details=details
            )
        except Exception as exc:
            outcome = "failed"
            heartbeat.ping(self.heartbeat_env, "/fail")
            logger.exception("command failed run_id=%s", run_id)
            runlog.finish(
                row_id,
                outcome=outcome,
                duration_s=time.monotonic() - started,
                details=details,
                error=f"{type(exc).__name__}: {exc}",
            )
            self._log(run_id, outcome, started, details)
            sys.exit(1)
        finally:
            self._release_lock()
        heartbeat.ping(self.heartbeat_env)
        self._log(run_id, outcome, started, details)

    def _log(self, run_id: str, outcome: str, started: float, details: dict[str, Any]) -> None:
        logger.info(
            json.dumps(
                {
                    "run_id": run_id,
                    "command": self._command_name(),
                    "outcome": outcome,
                    "duration_s": round(time.monotonic() - started, 3),
                    **details,
                },
                default=str,  # a date or Decimal in the details must not crash the run
            )
        )
