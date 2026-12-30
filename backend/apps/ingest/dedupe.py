"""Deduplication stage (L08B): same-source, cross-source and ambiguous matches.

Rules (Project Brief v2.1, PRD v4.1 section 7, System Design v2.1 section 5):

1. Same source: ``(source, external_id)`` is unique. A repeat sighting updates
   ``last_seen_at``, resets ``missing_runs`` and clears ``gone_at``; it never
   creates another job or posting.
2. Cross-source: a matching ``dedup_key`` within 14 days attaches the new
   posting to the existing job. The first-inserted job keeps its page and
   fields.
3. Ambiguous: the same normalized title and company with a different
   ``country-or-remote`` component creates a separate job in
   ``pending_review``. It is never auto-merged into the existing job.

The stage is database-aware (unlike the pure L08A pipeline), uses ORM only and
runs one short transaction per record. It does not write ``SyncRun`` or manage
the fetch budget; that is the L08C ``sync_source`` layer.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalog.models import Company, Job, Posting, Source
from apps.ingest.pipeline import ProcessedJob, normalize_dedup_component

logger = logging.getLogger(__name__)

#: Existing jobs newer than this (by first-inserted ``created_at``) are
#: candidates for cross-source deduplication.
MATCH_WINDOW = timedelta(days=14)

#: Only open canonical jobs can receive a new source posting. Rejected,
#: expired and archived jobs must not absorb a fresh listing.
MATCHABLE_STATUSES = (Job.Status.PENDING_REVIEW, Job.Status.ACTIVE)


class DedupeAction(StrEnum):
    """Outcome of :func:`record_job` for one processed record."""

    SAME_SOURCE = "same_source"
    EXACT_MATCH = "exact_match"
    AMBIGUOUS = "ambiguous"
    NEW = "new"


@dataclass(frozen=True)
class DedupeResult:
    """What :func:`record_job` did with one processed record.

    ``created_job`` / ``created_posting`` let the L08C store layer update
    ``SyncRun`` counters and decide whether the cache version must be bumped.
    """

    action: DedupeAction
    job: Job
    posting: Posting
    created_job: bool
    created_posting: bool
    ambiguous_with: tuple[int, ...] = ()


def record_job(
    processed: ProcessedJob,
    source: Source,
    *,
    now: datetime | None = None,
    raw_payload: dict[str, object] | None = None,
) -> DedupeResult:
    """Deduplicate and store one processed record.

    Runs in one transaction. A concurrent worker that inserts the same
    ``(source, external_id)`` posting first causes an ``IntegrityError``; the
    whole transaction rolls back and the call is retried once, which then
    takes the same-source path. Other unexpected errors propagate so the
    caller (L08C) can isolate the record without failing the batch.
    """
    moment = now or timezone.now()
    try:
        return _record_job_once(processed, source, moment, raw_payload)
    except IntegrityError:
        # Most likely a concurrent insert of the same (source, external_id)
        # posting, or a company row created between lookup and insert.
        return _record_job_once(processed, source, moment, raw_payload)


def _record_job_once(
    processed: ProcessedJob,
    source: Source,
    now: datetime,
    raw_payload: dict[str, object] | None,
) -> DedupeResult:
    with transaction.atomic():
        existing = (
            Posting.objects.select_for_update()
            .select_related("job")
            .filter(source=source, external_id=processed.external_id)
            .first()
        )
        if existing is not None:
            existing.last_seen_at = now
            existing.missing_runs = 0
            existing.gone_at = None
            existing.save(update_fields=["last_seen_at", "missing_runs", "gone_at"])
            return DedupeResult(
                action=DedupeAction.SAME_SOURCE,
                job=existing.job,
                posting=existing,
                created_job=False,
                created_posting=False,
            )

        company = _get_or_create_company(processed.company_name)
        cutoff = now - MATCH_WINDOW

        exact = (
            Job.objects.filter(
                dedup_key=processed.dedup_key,
                created_at__gte=cutoff,
                status__in=MATCHABLE_STATUSES,
            )
            .order_by("created_at", "pk")
            .first()
        )
        if exact is not None:
            posting = _create_posting(exact, source, processed, now, raw_payload)
            return DedupeResult(
                action=DedupeAction.EXACT_MATCH,
                job=exact,
                posting=posting,
                created_job=False,
                created_posting=True,
            )

        ambiguous_with = _ambiguous_candidate_ids(company, processed, cutoff)
        if ambiguous_with:
            job = _create_job(company, processed, Job.Status.PENDING_REVIEW, now)
            posting = _create_posting(job, source, processed, now, raw_payload)
            logger.warning(
                "dedupe: ambiguous match source=%s external_id=%s candidates=%s",
                source.slug,
                processed.external_id,
                ",".join(str(pk) for pk in ambiguous_with),
            )
            return DedupeResult(
                action=DedupeAction.AMBIGUOUS,
                job=job,
                posting=posting,
                created_job=True,
                created_posting=True,
                ambiguous_with=ambiguous_with,
            )

        job = _create_job(company, processed, Job.Status.PENDING_REVIEW, now)
        posting = _create_posting(job, source, processed, now, raw_payload)
        return DedupeResult(
            action=DedupeAction.NEW,
            job=job,
            posting=posting,
            created_job=True,
            created_posting=True,
        )


def _get_or_create_company(name: str) -> Company:
    """Return the locked Company row for ``name``, creating it if absent."""
    normalized = normalize_dedup_component(name)
    company = Company.objects.select_for_update().filter(normalized_name=normalized).first()
    if company is not None:
        return company
    try:
        with transaction.atomic():
            return Company.objects.create(name=name, normalized_name=normalized)
    except IntegrityError:
        # Another worker created the company concurrently; lock and use it.
        company = Company.objects.select_for_update().filter(normalized_name=normalized).first()
        if company is None:
            raise
        return company


def _ambiguous_candidate_ids(
    company: Company, processed: ProcessedJob, cutoff: datetime
) -> tuple[int, ...]:
    """Jobs with the same normalized title and company but a different key.

    A different ``dedup_key`` for the same title and company means the
    ``country-or-remote`` component differs: exactly the ambiguous case.
    """
    normalized_title = normalize_dedup_component(processed.title)
    rows = (
        Job.objects.filter(
            company=company,
            created_at__gte=cutoff,
            status__in=MATCHABLE_STATUSES,
        )
        .exclude(dedup_key=processed.dedup_key)
        .order_by("created_at", "pk")
        .values_list("pk", "title")
    )
    return tuple(
        int(pk) for pk, title in rows if normalize_dedup_component(title) == normalized_title
    )


def _create_job(company: Company, processed: ProcessedJob, status: str, now: datetime) -> Job:
    return Job.objects.create(
        company=company,
        company_name=processed.company_name,
        title=processed.title,
        description=processed.description,
        role_type=processed.role_type,
        # Job.track is non-nullable; Uncategorised jobs keep the model default
        # track and stay non-public because role_type is Uncategorised.
        track=processed.track or Job.Track.CORE,
        experience_level=processed.experience_level,
        location_type=processed.location_type,
        location_detail=processed.location or "",
        eligibility=processed.eligibility,
        eligibility_evidence=processed.eligibility_evidence,
        salary_min=processed.salary_min,
        salary_max=processed.salary_max,
        salary_currency=processed.salary_currency or "",
        salary_period=processed.salary_period or "",
        tags=list(processed.tags),
        status=status,
        dedup_key=processed.dedup_key,
        posted_at=processed.posted_at,
        created_at=now,
    )


def _create_posting(
    job: Job,
    source: Source,
    processed: ProcessedJob,
    now: datetime,
    raw_payload: dict[str, object] | None,
) -> Posting:
    return Posting.objects.create(
        job=job,
        source=source,
        external_id=processed.external_id,
        source_url=processed.url,
        apply_url=processed.url,
        payload_hash=_payload_hash(raw_payload),
        raw_payload=raw_payload,
        first_seen_at=now,
        last_seen_at=now,
        missing_runs=0,
        gone_at=None,
    )


def _payload_hash(raw_payload: dict[str, object] | None) -> str:
    if raw_payload is None:
        return ""
    canonical = json.dumps(
        raw_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
