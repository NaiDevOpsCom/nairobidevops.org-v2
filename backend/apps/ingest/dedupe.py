"""Deduplication stage (L08B): same-source, cross-source and ambiguous matches.

Rules (Project Brief v2.1, PRD v4.1 section 7, System Design v2.1 section 5):

1. Same source: ``(source, external_id)`` is unique. A repeat sighting updates
   ``last_seen_at`` and, when ``reset_expiry_state`` is true (a clean complete
   non-anomalous run), resets ``missing_runs``, clears ``gone_at`` and returns an
   expired canonical job to ``pending_review``. It never creates another job or
   posting.
2. Cross-source: a matching ``dedup_key`` within the inclusive 14-day window
   ending at ``now`` attaches the new posting to an open existing job that has
   no posting from the incoming source yet. The first-inserted job keeps its
   page and fields.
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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from django.db import IntegrityError, OperationalError, transaction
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
    ``SyncRun`` counters. Saving a ``Job`` (new or reopened) bumps the cache
    through its post-save signal; an ``EXACT_MATCH`` creates only a posting, so
    L08C bumps the cache for ``created_posting``. A ``SAME_SOURCE`` repeat only
    changes non-public sighting fields and needs no cache bump unless its job
    was reopened (which already saved the job).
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
    reset_expiry_state: bool = True,
) -> DedupeResult:
    """Deduplicate and store one processed record.

    ``reset_expiry_state`` controls whether a same-source repeat clears
    ``missing_runs`` / ``gone_at`` and reopens an expired canonical job. Direct
    calls default to true; L08C must pass false while a run's completeness or
    anomaly status is still unknown, then call :func:`finalize_seen_postings`
    only after a clean complete non-anomalous run.

    Runs in one transaction. A concurrent worker that inserts the same
    ``(source, external_id)`` posting first causes an ``IntegrityError``; the
    whole transaction rolls back and the call is retried once, which then
    takes the same-source path. MySQL deadlocks during concurrent company
    creation are retried once as well. Other unexpected errors propagate so
    the caller (L08C) can isolate the record without failing the batch.
    """
    moment = now or timezone.now()
    try:
        return _record_job_once(
            processed,
            source,
            moment,
            raw_payload,
            reset_expiry_state=reset_expiry_state,
        )
    except IntegrityError:
        # Most likely a concurrent insert of the same (source, external_id)
        # posting, or a company row created between lookup and insert.
        return _record_job_once(
            processed,
            source,
            moment,
            raw_payload,
            reset_expiry_state=reset_expiry_state,
        )
    except OperationalError as exc:
        if not _is_mysql_deadlock(exc):
            raise
        return _record_job_once(
            processed,
            source,
            moment,
            raw_payload,
            reset_expiry_state=reset_expiry_state,
        )


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    """Return true for MySQL error 1213 (deadlock), which rolls back the transaction."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if current.args and current.args[0] == 1213:
            return True
        current = current.__cause__ or current.__context__
    return False


def finalize_seen_postings(posting_ids: Iterable[int]) -> int:
    """Reset expiry state for postings seen during a clean complete run.

    L08C calls this once a run is known complete and non-anomalous after
    recording its records with ``reset_expiry_state=False``. It clears
    ``missing_runs`` / ``gone_at`` on those postings and moves any canonical
    ``expired`` job back to ``pending_review`` with ``expired_at`` cleared.
    ``rejected`` and ``archived`` jobs stay closed. Returns the number of
    postings matched.
    """
    ids = list(dict.fromkeys(posting_ids))
    if not ids:
        return 0
    with transaction.atomic():
        postings = list(Posting.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
        job_ids = {posting.job_id for posting in postings}
        jobs = (
            {
                job.pk: job
                for job in Job.objects.select_for_update().filter(pk__in=job_ids).order_by("pk")
            }
            if job_ids
            else {}
        )
        for posting in postings:
            posting.missing_runs = 0
            posting.gone_at = None
            posting.save(update_fields=["missing_runs", "gone_at"])
            _reopen_expired_job(jobs[posting.job_id])
    return len(postings)


def _record_job_once(
    processed: ProcessedJob,
    source: Source,
    now: datetime,
    raw_payload: dict[str, object] | None,
    *,
    reset_expiry_state: bool,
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
            fields = ["last_seen_at"]
            job = existing.job
            if reset_expiry_state:
                existing.missing_runs = 0
                existing.gone_at = None
                fields.extend(["missing_runs", "gone_at"])
                job = Job.objects.select_for_update().get(pk=existing.job_id)
            existing.save(update_fields=fields)
            if reset_expiry_state:
                _reopen_expired_job(job)
            return DedupeResult(
                action=DedupeAction.SAME_SOURCE,
                job=job,
                posting=existing,
                created_job=False,
                created_posting=False,
            )

        company = _get_or_create_company(processed.company_name)
        cutoff = now - MATCH_WINDOW

        exact = (
            Job.objects.select_for_update()
            .filter(
                dedup_key=processed.dedup_key,
                created_at__gte=cutoff,
                created_at__lte=now,
                status__in=MATCHABLE_STATUSES,
            )
            .exclude(postings__source=source)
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

        ambiguous_with = _ambiguous_candidate_ids(
            company, processed, source, cutoff=cutoff, now=now
        )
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


def _reopen_expired_job(job: Job) -> None:
    if job.status != Job.Status.EXPIRED:
        return
    job.status = Job.Status.PENDING_REVIEW
    job.expired_at = None
    job.save(update_fields=["status", "expired_at", "updated_at"])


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
    company: Company,
    processed: ProcessedJob,
    source: Source,
    *,
    cutoff: datetime,
    now: datetime,
) -> tuple[int, ...]:
    """Lock jobs with the same normalized title and company but a different key.

    A different ``dedup_key`` for the same title and company means the
    ``country-or-remote`` component differs: exactly the ambiguous case. Jobs
    already carrying a posting from the incoming source are excluded, so two
    distinct external IDs from one source never collapse onto one canonical
    job.
    """
    normalized_title = normalize_dedup_component(processed.title)
    candidates = (
        Job.objects.select_for_update()
        .filter(
            company=company,
            created_at__gte=cutoff,
            created_at__lte=now,
            status__in=MATCHABLE_STATUSES,
        )
        .exclude(dedup_key=processed.dedup_key)
        .exclude(postings__source=source)
        .order_by("created_at", "pk")
    )
    return tuple(
        int(job.pk)
        for job in candidates
        if normalize_dedup_component(job.title) == normalized_title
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
