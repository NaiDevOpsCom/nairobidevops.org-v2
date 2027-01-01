"""Core catalog schema (System Design v2.1, section 5).

Rules for every change here: Django migrations only, committed to git, and
expand-then-contract (no column drops or renames in the same release that stops
using them). ``scripts/check_migrations.py`` enforces this in the local gate.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone

from .slugs import make_slug


class Source(models.Model):
    """An external job source (Remotive, We Work Remotely, employer submissions, ...)."""

    class Kind(models.TextChoices):
        API_JSON = "api_json"
        RSS = "rss"
        GREENHOUSE = "greenhouse"
        LEVER = "lever"
        ASHBY = "ashby"
        JSONLD = "jsonld"
        HTML_SELECTORS = "html_selectors"
        PLAYWRIGHT = "playwright"
        EMPLOYER = "employer"

    class Runner(models.TextChoices):
        CPANEL = "cpanel"
        ACTIONS = "actions"

    class Health(models.TextChoices):
        OK = "ok"
        DEGRADED = "degraded"
        DOWN = "down"

    slug = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100, help_text="Display name, e.g. 'Remotive'")
    kind = models.CharField(max_length=20, choices=Kind)
    runner = models.CharField(max_length=10, choices=Runner, default=Runner.CPANEL)
    enabled = models.BooleanField(default=True)
    complete_snapshot = models.BooleanField(
        default=True,
        help_text="False for rolling-window feeds (RSS): they never expire jobs by absence",
    )
    daily_fetch_limit = models.PositiveSmallIntegerField(
        default=24, help_text="Maximum HTTP fetches per UTC day (Remotive: 4)"
    )
    freshness_limit_hours = models.PositiveSmallIntegerField(
        default=7, help_text="Newest complete run must be younger than this (Remotive: 9)"
    )
    # Explicit, operator-controlled disclosure flag. It is not inferred from
    # ``affiliate_url``: a homepage link does not prove that posting links are monetised.
    is_affiliate = models.BooleanField(
        default=False,
        help_text="Posting links from this source carry an affiliate relationship",
    )
    health = models.CharField(max_length=10, choices=Health, default=Health.OK)
    last_success_at = models.DateTimeField(null=True, blank=True)
    robots_checked_at = models.DateTimeField(null=True, blank=True)
    robots_result = models.TextField(blank=True)
    terms_url = models.URLField(max_length=500, blank=True)
    attribution = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    def __str__(self) -> str:
        return self.name


class Company(models.Model):
    name = models.CharField(max_length=200)
    normalized_name = models.CharField(max_length=200, unique=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        verbose_name_plural = "companies"

    def __str__(self) -> str:
        return self.name


class Job(models.Model):
    """The canonical record: one per real-world role, however many sources list it."""

    class Status(models.TextChoices):
        PENDING_REVIEW = "pending_review"
        ACTIVE = "active"
        EXPIRED = "expired"
        ARCHIVED = "archived"
        REJECTED = "rejected"

    class Track(models.TextChoices):
        CORE = "core"
        SECURITY = "security"
        SOFTWARE = "software"
        DATA_AI = "data_ai"
        PRODUCT = "product"
        QA = "qa"

    class Eligibility(models.TextChoices):
        AFRICA_BASED = "africa_based"
        OPEN_WORLDWIDE = "open_worldwide"
        UNCLEAR = "unclear"
        RESTRICTED = "restricted"

    class LocationType(models.TextChoices):
        AFRICA_REMOTE = "africa_remote"
        AFRICA_ONSITE = "africa_onsite"
        INTERNATIONAL_REMOTE = "international_remote"

    class SalaryPeriod(models.TextChoices):
        MONTHLY = "monthly"
        ANNUAL = "annual"

    slug = models.CharField(max_length=200, unique=True)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="jobs")
    # Denormalised copy: MySQL FULLTEXT cannot span tables, and cards need it anyway.
    company_name = models.CharField(max_length=200)
    title = models.CharField(max_length=300)
    # Plain text only (System Design section 8). Stripped 30 days after expiry.
    description = models.TextField(blank=True)

    class ExperienceLevel(models.TextChoices):
        JUNIOR = "junior"
        SENIOR = "senior"
        LEAD = "lead"
        UNSPECIFIED = "unspecified"

    # A plain string, not a DB enum: adding a role must never need a migration.
    # Values are classified by apps.ingest.classify (frontend shows a human label).
    # "Uncategorised" is never public.
    role_type = models.CharField(max_length=60, default="Uncategorised")
    track = models.CharField(max_length=20, choices=Track, default=Track.CORE)
    experience_level = models.CharField(
        max_length=20,
        choices=ExperienceLevel,
        default=ExperienceLevel.UNSPECIFIED,
    )
    location_type = models.CharField(max_length=30, choices=LocationType, blank=True)
    location_detail = models.CharField(max_length=200, blank=True)

    eligibility = models.CharField(max_length=20, choices=Eligibility, default=Eligibility.UNCLEAR)
    eligibility_evidence = models.CharField(
        max_length=300, blank=True, help_text="Matched phrase and the field it came from"
    )
    verified = models.BooleanField(default=False, help_text="Human badge, set by admin only")

    salary_min = models.PositiveIntegerField(null=True, blank=True)
    salary_max = models.PositiveIntegerField(null=True, blank=True)
    salary_currency = models.CharField(max_length=3, blank=True)
    salary_period = models.CharField(max_length=10, choices=SalaryPeriod, blank=True)
    tags = models.JSONField(default=list, blank=True)

    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING_REVIEW)
    dedup_key = models.CharField(max_length=64, help_text="sha256(title|company|country-or-remote)")
    is_featured = models.BooleanField(default=False)
    featured_until = models.DateTimeField(null=True, blank=True)

    posted_at = models.DateTimeField()
    closes_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    stripped_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "posted_at"], name="job_status_posted_idx"),
            models.Index(fields=["status", "track", "posted_at"], name="job_status_track_idx"),
            models.Index(fields=["status", "role_type", "posted_at"], name="job_status_role_idx"),
            models.Index(
                fields=["status", "experience_level", "posted_at"],
                name="job_status_exp_posted_idx",
            ),
            models.Index(fields=["dedup_key"], name="job_dedup_key_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.title} @ {self.company_name}"

    def save(self, *args: object, **kwargs: object) -> None:
        if not self.slug:  # generated once; stays stable if the title is edited later
            self.slug = make_slug(self.title)
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class PendingJob(Job):
    """Admin queue: jobs waiting for a decision. Same table as ``Job``."""

    class Meta:
        proxy = True
        verbose_name = "pending job"
        verbose_name_plural = "pending review"


class UncategorisedJob(Job):
    """Admin list: open jobs whose title no classifier rule recognised. Same table."""

    class Meta:
        proxy = True
        verbose_name = "uncategorised title"
        verbose_name_plural = "uncategorised titles"


class Posting(models.Model):
    """One listing of a job on one source. Several postings can attach to one job."""

    class ApplyUrlStatus(models.TextChoices):
        UNCHECKED = "unchecked"
        OK = "ok"
        BROKEN = "broken"
        BLOCKED = "blocked"  # failed validation (private host, bad scheme); never redirected

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="postings")
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="postings")
    external_id = models.CharField(max_length=200)
    source_url = models.URLField(max_length=1000, blank=True)
    apply_url = models.URLField(max_length=1000)
    apply_url_status = models.CharField(
        max_length=10, choices=ApplyUrlStatus, default=ApplyUrlStatus.UNCHECKED
    )
    payload_hash = models.CharField(max_length=64, blank=True)
    raw_payload = models.JSONField(null=True, blank=True)  # stripped 30 days after expiry
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    missing_runs = models.PositiveSmallIntegerField(default=0)
    gone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "external_id"], name="posting_source_external_uniq"
            )
        ]
        indexes = [models.Index(fields=["source", "last_seen_at"], name="posting_source_seen_idx")]

    def __str__(self) -> str:
        return f"{self.source_id}:{self.external_id}"


def new_run_id() -> str:
    return uuid.uuid4().hex


class SyncRun(models.Model):
    """One execution of ``sync_source``. Drives freshness, the fetch budget and the breaker."""

    class Status(models.TextChoices):
        SUCCESS = "success"
        PARTIAL = "partial"
        FAILED = "failed"
        SKIPPED_BUDGET = "skipped_budget"

    class Anomaly(models.TextChoices):
        COUNT_DROP = "count_drop"
        REJECT_RATIO = "reject_ratio"
        MASS_EXPIRY = "mass_expiry"

    run_id = models.CharField(max_length=32, unique=True, default=new_run_id)
    source = models.ForeignKey(Source, on_delete=models.CASCADE, related_name="runs")
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    # Defaults to failed so a run that dies midway is never mistaken for a success.
    status = models.CharField(max_length=20, choices=Status, default=Status.FAILED)
    # True only if every sub-request succeeded AND no anomaly was raised.
    complete = models.BooleanField(default=False)
    http_requests = models.PositiveSmallIntegerField(default=0)  # the fetch budget counts these
    fetched = models.PositiveIntegerField(default=0)
    accepted = models.PositiveIntegerField(default=0)
    rejected = models.PositiveIntegerField(default=0)
    would_expire = models.PositiveIntegerField(default=0)
    anomaly = models.CharField(max_length=20, choices=Anomaly, blank=True)
    accepted_by = models.CharField(max_length=100, blank=True, help_text="Admin who accepted")
    error = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["source", "started_at"], name="syncrun_source_started_idx")]

    def __str__(self) -> str:
        return f"{self.source_id} {self.status} {self.started_at:%Y-%m-%d %H:%M}"
