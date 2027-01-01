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

import html
import json
import logging
import re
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

# Transient HTTP statuses worth retrying. Permanent client errors (4xx except
# 408/429) fail immediately rather than consuming retry budget.
_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

_HTML_TAG = re.compile(r"<[^>]+>")


def _backoff(attempt: int) -> None:
    """Capped exponential backoff between attempts."""
    delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_CAP_SECONDS)
    time.sleep(delay)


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
    """Real HTTP client backed by ``httpx`` (already a project dependency).

    Streams the response body and aborts once accumulated bytes exceed
    ``max_bytes``, so a runaway response cannot exhaust worker memory.
    Follows redirects so a 301/302 from the configured API is resolved to
    the final response instead of being parsed as JSON.
    """

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        body = b""
        with (
            httpx.Client(timeout=timeout, follow_redirects=True) as client,
            client.stream("GET", url) as response,
        ):
            status = response.status_code
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > max_bytes:
                    raise ValueError(f"response body exceeds {max_bytes} bytes")
        return HttpResponse(status, body)


def fetch_with_retry(
    http_client: HttpClient,
    url: str,
    run: SyncRun,
    *,
    max_retries: int = MAX_RETRIES,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
    is_manual: bool = False,
    transient_statuses: frozenset[int] = _TRANSIENT_STATUSES,
    source_name: str = "collector",
) -> bytes:
    """Fetch ``url`` with retry, backoff and fetch-budget consumption.

    Shared by all collectors (:class:`RemotiveCollector`, :class:`RssCollector`)
    so retry and budget policy never diverge.

    Each attempt consumes the fetch budget via :func:`apps.sources.budget.consume`
    *before* the request is made. Network/transport errors and transient HTTP
    statuses are retried with capped exponential backoff; permanent client
    errors and size-cap violations fail immediately.
    """
    last_error = ""
    for attempt in range(1, max_retries + 1):
        reserved = is_manual or (attempt > 1)
        consume(run, reserved=reserved)
        try:
            response = http_client.fetch(url, timeout=timeout, max_bytes=max_bytes)
        except (httpx.HTTPError, OSError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < max_retries:
                _backoff(attempt)
            continue
        except ValueError as exc:
            # Size cap exceeded: not retryable.
            raise RuntimeError(f"{source_name} collect failed: {exc}") from exc

        if response.status >= 400:
            last_error = f"HTTP {response.status}"
            if response.status in transient_statuses and attempt < max_retries:
                _backoff(attempt)
                continue
            raise RuntimeError(f"{source_name} collect failed: HTTP {response.status}")
        return response.body

    raise RuntimeError(f"{source_name} collect failed after {max_retries} attempts: {last_error}")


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
    :func:`apps.sources.budget.consume`; for scheduled runs the first attempt
    is charged to the scheduled allowance and retries to the reserved
    allowance. Manual runs charge every attempt to the reserved allowance.

    The collector is bound to the source-configured URL at construction time;
    it never accepts caller-supplied or user-controlled URLs, so there is no
    path for an untrusted URL to bypass :func:`apps.common.netsafe.safe_fetch`.
    Untrusted URLs (e.g. job apply links) still go through ``safe_fetch``.
    """

    def __init__(
        self,
        source_slug: str,
        source_url: str,
        run: SyncRun,
        http_client: HttpClient,
        *,
        max_retries: int = MAX_RETRIES,
        max_bytes: int = DEFAULT_MAX_BYTES,
        is_manual: bool = False,
    ) -> None:
        self.source_slug = source_slug
        self.source_url = source_url
        self.run = run
        self.http_client = http_client
        self.max_retries = max_retries
        self.max_bytes = max_bytes
        self.is_manual = is_manual

    def collect(self) -> CollectionResult:
        """Fetch one page, normalize valid records, drop malformed ones.

        A malformed record is dropped and counted as rejected; it never fails
        the batch. A changed feed *shape* (envelope validation failure) is
        raised so tests catch it in fixtures, not production.
        """
        body = self._fetch_with_retry()
        raw = self._parse(body)
        return self._normalize(raw)

    # --- fetch -----------------------------------------------------------

    def _fetch_with_retry(self) -> bytes:
        last_error = ""
        for attempt in range(1, self.max_retries + 1):
            # Manual runs charge every attempt to reserved budget; scheduled
            # runs charge only the first attempt to scheduled budget.
            reserved = self.is_manual or (attempt > 1)
            consume(self.run, reserved=reserved)
            try:
                response = self.http_client.fetch(
                    self.source_url, timeout=REQUEST_TIMEOUT_SECONDS, max_bytes=self.max_bytes
                )
            except (httpx.HTTPError, OSError) as exc:
                # Network/transport errors are transient: retry within budget.
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries:
                    self._backoff(attempt)
                continue
            except ValueError as exc:
                # Size cap exceeded: not retryable (a bigger response won't
                # shrink on retry). Fail immediately.
                raise RuntimeError(f"remotive collect failed: {exc}") from exc

            if response.status >= 400:
                last_error = f"HTTP {response.status}"
                if response.status in _TRANSIENT_STATUSES and attempt < self.max_retries:
                    self._backoff(attempt)
                    continue
                # Permanent client/server error: fail without consuming more
                # retry budget.
                raise RuntimeError(f"remotive collect failed: HTTP {response.status}")
            return response.body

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
            description=_strip_html(record.description),
            posted_at=posted_at,
            is_remote=True,  # every Remotive job is remote
            source_slug=self.source_slug,
            tags=list(record.tags),
            salary_raw=record.salary,
        )


def _strip_html(html_text: str) -> str:
    """Strip HTML tags and unescape entities, returning plain text."""
    text = _HTML_TAG.sub(" ", html_text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_publication_date(value: str) -> datetime:
    """Parse Remotive's naive ISO ``publication_date`` as tz-aware UTC."""
    naive = datetime.fromisoformat(value)
    if naive.tzinfo is None:
        return naive.replace(tzinfo=UTC)
    return naive.astimezone(UTC)
