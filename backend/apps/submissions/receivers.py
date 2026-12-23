"""Keep a submission in step with the decision made on its job."""

from __future__ import annotations

from typing import Any

from django.dispatch import receiver
from django.utils import timezone

from apps.catalog import moderation
from apps.catalog.models import Job

from .models import Submission

_STATUS = {
    moderation.APPROVED: Submission.Status.APPROVED,
    moderation.REJECTED: Submission.Status.REJECTED,
}


@receiver(moderation.job_decided, dispatch_uid="submissions.record_decision")
def record_decision(sender: Any, job: Job, decision: str, by: str, **kwargs: Any) -> None:
    """Runs inside the decision's transaction: both rows change, or neither does."""
    Submission.objects.filter(job=job, status=Submission.Status.PENDING_REVIEW).update(
        status=_STATUS[decision], decided_at=timezone.now(), decided_by=by[:100]
    )
