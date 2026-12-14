"""Base class for every cron-run management command (Task Plan L14).

Subclasses implement ``run(*args, **options)``. The base class pings the
command's dead-man check (start, success, fail), takes a MySQL ``GET_LOCK`` so
overlapping runs exit quietly, writes one JSON log line, and exits non-zero on
failure.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from typing import Any

from django.core.management.base import BaseCommand
from django.db import connection

from . import heartbeat

logger = logging.getLogger("commands")


class MonitoredCommand(BaseCommand):
    #: Env var holding this command's dead-man URL, e.g. "HC_URL_EXPIRE_JOBS".
    heartbeat_env: str = ""
    #: Set False for commands that must not take a database lock.
    use_lock: bool = True

    def run(self, *args: Any, **options: Any) -> dict[str, Any] | None:
        raise NotImplementedError

    def _lock_name(self) -> str:
        return f"ndc:{self.__class__.__module__.rsplit('.', 1)[-1]}"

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
        if not self._acquire_lock():
            self._log(run_id, "skipped_locked", started, {})
            return
        heartbeat.ping(self.heartbeat_env, "/start")
        try:
            details = self.run(*args, **options) or {}
        except Exception:
            outcome = "failed"
            heartbeat.ping(self.heartbeat_env, "/fail")
            logger.exception("command failed run_id=%s", run_id)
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
                    "command": self.__class__.__module__.rsplit(".", 1)[-1],
                    "outcome": outcome,
                    "duration_s": round(time.monotonic() - started, 3),
                    **details,
                }
            )
        )
