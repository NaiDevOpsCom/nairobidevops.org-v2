"""Invalidate the shared cache when a job changes.

Covers every change made through the ORM one object at a time: an admin edit, a
sync that saves a job, an expiry that saves a job. ``QuerySet.update()`` and the
``bulk_*`` methods send no signal, so code that uses them calls
``cachekeys.bump_version_on_commit()`` itself when it has changed something.
"""

from __future__ import annotations

from typing import Any

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.common import cachekeys

from .models import Job, Source, SyncRun


@receiver(post_save, sender=Job, dispatch_uid="catalog.job_saved_bump_cache")
@receiver(post_delete, sender=Job, dispatch_uid="catalog.job_deleted_bump_cache")
def bump_cache_version(sender: type[Job], using: str, **kwargs: Any) -> None:
    cachekeys.bump_version_on_commit(using=using)


@receiver(post_save, sender=Source, dispatch_uid="catalog.source_saved_bump_cache")
@receiver(post_delete, sender=Source, dispatch_uid="catalog.source_deleted_bump_cache")
@receiver(post_save, sender=SyncRun, dispatch_uid="catalog.syncrun_saved_bump_cache")
@receiver(post_delete, sender=SyncRun, dispatch_uid="catalog.syncrun_deleted_bump_cache")
def bump_source_cache_version(
    sender: type[Source] | type[SyncRun], using: str, **kwargs: Any
) -> None:
    """Source health and ``last_synced_at`` change even when no Job row changes."""
    cachekeys.bump_version_on_commit(using=using)
