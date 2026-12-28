"""Remotive collector: fetch, parse and normalize Remotive job records.

Pure parsing and normalization. The only database touch is the fetch budget
(:func:`apps.sources.budget.consume`), which is called *outside* any
transaction and commits on its own. The collector returns a
:class:`CollectionResult`; the pipeline (L8) persists run outcomes.

Every HTTP attempt (including retries) consumes the fetch budget, so a
remotive run can never exceed its daily allowance.

System Design v2.1 section 5, Task Plan v3.1 L7 (issue #535).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import httpx
from pydantic import ValidationError

from apps.catalog.models import SyncRun
from apps.sources.budget import consume
from apps.sources.models import NormalizedJob, RemotiveJobRaw, RemotiveResponse

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_CAP_SECONDS = 30.0
DEFAULT_MAX_BYTES = 4 * 1024 * 1024  # 4 MiB: admits real Remotive pages, rejects runaway payloads
REQUEST_TIMEOUT_SECONDS = 30.0


class HttpResponse:
    """A single HTTP response."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body


class HttpClient(Protocol):
    """Injectable HTTP client.

    Tests supply a fake (no network). Production uses :class:`HttpxClient`.
    """

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse: ...


class HttpxClient:
    """Real HTTP client backed by ``httpx`` (already a project dependency)."""

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url)
            body = response.content
            if len(body) > max_bytes:
                raise ValueError(f"response body exceeds {max_bytes} bytes")
            return HttpResponse(response.status_code, body)


@dataclass(frozen=True)
class CollectionResult:
    """Outcome of one collector run."""

    jobs: tuple[NormalizedJob, ...]
    fetched: int  # records that arrived, never the limit
    accepted: int  # records that normalized successfully
    rejected: int  # malformed records dropped
    errors: tuple[str, ...]


class RemotiveCollector:
    """Fetch Remotive jobs and normalize them.

    The HTTP client is injected so tests run entirely from fixtures with no
    network. Each attempt consumes the fetch budget via
    :func:`apps.sources.budget.consume`; the first attempt is scheduled
    (``reserved=False``) and retries draw on the reserved fetch
    (``reserved=True``).
    """

    def __init__(
        self,
        source_slug: str,
        run: SyncRun,
        http_client: HttpClient,
        *,
        max_retries: int = MAX_RETRIES,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        self.source_slug = source_slug
        self.run = run
        self.http_client = http_client
        self.max_retries = max_retries
        self.max_bytes = max_bytes

    def collect(self, url: str) -> CollectionResult:
        """Fetch one page, normalize valid records, drop malformed ones.

        A malformed record is dropped and counted as rejected; it never fails
        the batch. A changed feed *shape* (envelope validation failure) is
        raised so tests catch it in fixtures, not production.
        """
        body = self._fetch_with_retry(url)
        raw = self._parse(body)
        return self._normalize(raw)

    # --- fetch -----------------------------------------------------------

    def _fetch_with_retry(self, url: str) -> bytes:
        last_error = ""
        for attempt in range(1, self.max_retries + 1):
            # The first attempt is scheduled; retries draw on the reserved fetch.
            consume(self.run, reserved=(attempt > 1))
            try:
                response = self.http_client.fetch(
                    url, timeout=REQUEST_TIMEOUT_SECONDS, max_bytes=self.max_bytes
                )
                if response.status >= 400:
                    last_error = f"HTTP {response.status}"
                    if attempt < self.max_retries:
                        self._backoff(attempt)
                    continue
                return response.body
            except (httpx.HTTPError, OSError, ValueError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries:
                    self._backoff(attempt)
        raise RuntimeError(
            f"remotive collect failed after {self.max_retries} attempts: {last_error}"
        )

    @staticmethod
    def _backoff(attempt: int) -> None:
        """Capped exponential backoff between attempts."""
        delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_CAP_SECONDS)
        time.sleep(delay)

    # --- parse -----------------------------------------------------------

    def _parse(self, body: bytes) -> RemotiveResponse:
        """Validate the response envelope.

        Raises :class:`pydantic.ValidationError` on a changed feed shape -- a
        contract break that tests catch in fixtures, never production.
        """
        data = json.loads(body)
        return RemotiveResponse.model_validate(data)

    # --- normalize -------------------------------------------------------

    def _normalize(self, raw: RemotiveResponse) -> CollectionResult:
        """Turn raw records into :class:`NormalizedJob`, dropping malformed ones."""
        jobs: list[NormalizedJob] = []
        rejected = 0
        errors: list[str] = []

        for record_dict in raw.jobs:
            try:
                record = RemotiveJobRaw.model_validate(record_dict)
                jobs.append(self._normalize_record(record))
            except (ValidationError, ValueError, KeyError, TypeError) as exc:
                rejected += 1
                errors.append(f"{type(exc).__name__}: {exc}")
                logger.warning("remotive: dropped malformed record: %s", exc)

        return CollectionResult(
            jobs=tuple(jobs),
            fetched=len(raw.jobs),  # what arrived, not the limit
            accepted=len(jobs),
            rejected=rejected,
            errors=tuple(errors),
        )

    def _normalize_record(self, record: RemotiveJobRaw) -> NormalizedJob:
        posted_at = _parse_publication_date(record.publication_date)
        return NormalizedJob(
            external_id=str(record.id),
            title=record.title,
            company_name=record.company_name,
            location=record.candidate_required_location,
            url=str(record.url),
            description=record.description,
            posted_at=posted_at,
            is_remote=True,  # every Remotive job is remote
            source_slug=self.source_slug,
        )


def _parse_publication_date(value: str) -> datetime:
    """Parse Remotive's naive ISO ``publication_date`` as tz-aware UTC."""
    naive = datetime.fromisoformat(value)
    if naive.tzinfo is None:
        return naive.replace(tzinfo=UTC)
    return naive.astimezone(UTC)
