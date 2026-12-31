"""Status lifecycle for canonical jobs (issue #540, L09 Expiry).

Implements the formal status machine documented in PRD v4.1 section 9 and
System Design v2.1 section 5::

    pending_review -> active -> expired -> archived
    rejected         (reachable only from pending_review)

An ``expired`` job returns to ``pending_review`` when one of its postings is
seen again on a clean complete, non-anomalous run (handled by
``apps.ingest.dedupe.finalize_seen_postings``). ``rejected`` and ``archived``
stay closed (terminal).

This module is the single place that changes ``Job.status`` programmatically.
Manual moderation decisions live in ``apps.catalog.moderation`` and remain
untouched. Every transition here is validated, idempotent, audited and
transactional.

Functions never raise on a no-op repeat of an already-applied transition; they
raise :class:`ValueError` on an invalid transition so callers can distinguish a
programming error from a harmless re-run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Job

logger = logging.getLogger(__name__)

#: Reasons recorded with each automated transition, for audit and alerting.
Reason = Literal[
    "absence",  # all postings gone after two complete runs
    "age",  # exceeded maximum permitted age
    "close_date",  # explicit closing date reached
    "re-sighting",  # expired job seen again on a clean complete run
    "admin",  # manual moderation decision (recorded for completeness)
]


@dataclass(frozen=True)
class TransitionRecord:
    """Audit record of one status transition."""

    job_id: int
    from_status: str
    to_status: str
    reason: str
    changed_at: datetime


def _now() -> datetime:
    return timezone.now()


def _audit(record: TransitionRecord) -> None:
    """Write one structured audit line for an automated transition."""
    logger.info(
        "lifecycle: job_id=%d status %s -> %s reason=%s at=%s",
        record.job_id,
        record.from_status,
        record.to_status,
        record.reason,
        record.changed_at.isoformat(),
    )


def _valid_transition(from_status: str, to_status: str) -> bool:
    """Return True if ``from_status -> to_status`` is a legal machine transition."""
    allowed: dict[str, frozenset[str]] = {
        Job.Status.PENDING_REVIEW.value: frozenset(
            {Job.Status.ACTIVE.value, Job.Status.REJECTED.value}
        ),
        Job.Status.ACTIVE.value: frozenset({Job.Status.EXPIRED.value}),
        Job.Status.EXPIRED.value: frozenset(
            {Job.Status.PENDING_REVIEW.value, Job.Status.ARCHIVED.value}
        ),
        Job.Status.REJECTED.value: frozenset[str](),  # terminal
        Job.Status.ARCHIVED.value: frozenset[str](),  # terminal
    }
    return to_status in allowed.get(from_status, frozenset[str]())


def expire_job(
    job: Job,
    *,
    reason: Reason,
    now: datetime | None = None,
) -> TransitionRecord | None:
    """Transition a job to ``expired`` if it is not already expired.

    Idempotent: returns ``None`` (and takes no action) when the job is already
    ``expired``. Raises :class:`ValueError` when the job is in a state from
    which expiry is not permitted (``rejected``, ``archived``, ``pending_review``).

    Sets ``expired_at`` to ``now`` only on the first expiry; subsequent calls
    leave it untouched. ``Job.save`` fires ``post_save`` which bumps the shared
    cache version via ``apps.catalog.signals``.

    Args:
        job: The job to expire.
        reason: Why the job is expiring (absence / age / close_date).
        now: Clock to use; defaults to ``timezone.now()``.

    Returns:
        A :class:`TransitionRecord` when a transition occurred, else ``None``.
    """
    moment = now or _now()

    if job.status == Job.Status.EXPIRED:
        # Already expired: no-op, do not reset expired_at (idempotent re-run).
        return None

    if job.status in (Job.Status.REJECTED, Job.Status.ARCHIVED, Job.Status.PENDING_REVIEW):
        raise ValueError(
            f"cannot expire job {job.pk} ({job.title!r}): status is {job.status}, expected active"
        )

    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job.pk)
        # Recheck the permitted state after acquiring the lock: a concurrent
        # rejection, archival, or reopening could have moved the row out of
        # ``active`` since we loaded it.
        if job.status == Job.Status.EXPIRED:
            return None  # concurrent expiry already applied
        if job.status != Job.Status.ACTIVE:
            raise ValueError(
                f"cannot expire job {job.pk} ({job.title!r}): status is {job.status}, "
                f"expected active"
            )
        from_status = job.status
        job.status = Job.Status.EXPIRED
        if job.expired_at is None:
            job.expired_at = moment
        job.save(update_fields=["status", "expired_at", "updated_at"])

    record = TransitionRecord(
        job_id=job.pk,
        from_status=from_status,
        to_status=Job.Status.EXPIRED,
        reason=reason,
        changed_at=moment,
    )
    _audit(record)
    return record


def reopen_job(
    job: Job,
    *,
    reason: Reason = "re-sighting",
    now: datetime | None = None,
) -> TransitionRecord | None:
    """Reopen an ``expired`` job back to ``pending_review``.

    Idempotent: returns ``None`` when the job is not ``expired``. Clears
    ``expired_at``. ``rejected`` and ``archived`` jobs are never reopened here
    (they are terminal and handled only by moderation / explicit admin action).

    This mirrors ``apps.ingest.dedupe._reopen_expired_job`` but is exposed as a
    named lifecycle operation for callers outside dedupe.
    """
    moment = now or _now()

    if job.status != Job.Status.EXPIRED:
        return None

    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job.pk)
        if job.status != Job.Status.EXPIRED:
            return None
        from_status = job.status
        job.status = Job.Status.PENDING_REVIEW
        job.expired_at = None
        job.save(update_fields=["status", "expired_at", "updated_at"])

    record = TransitionRecord(
        job_id=job.pk,
        from_status=from_status,
        to_status=Job.Status.PENDING_REVIEW,
        reason=reason,
        changed_at=moment,
    )
    _audit(record)
    return record


def archive_job(
    job: Job,
    *,
    reason: Reason,
    now: datetime | None = None,
) -> TransitionRecord | None:
    """Transition an ``expired`` job to ``archived`` (terminal).

    Idempotent: returns ``None`` when already archived. Raises
    :class:`ValueError` when the job is not ``expired``.

    The trigger for archiving (retention period after expiry) is intentionally
    left to the caller; this function only enforces the transition rule.
    """
    moment = now or _now()

    if job.status == Job.Status.ARCHIVED:
        return None

    if job.status != Job.Status.EXPIRED:
        raise ValueError(
            f"cannot archive job {job.pk} ({job.title!r}): status is {job.status}, expected expired"
        )

    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job.pk)
        # Revalidate: a concurrent re-sighting may have moved the row out of
        # ``expired`` since we loaded it. Archive only if still expired.
        if job.status != Job.Status.EXPIRED:
            return None
        if job.status == Job.Status.ARCHIVED:
            return None
        from_status = job.status
        job.status = Job.Status.ARCHIVED
        job.save(update_fields=["status", "updated_at"])

    record = TransitionRecord(
        job_id=job.pk,
        from_status=from_status,
        to_status=Job.Status.ARCHIVED,
        reason=reason,
        changed_at=moment,
    )
    _audit(record)
    return record
