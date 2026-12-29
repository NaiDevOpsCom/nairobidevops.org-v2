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

# Catalog URL fields (``Posting.source_url`` / ``apply_url``) are limited to
# 1000 characters, so a longer URL would pass validation but fail persistence.
_MAX_URL_LENGTH = 1000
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


def _as_str(value: object) -> str | None:
    """Return ``value`` if it is a string, otherwise ``None`` (defensive read)."""
    return value if isinstance(value, str) else None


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

    Never raises: non-string or missing fields are rejected rather than
    failing on string methods, and the rejection reason never interpolates an
    unbounded hostile value.
    """
    external_id_raw = _as_str(getattr(job, "external_id", None))
    title_raw = _as_str(getattr(job, "title", None))
    company_raw = _as_str(getattr(job, "company_name", None))
    url_raw = _as_str(getattr(job, "url", None))

    external_id = (external_id_raw or "").strip()

    if not title_raw or not title_raw.strip():
        return Rejection(source, external_id, "missing title")
    if not company_raw or not company_raw.strip():
        return Rejection(source, external_id, "missing company_name")
    if not external_id:
        return Rejection(source, external_id, "missing external_id")
    if not url_raw or not url_raw.strip():
        return Rejection(source, external_id, "missing url")
    if not _valid_url(url_raw):
        return Rejection(source, external_id, "unsupported URL scheme")
    if len(url_raw) > _MAX_URL_LENGTH:
        return Rejection(source, external_id, "url too long")
    return job
