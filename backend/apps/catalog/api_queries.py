"""Database-backed job listing, statistics, facets and source health (issue #542).

The public queryset is the single visibility boundary. HTTP validation lives in
``api_params`` and HTTP/caching concerns live in ``api_views``.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    FloatField,
    Func,
    IntegerField,
    Max,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from .api_params import (
    DEFAULT_VISIBLE,
    ELIGIBILITIES,
    UNCATEGORISED,
    ListingQuery,
)
from .models import Job, Posting, Source, SyncRun

CLOSING_WINDOW = timedelta(days=7)
POSTED_WINDOWS = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
FULLTEXT_MIN_TOKEN = 3
_USABLE_APPLY_STATUSES = (
    Posting.ApplyUrlStatus.UNCHECKED,
    Posting.ApplyUrlStatus.OK,
)
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")


def _fulltext_score(query: str) -> Func:
    """MySQL FULLTEXT relevance score with the query passed as a bound parameter."""
    return Func(
        Value(query),
        template=(
            "MATCH(title, company_name, description) "
            "AGAINST (%(expressions)s IN NATURAL LANGUAGE MODE)"
        ),
        output_field=FloatField(),
    )


def usable_postings() -> QuerySet[Posting]:
    """Postings that can still send a visitor to a valid apply target."""
    return Posting.objects.filter(
        gone_at__isnull=True,
        apply_url_status__in=_USABLE_APPLY_STATUSES,
    )


def public_jobs(eligibilities: Iterable[str] | None = None) -> QuerySet[Job]:
    """Canonical public universe: active, categorised, with a usable live posting.

    Default visibility excludes restricted jobs. A caller asking explicitly for
    eligibility values gets exactly those values.
    """
    allowed = tuple(eligibilities) if eligibilities else tuple(DEFAULT_VISIBLE)
    has_usable_posting = usable_postings().filter(job_id=OuterRef("pk"))
    return (
        Job.objects.filter(status=Job.Status.ACTIVE, eligibility__in=allowed)
        .exclude(role_type=UNCATEGORISED)
        .filter(Exists(has_usable_posting))
    )


def _search_terms(q: str) -> list[str]:
    return [term for term in q.split() if term]


def _uses_fulltext(q: str) -> bool:
    """Whether every MySQL FULLTEXT word token can be indexed (length >= 3)."""
    tokens = _WORD_RE.findall(q)
    return bool(tokens) and all(len(token) >= FULLTEXT_MIN_TOKEN for token in tokens)


def _with_search(queryset: QuerySet[Job], q: str) -> tuple[QuerySet[Job], bool]:
    """Apply FULLTEXT or the short-term title/company fallback.

    Returns the queryset and whether FULLTEXT scoring is available for sorting.
    Every user value is a bound SQL parameter.
    """
    if not q:
        return queryset, False
    if _uses_fulltext(q):
        queryset = queryset.annotate(search_score=_fulltext_score(q)).filter(search_score__gt=0)
        return queryset, True
    for term in _search_terms(q):
        queryset = queryset.filter(Q(title__icontains=term) | Q(company_name__icontains=term))
    return queryset, False


def _apply_filters(queryset: QuerySet[Job], query: ListingQuery, now: datetime) -> QuerySet[Job]:
    if query.tracks:
        queryset = queryset.filter(track__in=query.tracks)
    if query.roles:
        queryset = queryset.filter(role_type__in=query.roles)
    if query.locations:
        queryset = queryset.filter(location_type__in=query.locations)
    if query.experience is not None:
        queryset = queryset.filter(experience_level=query.experience)
    if query.posted_within is not None:
        cutoff = now - POSTED_WINDOWS[query.posted_within]
        queryset = queryset.filter(posted_at__gte=cutoff)
    return queryset


def _order_jobs(
    queryset: QuerySet[Job],
    query: ListingQuery,
    fulltext: bool,
    now: datetime,
) -> QuerySet[Job]:
    if query.sort == "relevance" and query.q and fulltext:
        return queryset.order_by(F("search_score").desc(), "-posted_at", "-id")
    if query.sort == "closing_soon":
        # Upcoming deadlines first; active jobs past their close date await the
        # daily expiry sweep and must not outrank upcoming or open-ended roles.
        closing_group = Case(
            When(closes_at__gte=now, then=Value(0)),
            When(closes_at__isnull=True, then=Value(1)),
            default=Value(2),
            output_field=IntegerField(),
        )
        return queryset.order_by(
            closing_group,
            F("closes_at").asc(nulls_last=True),
            "-posted_at",
            "-id",
        )
    if query.sort == "salary_desc":
        return queryset.annotate(
            salary_key=Coalesce("salary_max", "salary_min", Value(-1))
        ).order_by("-salary_key", "-posted_at", "-id")
    return queryset.order_by("-posted_at", "-id")


def filtered_jobs(query: ListingQuery, now: datetime) -> tuple[QuerySet[Job], bool]:
    queryset = public_jobs(query.eligibilities or None)
    queryset = _apply_filters(queryset, query, now)
    queryset, fulltext = _with_search(queryset, query.q)
    return _order_jobs(queryset, query, fulltext, now), fulltext


def primary_posting(postings: Iterable[Posting]) -> Posting | None:
    """Deterministic source/apply posting for a canonical job.

    Active sightings win over gone ones, then earliest sighting and primary key.
    The HTTP redirect uses the same ordering.
    """
    items = list(postings)
    if not items:
        return None
    return min(items, key=lambda p: (p.gone_at is not None, p.first_seen_at, p.pk))


def public_posting(job_id: int) -> Posting | None:
    """Primary posting for a publicly visible job, or ``None`` if it is not public."""
    posting_order = (
        Case(When(gone_at__isnull=True, then=Value(0)), default=Value(1)),
        "first_seen_at",
        "pk",
    )
    return (
        Posting.objects.filter(job_id=job_id, job__in=public_jobs(ELIGIBILITIES))
        .order_by(*posting_order)
        .only("apply_url", "apply_url_status")
        .first()
    )


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _text_or_none(value: str) -> str | None:
    return value or None


def _days_remaining(job: Job, now: datetime) -> int | None:
    if job.closes_at is None:
        return None
    return max(0, math.ceil((job.closes_at - now).total_seconds() / 86400))


def serialize_job(job: Job, posting: Posting | None, now: datetime) -> dict[str, Any]:
    source = posting.source if posting is not None else None
    return {
        "id": job.pk,
        "slug": job.slug,
        "page_path": f"/job/{job.slug}",
        "apply_path": f"/job/out/{job.pk}",
        "is_affiliate": bool(source and source.is_affiliate),
        "title": job.title,
        "company": job.company_name,
        "role_type": job.role_type,
        "track": job.track,
        "experience_level": job.experience_level,
        "location_type": _text_or_none(job.location_type),
        "location_detail": _text_or_none(job.location_detail),
        "eligibility": job.eligibility,
        "eligibility_evidence": _text_or_none(job.eligibility_evidence),
        "verified": job.verified,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": _text_or_none(job.salary_currency),
        "salary_period": _text_or_none(job.salary_period),
        "tags": job.tags if isinstance(job.tags, list) else [],
        "source": source.name if source is not None else "",
        "posted_at": _iso(job.posted_at),
        "closes_at": _iso(job.closes_at),
        "days_remaining": _days_remaining(job, now),
        "is_featured": bool(
            job.is_featured and (job.featured_until is None or job.featured_until > now)
        ),
    }


def _last_synced_at() -> datetime | None:
    result = (
        SyncRun.objects.filter(
            status=SyncRun.Status.SUCCESS,
            complete=True,
            finished_at__isnull=False,
            source__enabled=True,
        )
        .exclude(source__kind=Source.Kind.EMPLOYER)
        .aggregate(latest=Max("finished_at"))
    )
    latest = result["latest"]
    return latest if isinstance(latest, datetime) else None


def build_stats(now: datetime) -> dict[str, Any]:
    current = public_jobs()
    counts = current.aggregate(
        open_count=Count("pk"),
        closing_this_week=Count(
            "pk",
            filter=Q(
                closes_at__gt=now,
                closes_at__lte=now + CLOSING_WINDOW,
            ),
        ),
    )
    return {
        "open_count": counts["open_count"],
        "closing_this_week": counts["closing_this_week"],
        "last_synced_at": _iso(_last_synced_at()),
    }


def build_facets() -> dict[str, dict[str, int]]:
    totals: dict[str, dict[str, int]] = {
        "track": defaultdict(int),
        "eligibility": defaultdict(int),
        "location_type": defaultdict(int),
        "role_type": defaultdict(int),
    }
    rows = (
        public_jobs()
        .values("track", "eligibility", "location_type", "role_type")
        .annotate(count=Count("pk"))
    )
    for row in rows:
        for field in ("track", "eligibility", "location_type", "role_type"):
            value = row[field]
            if value:
                totals[field][value] += row["count"]
    return {field: {key: values[key] for key in sorted(values)} for field, values in totals.items()}


def build_stats_and_facets(now: datetime) -> dict[str, Any]:
    return {"stats": build_stats(now), "facets": build_facets()}


def build_source_status(now: datetime) -> list[dict[str, Any]]:
    """Derive collection health from persisted runs, never from a synthetic status.

    This describes this application's collection/freshness pipeline. A successful
    fetch is not proof that the upstream website is healthy.
    """
    latest = SyncRun.objects.filter(source_id=OuterRef("pk")).order_by("-started_at", "-id")
    complete_success = Q(runs__status=SyncRun.Status.SUCCESS, runs__complete=True)
    sources = (
        Source.objects.filter(enabled=True)
        .exclude(kind=Source.Kind.EMPLOYER)
        .annotate(
            last_complete=Max("runs__finished_at", filter=complete_success),
            latest_status=Subquery(latest.values("status")[:1]),
            latest_complete=Subquery(latest.values("complete")[:1]),
        )
        .order_by("slug")
    )
    rows: list[dict[str, Any]] = []
    for source in sources:
        last_complete = source.last_complete
        reference = last_complete or source.created_at
        fresh = (now - reference).total_seconds() <= source.freshness_limit_hours * 3600
        if source.latest_status == SyncRun.Status.FAILED:
            status = Source.Health.DOWN
        elif source.latest_status == SyncRun.Status.SUCCESS and source.latest_complete and fresh:
            status = Source.Health.OK
        else:
            status = Source.Health.DEGRADED
        rows.append(
            {
                "slug": source.slug,
                "name": source.name,
                "status": status,
                "last_success_at": _iso(last_complete),
            }
        )
    return rows


def build_listing(query: ListingQuery, now: datetime | None = None) -> dict[str, Any]:
    moment = now or timezone.now()
    queryset, _ = filtered_jobs(query, moment)
    total = queryset.count()
    start = (query.page - 1) * query.per_page
    jobs = list(queryset.defer("description")[start : start + query.per_page])

    postings_by_job: dict[int, list[Posting]] = defaultdict(list)
    if jobs:
        postings = (
            Posting.objects.filter(job_id__in=[job.pk for job in jobs])
            .select_related("source")
            .order_by("first_seen_at", "pk")
        )
        for posting in postings:
            postings_by_job[posting.job_id].append(posting)

    payload = build_stats_and_facets(moment)
    return {
        "jobs": [
            serialize_job(job, primary_posting(postings_by_job[job.pk]), moment) for job in jobs
        ],
        "page": query.page,
        "per_page": query.per_page,
        "total": total,
        "total_pages": (total + query.per_page - 1) // query.per_page if total else 0,
        "stats": payload["stats"],
        "facets": payload["facets"],
        "source_status": build_source_status(moment),
    }
