"""Pipeline normalization: clean accepted records into canonical form.

Pure: no database, no network, no Django. Never raises.
"""

from __future__ import annotations

import html
import logging
import re

from apps.sources.models import NormalizedJob

logger = logging.getLogger(__name__)

_HTML_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")


def strip_html(text: str) -> str:
    """Strip HTML tags, unescape entities and collapse whitespace.

    Stored descriptions must be plain text (PRD SEC-1 / issue #536 AC2), so any
    residual markup is removed here as a defensive second layer on top of the
    collector's own stripping.
    """
    text = _HTML_TAG.sub(" ", text)
    text = html.unescape(text)
    return _SPACES.sub(" ", text).strip()


def _collapse(text: str | None) -> str:
    return _SPACES.sub(" ", text or "").strip()


def normalize_job(job: NormalizedJob) -> NormalizedJob:
    """Return a cleaned copy of ``job``.

    Titles, companies, locations and external ids are trimmed; descriptions are
    stripped of HTML. ``posted_at`` is already tz-aware UTC from the
    ``NormalizedJob`` validator and is preserved as-is.
    """
    return NormalizedJob(
        external_id=_collapse(job.external_id),
        title=_collapse(job.title),
        company_name=_collapse(job.company_name),
        location=(_collapse(job.location) or None) if job.location is not None else None,
        url=job.url,
        description=strip_html(job.description),
        posted_at=job.posted_at,
        is_remote=job.is_remote,
        source_slug=_collapse(job.source_slug),
        tags=list(job.tags),
        salary_raw=job.salary_raw,
    )
