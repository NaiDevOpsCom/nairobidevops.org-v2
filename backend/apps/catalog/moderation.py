"""Moderation decisions on a job: the one place the status machine is enforced.

``pending_review -> active`` (approve) and ``pending_review -> rejected`` (reject).
``rejected`` is reachable only from ``pending_review`` (PRD section 9). The admin
calls these functions; nothing else changes ``Job.status`` by hand.

Each decision locks the row, so two moderators cannot decide the same job twice,
and saves through ``Job.save`` so ``post_save`` receivers (cache version bump) run.
``job_decided`` tells other apps (submissions) without this app importing them.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.dispatch import Signal
from django.utils import timezone

from apps.ingest.classify import ROLE_RULES, UNCATEGORISED

from .models import Job

#: Sent inside the decision's transaction. Arguments: job, decision ("approved" or
#: "rejected"), by (username).
job_decided = Signal()

APPROVED = "approved"
REJECTED = "rejected"
DEFAULT_FEATURE_DAYS = 30

#: Role name -> track, from the classifier's own rules, so promoting a title can
#: only pick a role the classifier knows and always gets the matching track.
ROLE_TRACKS: dict[str, str] = {role: str(track.value) for _name, track, role, _rx in ROLE_RULES}


class ModerationError(Exception):
    """The decision is not allowed for this job in its current state."""


def _decide(job_id: int, status: str, decision: str, by: str) -> Job:
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job_id)
        if job.status != Job.Status.PENDING_REVIEW:
            raise ModerationError(
                f"'{job.title}' is {job.get_status_display().lower()}, not pending review"
            )
        if status == Job.Status.ACTIVE and job.role_type == UNCATEGORISED:
            raise ModerationError(
                f"'{job.title}' is Uncategorised and can never be public: promote it first"
            )
        job.status = status
        job.save(update_fields=["status", "updated_at"])
        # If approving a job whose postings are all gone, expire it immediately
        # so an approved job with no live listings never appears publicly.
        if (
            status == Job.Status.ACTIVE
            and job.postings.exists()
            and not job.postings.filter(gone_at__isnull=True).exists()
        ):
            from apps.catalog.lifecycle import expire_job

            expire_job(job, reason="absence", now=timezone.now())
            # Refresh so callers and job_decided signal listeners observe the
            # final status (EXPIRED), not the pre-expiry ACTIVE state.
            job.refresh_from_db()
        job_decided.send(sender=Job, job=job, decision=decision, by=by)
    return job


def approve(job_id: int, *, by: str) -> Job:
    """Publish a pending job. Raises ``ModerationError`` unless it is pending review."""
    return _decide(job_id, Job.Status.ACTIVE, APPROVED, by)


def reject(job_id: int, *, by: str) -> Job:
    """Reject a pending job. Raises ``ModerationError`` unless it is pending review."""
    return _decide(job_id, Job.Status.REJECTED, REJECTED, by)


def promote(job_id: int, role_type: str) -> Job:
    """Give an Uncategorised job a role the classifier knows, and that role's track.

    This fixes one job. The lasting fix is a classifier rule and a golden-set test,
    or the next job with the same title is Uncategorised again.
    """
    if role_type not in ROLE_TRACKS:
        raise ModerationError(f"'{role_type}' is not a role the classifier knows")
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job_id)
        if job.role_type != UNCATEGORISED:
            raise ModerationError(f"'{job.title}' is already {job.role_type}")
        job.role_type = role_type
        job.track = ROLE_TRACKS[role_type]
        job.save(update_fields=["role_type", "track", "updated_at"])
    return job


def feature(job_id: int, *, until: datetime | None = None, now: datetime | None = None) -> Job:
    """Feature a job until ``until`` (default: 30 days from now)."""
    moment = now or timezone.now()
    end = until or moment + timedelta(days=DEFAULT_FEATURE_DAYS)
    if end <= moment:
        raise ModerationError("featured_until must be in the future")
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job_id)
        job.is_featured = True
        job.featured_until = end
        job.save(update_fields=["is_featured", "featured_until", "updated_at"])
    return job


def unfeature(job_id: int) -> Job:
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job_id)
        job.is_featured = False
        job.featured_until = None
        job.save(update_fields=["is_featured", "featured_until", "updated_at"])
    return job


def set_verified(job_id: int, verified: bool) -> Job:
    """Set or clear the human Verified badge. Never touches the eligibility label."""
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job_id)
        job.verified = verified
        job.save(update_fields=["verified", "updated_at"])
    return job
