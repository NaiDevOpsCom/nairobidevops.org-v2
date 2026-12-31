"""We Work Remotely RSS collector: fetch, parse and normalize RSS job records.

Pure parsing and normalization. The only database touch is the fetch budget
(:func:`apps.sources.budget.consume`), which is called *outside* any
transaction and commits on its own. The collector returns a
:class:`CollectionResult`; the pipeline (L8) persists run outcomes.

Every HTTP attempt (including retries) consumes the fetch budget, so a WWR
run can never exceed its daily allowance.

Rolling window: only items whose ``pubDate`` falls within ``WINDOW_DAYS`` of
now are collected. Older items are skipped (not errors). This matches the
rolling-window feed contract: ``complete_snapshot`` is false, so jobs never
expire by absence.

System Design v2.1 section 5, Task Plan v3.1 L10 (issue #541).
"""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree

import httpx
from pydantic import ValidationError

from apps.catalog.models import SyncRun
from apps.sources.budget import consume
from apps.sources.collector import CollectionResult, HttpClient
from apps.sources.models import NormalizedJob, RssFeed, RssItemRaw

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_CAP_SECONDS = 30.0
DEFAULT_MAX_BYTES = 4 * 1024 * 1024  # 4 MiB: admits real feeds, rejects runaway payloads
REQUEST_TIMEOUT_SECONDS = 30.0

# Rolling window: only jobs published within this many days are collected.
# Matches the documented 45-day age expiry for rolling-window sources.
WINDOW_DAYS = 45

# Transient HTTP statuses worth retrying. Permanent client errors (4xx except
# 408/429) fail immediately rather than consuming retry budget.
_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

_HTML_TAG = re.compile(r"<[^>]+>")


