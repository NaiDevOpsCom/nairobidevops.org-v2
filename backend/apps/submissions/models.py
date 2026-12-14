from __future__ import annotations

from django.db import models
from django.utils import timezone


class Submission(models.Model):
    """An employer-submitted job. Stored BEFORE any email is attempted (no lost submissions).

    PROVISIONAL FIELDS: PRD v4.1 refers to "the 14 fields from PRD v3.1", which is not in
    the project. Reconcile this list with that document before L16.
    """

    class Status(models.TextChoices):
        UNCONFIRMED = "unconfirmed"  # waiting for the email confirmation link (48 hours)
        PENDING_REVIEW = "pending_review"
        APPROVED = "approved"
        REJECTED = "rejected"

    status = models.CharField(max_length=20, choices=Status, default=Status.UNCONFIRMED)

    company_name = models.CharField(max_length=200)
    company_website = models.URLField(max_length=500, blank=True)
    contact_name = models.CharField(max_length=200)
    contact_email = models.EmailField(blank=True)  # never public; cleared after 90 days
    title = models.CharField(max_length=300)
    description = models.TextField()  # plain text only
    apply_url = models.URLField(max_length=1000)
    location_type = models.CharField(max_length=30, blank=True)
    location_detail = models.CharField(max_length=200, blank=True)
    salary_min = models.PositiveIntegerField(null=True, blank=True)
    salary_max = models.PositiveIntegerField(null=True, blank=True)
    salary_currency = models.CharField(max_length=3, blank=True)
    salary_period = models.CharField(max_length=10, blank=True)
    tags = models.JSONField(default=list, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)

    review_flags = models.JSONField(default=list, blank=True)  # auto-flags shown to the reviewer
    job = models.OneToOneField(
        "catalog.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="submission"
    )
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.CharField(max_length=100, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"], name="submission_status_created_idx")
        ]

    def __str__(self) -> str:
        return f"{self.title} @ {self.company_name} ({self.status})"
