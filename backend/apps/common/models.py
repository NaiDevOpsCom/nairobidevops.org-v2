from __future__ import annotations

from django.db import models


class RateLimitHit(models.Model):
    """Rate-limit counters in the database, because Passenger workers share no memory.

    ``key_hash`` is HMAC(HMAC(master_secret, utc_date), client_ip): not reversible to an
    address and not linkable across days. Rows older than 24 hours are purged. Always
    updated through ``apps.common.upsert.increment`` (atomic), never read-modify-write.
    """

    scope = models.CharField(max_length=40)
    key_hash = models.CharField(max_length=64)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "key_hash", "window_start"], name="ratelimit_scope_key_window_uniq"
            )
        ]
        indexes = [models.Index(fields=["window_start"], name="ratelimit_window_idx")]

    def __str__(self) -> str:
        return f"{self.scope}:{self.key_hash[:8]}"


class CommandRun(models.Model):
    """One row per run of a cron command, for the dashboard's "last run, outcome, age".

    Written by ``MonitoredCommand`` through ``apps.common.runlog``, best-effort: a
    failure to write never breaks the command. A row is ``running`` from the start of
    the run until it ends; ``runlog.mark_stale`` turns one that never ended into
    ``failed``. Rows are kept 90 days. External heartbeats remain the way to detect a
    cron that never ran at all.
    """

    class Outcome(models.TextChoices):
        RUNNING = "running"
        SUCCESS = "success"
        FAILED = "failed"
        SKIPPED_LOCKED = "skipped_locked"

    command = models.CharField(max_length=60)
    run_id = models.CharField(max_length=32, unique=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome, default=Outcome.RUNNING)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    # Whatever numbers the command reports (fetched, accepted, ...): no schema change
    # when a command adds one.
    counts = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["command", "started_at"], name="commandrun_cmd_started_idx")
        ]

    def __str__(self) -> str:
        return f"{self.command} {self.run_id} ({self.outcome})"
