"""Pydantic models for the Remotive collector.

The raw models describe Remotive's response shape exactly as the API returns it;
the normalized model is the shared job shape every source emits and the
pipeline (L8) consumes. No database, no network here.

The response envelope keeps ``jobs`` as raw dicts so the collector can validate
each record individually: a malformed record is dropped and counted as
rejected without failing the batch, while a changed feed *shape* (missing or
renamed ``jobs`` key) still fails envelope validation -- a contract break that
tests catch in fixtures, never production.

System Design v2.1 section 5, Task Plan v3.1 L7 (issue #535).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, HttpUrl


class RemotiveJobRaw(BaseModel):
    """One job record exactly as Remotive's ``/api/remote-jobs`` returns it.

    Required fields (``id``, ``url``, ``title``, ``company_name``,
    ``publication_date``) must be present; a record missing any of them is
    malformed and is dropped by the collector. Unknown/added fields are
    ignored.
    """

    model_config = ConfigDict(extra="ignore")

    id: int
    url: HttpUrl
    title: str
    company_name: str
    company_logo: HttpUrl | None = None
    category: str | None = None
    tags: list[str] = []
    job_type: str | None = None
    publication_date: str
    candidate_required_location: str | None = None
    salary: str | None = None
    description: str = ""


class RemotiveResponse(BaseModel):
    """The full Remotive ``/api/remote-jobs`` response envelope.

    ``jobs`` is deliberately kept as raw dicts so individual records can be
    validated (and dropped) one at a time rather than failing the whole
    envelope on a single malformed record.
    """

    model_config = ConfigDict(extra="ignore")

    jobs: list[dict[str, Any]]
    job_count: int | None = None
    total_job_count: int | None = None


class NormalizedJob(BaseModel):
    """The shared normalized job shape every source emits.

    This is the L7 -> L8 contract: collectors produce ``NormalizedJob``
    instances and the pipeline (L8) classifies, checks eligibility, dedupes
    and stores them. ``is_remote`` and ``location`` feed
    :func:`apps.ingest.eligibility.evaluate` via its ``EligibilityInput``.
    """

    model_config = ConfigDict(extra="ignore")

    external_id: str
    title: str
    company_name: str
    location: str | None = None
    url: str
    description: str = ""
    posted_at: datetime  # tz-aware UTC
    is_remote: bool
    source_slug: str
