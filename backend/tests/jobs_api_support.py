"""Deterministic database fixtures for the jobs API tests."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.utils import timezone

from apps.catalog.models import Company, Job, Posting, Source, SyncRun


def make_source(
    slug: str,
    *,
    name: str | None = None,
    kind: str = Source.Kind.API_JSON,
    enabled: bool = True,
    is_affiliate: bool = False,
    freshness_limit_hours: int = 24,
) -> Source:
    source, _ = Source.objects.get_or_create(
        slug=slug,
        defaults={
            "name": name or slug.title(),
            "kind": kind,
            "enabled": enabled,
            "is_affiliate": is_affiliate,
            "freshness_limit_hours": freshness_limit_hours,
        },
    )
    return source


def make_job(
    source: Source,
    *,
    title: str = "Senior SRE",
    company: str = "Acme",
    track: str = Job.Track.CORE,
    role_type: str = "SRE",
    experience_level: str = Job.ExperienceLevel.SENIOR,
    location_type: str = Job.LocationType.AFRICA_REMOTE,
    location_detail: str = "Nairobi, Kenya",
    eligibility: str = Job.Eligibility.AFRICA_BASED,
    status: str = Job.Status.ACTIVE,
    posted_at: Any = None,
    closes_at: Any = None,
    salary_min: int | None = 4000,
    salary_max: int | None = 6000,
    salary_currency: str = "USD",
    salary_period: str = Job.SalaryPeriod.MONTHLY,
    description: str = "Build reliable systems.",
    tags: list[str] | None = None,
    verified: bool = False,
    is_featured: bool = False,
    apply_url: str = "https://example.com/apply",
    apply_url_status: str = Posting.ApplyUrlStatus.OK,
    external_id: str | None = None,
    with_posting: bool = True,
    first_seen_at: Any = None,
    gone_at: Any = None,
) -> Job:
    normalized = company.strip().lower()
    company_row, _ = Company.objects.get_or_create(
        normalized_name=normalized,
        defaults={"name": company},
    )
    moment = posted_at or timezone.now() - timedelta(hours=1)
    job = Job.objects.create(
        company=company_row,
        company_name=company,
        title=title,
        description=description,
        track=track,
        role_type=role_type,
        experience_level=experience_level,
        location_type=location_type,
        location_detail=location_detail,
        eligibility=eligibility,
        eligibility_evidence="Matches location" if eligibility != Job.Eligibility.UNCLEAR else "",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        salary_period=salary_period,
        tags=tags or [],
        status=status,
        dedup_key="x" * 64,
        posted_at=moment,
        closes_at=closes_at,
        verified=verified,
        is_featured=is_featured,
    )
    if with_posting:
        Posting.objects.create(
            job=job,
            source=source,
            external_id=external_id or f"ext-{job.pk}",
            apply_url=apply_url,
            apply_url_status=apply_url_status,
            first_seen_at=first_seen_at or moment,
            last_seen_at=moment,
            gone_at=gone_at,
        )
    return job


def make_run(
    source: Source,
    *,
    status: str = SyncRun.Status.SUCCESS,
    complete: bool = True,
    finished_at: Any = None,
    started_at: Any = None,
) -> SyncRun:
    moment = timezone.now()
    return SyncRun.objects.create(
        source=source,
        status=status,
        complete=complete,
        started_at=started_at or moment - timedelta(minutes=5),
        finished_at=finished_at or moment,
    )
