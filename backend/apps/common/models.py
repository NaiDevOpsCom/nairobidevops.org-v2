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
