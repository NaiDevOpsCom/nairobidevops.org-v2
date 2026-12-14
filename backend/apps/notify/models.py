from __future__ import annotations

from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """One outbound channel post. The unique key makes a double run harmless."""

    class Status(models.TextChoices):
        PENDING = "pending"
        SENT = "sent"
        FAILED = "failed"

    channel = models.CharField(max_length=20, default="telegram")
    kind = models.CharField(max_length=20)  # digest, weekly
    period_key = models.CharField(max_length=20)  # e.g. 2026-11-22 or 2026-W47
    topic_id = models.IntegerField(default=0)  # 0 = no topic (a NULL would defeat the unique key)
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    body = models.TextField(blank=True)
    external_message_id = models.CharField(max_length=50, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "kind", "period_key", "topic_id"], name="notification_key_uniq"
            )
        ]

    def __str__(self) -> str:
        return f"{self.channel}/{self.kind}/{self.period_key}"


class EmailOutbox(models.Model):
    """Every application email goes through here; Django never sends mail inline.

    ``send_outbox`` retries with backoff (10 min, 30 min, 2 h, 6 h, 24 h); a row is dead
    after 6 attempts. ``to_email`` is cleared at the 90-day employer-email deadline.
    """

    class Kind(models.TextChoices):
        SUBMISSION_CONFIRM = "submission_confirm"
        SUBMISSION_DECISION = "submission_decision"

    class Status(models.TextChoices):
        PENDING = "pending"
        SENT = "sent"
        FAILED = "failed"
        DEAD = "dead"

    idempotency_key = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=30, choices=Kind)
    to_email = models.EmailField(blank=True)
    subject = models.CharField(max_length=200)
    body_text = models.TextField()
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="outbox_status_next_idx")
        ]

    def __str__(self) -> str:
        return f"{self.kind} ({self.status})"
