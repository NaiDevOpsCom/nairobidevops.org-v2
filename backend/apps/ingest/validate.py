"""Pipeline input validation: a defensive second layer on top of ``NormalizedJob``.

Collectors already validate the raw source shape (see ``apps.sources.collector``).
This module re-validates the normalized record before it reaches classification
and eligibility, so no malformed or hostile record can raise out of the pipeline.

Pure: no database, no network, no Django. Never raises.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

from apps.sources.models import NormalizedJob

logger = logging.getLogger(__name__)

_MAX_URL_LENGTH = 2048
_ALLOWED_SCHEMES = frozenset({"http", "https"})


@dataclass(frozen=True)
class Rejection:
    """A record the pipeline could not process.

    Attributes:
        source: the source slug the record came from.
        external_id: the source's identifier for the record (may be empty).
        reason: a human-readable reason the record was rejected.
    """

    source: str
    external_id: str
    reason: str


def _valid_url(url: str) -> bool:
    """Return True only when ``url`` uses an http(s) scheme and names a host."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme.lower() in _ALLOWED_SCHEMES and bool(parts.hostname)


def validate_job(job: NormalizedJob, source: str) -> NormalizedJob | Rejection:
    """Validate a normalized job record.

    Returns the job unchanged when valid, otherwise a :class:`Rejection`.

    Required fields must be present and the URL must use the ``http`` or
    ``https`` scheme (PRD SEC-2). ``NormalizedJob`` already enforces the
    bounded string fields (title, company, external id) via Pydantic; this
    layer additionally guards the unbounded ``url`` field and required fields
    in case the record was constructed outside Pydantic validation.
    """
    external_id = job.external_id.strip() if job.external_id else ""

    if not job.title or not job.title.strip():
        return Rejection(source, external_id, "missing title")
    if not job.company_name or not job.company_name.strip():
        return Rejection(source, external_id, "missing company_name")
    if not external_id:
        return Rejection(source, external_id, "missing external_id")
    if not job.url or not job.url.strip():
        return Rejection(source, external_id, "missing url")
    if not _valid_url(job.url):
        return Rejection(source, external_id, f"unsupported URL scheme: {job.url!r}")
    if len(job.url) > _MAX_URL_LENGTH:
        return Rejection(source, external_id, "url too long")
    return job
