"""Pydantic models for the Remotive collector.

The raw models describe Remotive's response shape exactly as the API returns it;
the normalized model is the shared job shape every source emits and the
pipeline (L8) consumes. No database, no network here.

The response envelope keeps ``jobs`` as raw items so individual records can be
validated (and dropped) one at a time rather than failing the whole envelope
on a single malformed record. Remotive's envelope uses hyphenated keys
(``job-count``, ``total-job-count``); the model declares aliases so those
metadata fields populate correctly.

System Design v2.1 section 5, Task Plan v3.1 L7 (issue #535).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    field_validator,
)

# Bounded string types aligned with catalog.Job column lengths.
_Title = Annotated[str, StringConstraints(min_length=1, max_length=300)]
_CompanyName = Annotated[str, StringConstraints(min_length=1, max_length=200)]
_Location = Annotated[str | None, StringConstraints(max_length=200)]
_ExternalId = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class RemotiveJobRaw(BaseModel):
    """One job record exactly as Remotive's ``/api/remote-jobs`` returns it.

    Required fields (``id``, ``url``, ``title``, ``company_name``,
    ``publication_date``) must be present; a record missing any of them is
    malformed and is dropped by the collector. Unknown/added fields are
    ignored. String fields are bounded to match catalog column lengths so
    oversized feed values are rejected at the record level rather than
    silently truncated downstream.
    """

    model_config = ConfigDict(extra="ignore")

    id: int
    url: HttpUrl
    title: _Title
    company_name: _CompanyName
    company_logo: HttpUrl | None = None
    category: _Title | None = None
    tags: list[str] = Field(default=[], max_length=100)
    job_type: str | None = None
    publication_date: str
    candidate_required_location: _Location = None
    salary: str | None = None
    description: str = ""


class RemotiveResponse(BaseModel):
    """The full Remotive ``/api/remote-jobs`` response envelope.

    ``jobs`` is deliberately kept as raw items so individual records can be
    validated (and dropped) one at a time rather than failing the whole
    envelope on a single malformed record. A non-object entry such as
    ``null`` passes envelope validation here and is counted as rejected
    during per-record normalization, preserving valid jobs in the batch.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    jobs: list[Any] = Field(validation_alias="jobs")
    job_count: int | None = Field(
        default=None,
        validation_alias=AliasChoices("job_count", "job-count"),
    )
    total_job_count: int | None = Field(
        default=None,
        validation_alias=AliasChoices("total_job_count", "total-job-count"),
    )


class RssItemRaw(BaseModel):
    """One RSS ``<item>`` element exactly as a source feed returns it.

    Required fields (``title``, ``link``) must be present; a record missing any
    of them is malformed and is dropped by the collector. Unknown/added fields
    are ignored. String fields are bounded to match catalog column lengths so
    oversized feed values are rejected at the record level rather than silently
    truncated downstream.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    title: _Title
    link: HttpUrl
    description: str = ""
    pub_date: str | None = Field(
        default=None,
        validation_alias="pubDate",
    )
    guid: str | None = None
    creator: str | None = Field(
        default=None,
        validation_alias=AliasChoices("dc:creator", "creator"),
    )
    author: str | None = None
    category: str | list[str] | None = None


class RssFeed(BaseModel):
    """RSS feed channel containing a list of ``<item>`` elements.

    ``items`` is kept as raw items so individual records can be validated and
    dropped one at a time rather than failing the whole feed on a single
    malformed record.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    items: list[Any] = Field(validation_alias="item")


class NormalizedJob(BaseModel):
    """The shared normalized job shape every source emits.

    This is the L7 -> L8 contract: collectors produce ``NormalizedJob``
    instances and the pipeline (L8) classifies, checks eligibility, dedupes
    and stores them. ``is_remote`` and ``location`` feed
    :func:`apps.ingest.eligibility.evaluate` via its ``EligibilityInput``.
    ``posted_at`` is enforced as tz-aware UTC. ``description`` is plain text
    (HTML stripped by the collector). ``tags`` and ``salary_raw`` are passed
    through so L8 can populate the catalog's salary and tag fields.
    """

    model_config = ConfigDict(extra="ignore")

    external_id: _ExternalId
    title: _Title
    company_name: _CompanyName
    location: _Location = None
    url: str
    description: str = ""
    posted_at: datetime  # tz-aware UTC; enforced by validator below
    is_remote: bool
    source_slug: str
    tags: list[str] = Field(default=[], max_length=100)
    salary_raw: str | None = None

    @field_validator("posted_at")
    @classmethod
    def _ensure_utc(cls, v: datetime) -> datetime:
        """Reject naive timestamps and normalize to UTC."""
        if v.tzinfo is None:
            raise ValueError("posted_at must be timezone-aware")
        return v.astimezone(UTC)