class RssCollector:
    """Fetch WWR RSS jobs and normalize them.

    The HTTP client is injected so tests run entirely from fixtures with no
    network. Each attempt consumes the fetch budget via
    :func:`apps.sources.budget.consume`; for scheduled runs the first attempt
    is charged to the scheduled allowance and retries to the reserved
    allowance. Manual runs charge every attempt to the reserved allowance.

    The collector is bound to the source-configured URL at construction time;
    it never accepts caller-supplied or user-controlled URLs, so there is no
    path for an untrusted URL to bypass :func:`apps.common.netsafe.safe_fetch`.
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
        window_days: int = WINDOW_DAYS,
    ) -> None:
        self.source_slug = source_slug
        self.source_url = source_url
        self.run = run
        self.http_client = http_client
        self.max_retries = max_retries
        self.max_bytes = max_bytes
        self.is_manual = is_manual
        self.window_days = window_days

    def collect(self) -> CollectionResult:
        """Fetch one feed, normalize valid in-window records, drop malformed ones.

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
                raise RuntimeError(f"rss collect failed: {exc}") from exc

            if response.status >= 400:
                last_error = f"HTTP {response.status}"
                if response.status in _TRANSIENT_STATUSES and attempt < self.max_retries:
                    self._backoff(attempt)
                    continue
                # Permanent client/server error: fail without consuming more
                # retry budget.
                raise RuntimeError(f"rss collect failed: HTTP {response.status}")
            return response.body

        raise RuntimeError(f"rss collect failed after {self.max_retries} attempts: {last_error}")

    @staticmethod
    def _backoff(attempt: int) -> None:
        """Capped exponential backoff between attempts."""
        delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_CAP_SECONDS)
        time.sleep(delay)

    # --- parse -----------------------------------------------------------

    def _parse(self, body: bytes) -> RssFeed:
        """Validate the RSS feed envelope.

        Raises :class:`xml.etree.ElementTree.ParseError` on malformed XML.
        Raises :class:`pydantic.ValidationError` on a changed feed shape -- a
        contract break that tests catch in fixtures, never production.
        """
        # XXE protection: Python 3.12's ElementTree defaults resolve_entities=False,
        # so external entities are not resolved. The feed URL is operator-configured
        # in YAML, not user-supplied input (defense in depth).
        root = ElementTree.fromstring(body)  # noqa: S314
        channel = root.find("channel")
        if channel is None:
            raise ValueError("RSS feed has no <channel> element")
        items: list[dict[str, Any]] = []
        for item_el in channel.findall("item"):
            items.append(self._element_to_dict(item_el))
        data = {"items": items}
        return RssFeed.model_validate(data)

    @staticmethod
    def _element_to_dict(element: ElementTree.Element) -> dict[str, Any]:
        """Convert an XML element's children to a dict keyed by tag name.

        Namespaced tags (e.g. ``{uri}creator``) are reduced to their local
        name. Multiple children with the same tag (e.g. ``<category>``) are
        combined into a list.
        """
        data: dict[str, Any] = {}
        lists: dict[str, list[str]] = {}
        for child in element:
            tag = child.tag
            if "}" in tag:
                tag = tag.split("}", 1)[1]
            text = (child.text or "").strip()
            if tag in lists:
                lists[tag].append(text)
            elif tag in data:
                # Promote existing scalar to a list.
                lists[tag] = [data.pop(tag), text]
            else:
                data[tag] = text
        data.update(dict(lists.items()))
        return data

    # --- normalize -------------------------------------------------------

    def _normalize(self, raw: RssFeed) -> CollectionResult:
        """Turn raw RSS items into :class:`NormalizedJob`, dropping malformed ones.

        Items outside the rolling window are skipped (logged, not counted as
        rejected) because they arrived but are out of scope.
        """
        now = datetime.now(UTC)
        jobs: list[NormalizedJob] = []
        rejected = 0
        errors: list[str] = []

        for record_dict in raw.items:
            try:
                record = RssItemRaw.model_validate(record_dict)
            except (ValidationError, ValueError, KeyError, TypeError) as exc:
                rejected += 1
                errors.append(f"{type(exc).__name__}: {exc}")
                logger.warning("weworkremotely: dropped malformed record: %s", exc)
                continue

            # Rolling-window filter: skip items outside the window.
            if not self._is_within_window(record, now):
                logger.debug(
                    "weworkremotely: skipped item outside rolling window: %s",
                    record.guid or str(record.link),
                )
                continue

            try:
                jobs.append(self._normalize_record(record))
            except (ValidationError, ValueError, KeyError, TypeError) as exc:
                rejected += 1
                errors.append(f"{type(exc).__name__}: {exc}")
                logger.warning("weworkremotely: dropped malformed record: %s", exc)

        return CollectionResult(
            jobs=tuple(jobs),
            fetched=len(raw.items),  # what arrived, not the limit
            accepted=len(jobs),
            rejected=rejected,
            errors=tuple(errors),
        )

    def _is_within_window(self, record: RssItemRaw, now: datetime) -> bool:
        """Return True when the record's pubDate falls within the rolling window."""
        pub_date = self._parse_publication_date(record.pub_date)
        if pub_date is None:
            # Missing date: cannot place in window; treat as outside.
            return False
        cutoff = now - timedelta(days=self.window_days)
        future_tolerance = timedelta(hours=24)
        return cutoff <= pub_date <= now + future_tolerance

    def _normalize_record(self, record: RssItemRaw) -> NormalizedJob:
        posted_at = self._parse_publication_date(record.pub_date)
        if posted_at is None:
            # Should not happen: _is_within_window already filtered missing dates.
            posted_at = datetime.now(UTC)
        # Company: prefer dc:creator/creator, fall back to author.
        company = record.creator or record.author or "Unknown"
        # External id: prefer guid, fall back to link.
        external_id = record.guid or str(record.link)
        tags = self._categories_to_tags(record.category)
        return NormalizedJob(
            external_id=external_id,
            title=record.title,
            company_name=company,
            location=None,  # WWR RSS does not provide a structured location
            url=str(record.link),
            description=_strip_html(record.description),
            posted_at=posted_at,
            is_remote=True,  # every WWR job is remote
            source_slug=self.source_slug,
            tags=tags,
            salary_raw=None,  # WWR RSS does not provide salary
        )

    @staticmethod
    def _categories_to_tags(category: str | list[str] | None) -> list[str]:
        """Convert the RSS category field(s) into a tag list."""
        if category is None:
            return []
        if isinstance(category, list):
            return [c for c in category if c]
        return [category] if category else []

    @staticmethod
    def _parse_publication_date(value: str | None) -> datetime | None:
        """Parse RFC 822 ``pubDate`` as tz-aware UTC. Returns None if missing/invalid."""
        if not value:
            return None
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)


def _strip_html(html_text: str) -> str:
    """Strip HTML tags and unescape entities, returning plain text."""
    text = _HTML_TAG.sub(" ", html_text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()
