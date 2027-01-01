"""We Work Remotely RSS collector: fetch, parse and normalize RSS job records.

Pure parsing and normalization. The only database touch is the fetch budget
(:func:`apps.sources.budget.consume`), which is called *outside* any
transaction and commits on its own. The collector returns a
:class:`CollectionResult`; the pipeline (L8) persists run outcomes.

Every HTTP attempt (including retries) consumes the fetch budget, so a WWR
run can never exceed its daily allowance.

Rolling window: only items whose ``pubDate`` falls within ``WINDOW_DAYS`` of
now are collected. Items with missing or unparseable ``pubDate`` are rejected
(malformed), while valid items outside the window are skipped (not errors).
This matches the rolling-window feed contract: ``complete_snapshot`` is false,
so jobs never expire by absence.

All fetching goes through :func:`apps.common.netsafe.safe_fetch` so that
feed redirects are validated against SSRF (private/loopback/metadata
addresses are rejected on every hop). XML is parsed with ``defusedxml`` to
defend against entity-expansion and external-entity attacks.

System Design v2.1 section 5, Task Plan v3.1 L10 (issue #541).
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import defusedxml.ElementTree as DefusedElementTree  # type: ignore[import-untyped]  # defusedxml ships no type stubs; runtime behavior well-defined
import httpx
from pydantic import ValidationError

from apps.catalog.models import SyncRun
from apps.common.netsafe import (
    FetchError,
    FetchFailedError,
    FetchTimeoutError,
    ResponseTooLargeError,
    safe_fetch,
)
from apps.sources.collector import (
    CollectionResult,
    HttpClient,
    HttpResponse,
    fetch_with_retry,
)
from apps.sources.models import NormalizedJob, RssFeed, RssItemRaw

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
DEFAULT_MAX_BYTES = 4 * 1024 * 1024  # 4 MiB: admits real feeds, rejects runaway payloads
REQUEST_TIMEOUT_SECONDS = 30.0

# Rolling window: only jobs published within this many days are collected.
# Matches the documented 45-day age expiry for rolling-window sources.
WINDOW_DAYS = 45

# Transient HTTP statuses worth retrying. Permanent client errors (4xx except
# 408/429) fail immediately rather than consuming retry budget.
_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

_HTML_TAG = re.compile(r"<[^>]+>")

# Company prefixes commonly found at the start of WWR titles. Stripped when
# they match the record's company value so the public title is clean.
_COMPANY_PREFIX_SEP = re.compile(r"^\s*[:\-]\s*")


class SafeFetchClient:
    """HTTP client backed by :func:`apps.common.netsafe.safe_fetch`.

    Validates the URL (http/https only, no credentials, ports 80/443),
    resolves addresses and rejects non-global ones, follows redirects with
    validation on every hop, and applies timeouts and a size cap. Suitable
    for fetching source-configured RSS feed URLs with SSRF protection.
    """

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        try:
            # Clamp to netsafe's safety limits so a stalled feed cannot occupy
            # a worker for 30 seconds per retry.
            result = safe_fetch(
                url,
                timeout=min(timeout, 5.0),
                deadline_seconds=min(timeout, 15.0),
                max_bytes=max_bytes,
            )
        except ResponseTooLargeError as exc:
            # Size cap exceeded: not retryable.
            raise ValueError(str(exc)) from exc
        except (FetchTimeoutError, FetchFailedError) as exc:
            # Network/transport/timeout errors are transient: retry within budget.
            raise httpx.ConnectError(str(exc)) from exc
        except FetchError as exc:
            # Unsafe URL, too many redirects, etc.: permanent failure.
            raise RuntimeError(f"rss collect failed: {exc}") from exc
        return HttpResponse(result.status, result.body)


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

    def collect(self, now: datetime | None = None) -> CollectionResult:
        """Fetch one feed, normalize valid in-window records, drop malformed ones.

        A malformed record (including missing/unparseable pubDate) is dropped
        and counted as rejected; it never fails the batch. A changed feed
        *shape* (envelope validation failure) is raised so tests catch it in
        fixtures, not production.

        ``now`` overrides the clock for deterministic tests; defaults to now.
        """
        body = fetch_with_retry(
            self.http_client,
            self.source_url,
            self.run,
            max_retries=self.max_retries,
            max_bytes=self.max_bytes,
            timeout=REQUEST_TIMEOUT_SECONDS,
            is_manual=self.is_manual,
            transient_statuses=_TRANSIENT_STATUSES,
            source_name="rss",
        )
        raw = self._parse(body)
        return self._normalize(raw, now=now)

    # --- parse -----------------------------------------------------------

    def _parse(self, body: bytes) -> RssFeed:
        """Validate the RSS feed envelope.

        Uses ``defusedxml`` to defend against XML bombs, entity expansion and
        external-entity (XXE) attacks.

        Raises :class:`defusedxml.ElementTree.ParseError` on malformed XML.
        Raises :class:`pydantic.ValidationError` on a changed feed shape -- a
        contract break that tests catch in fixtures, never production.
        """
        # defusedxml disables external entity resolution and limits entity
        # expansion, protecting against XXE and XML bomb attacks.
        root = DefusedElementTree.fromstring(body)
        channel = root.find("channel")
        if channel is None:
            raise ValueError("RSS feed has no <channel> element")
        items: list[dict[str, Any]] = []
        for item_el in channel.findall("item"):
            items.append(self._element_to_dict(item_el))
        data = {"items": items}
        return RssFeed.model_validate(data)

    @staticmethod
    def _element_to_dict(element: DefusedElementTree.Element) -> dict[str, Any]:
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

    def _normalize(self, raw: RssFeed, now: datetime | None = None) -> CollectionResult:
        """Turn raw RSS items into :class:`NormalizedJob`, dropping malformed ones.

        Items outside the rolling window are skipped (logged, not counted as
        rejected) because they arrived but are out of scope. Items with
        missing or unparseable publication dates are counted as rejected.
        """
        moment = now or datetime.now(UTC)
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
            # Missing/unparseable pubDate counts as rejected (malformed).
            pub_date = self._parse_publication_date(record.pub_date)
            if pub_date is None:
                rejected += 1
                errors.append("ValueError: missing or unparseable publication date")
                logger.warning(
                    "weworkremotely: dropped record with missing/invalid pubDate: %s",
                    record.guid or str(record.link),
                )
                continue
            if not self._is_within_window(pub_date, moment):
                logger.debug(
                    "weworkremotely: skipped item outside rolling window: %s",
                    record.guid or str(record.link),
                )
                continue

            try:
                jobs.append(self._normalize_record(record, pub_date))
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

    def _is_within_window(self, pub_date: datetime | None, now: datetime) -> bool:
        """Return True when ``pub_date`` falls within the rolling window."""
        if pub_date is None:
            return False
        cutoff = now - timedelta(days=self.window_days)
        future_tolerance = timedelta(hours=24)
        return cutoff <= pub_date <= now + future_tolerance

    def _normalize_record(self, record: RssItemRaw, pub_date: datetime) -> NormalizedJob:
        # Company: prefer dc:creator/creator, fall back to author. Reject
        # records with no company rather than substituting a placeholder.
        company = record.creator or record.author
        if not company:
            raise ValueError("missing company (no dc:creator or author)")
        # Strip a leading company prefix from the title (e.g. "Acme Corp: Senior
        # DevOps Engineer" -> "Senior DevOps Engineer").
        title = self._strip_company_prefix(record.title, company)
        # External id: prefer guid, fall back to link.
        external_id = record.guid or str(record.link)
        tags = self._categories_to_tags(record.category)
        # Location: try category tags that look like places; WWR RSS does not
        # provide a structured location field.
        location = self._extract_location(record.category)
        return NormalizedJob(
            external_id=external_id,
            title=title,
            company_name=company,
            location=location,
            url=str(record.link),
            description=_strip_html(record.description),
            posted_at=pub_date,
            is_remote=True,  # every WWR job is remote
            source_slug=self.source_slug,
            tags=tags,
            salary_raw=None,  # WWR RSS does not provide salary
        )

    @staticmethod
    def _strip_company_prefix(title: str, company: str) -> str:
        """Strip a leading ``Company: Title`` or ``Company - Title`` prefix.

        Tries the full company name first, then the company's first word,
        since WWR titles sometimes abbreviate the company.
        """
        candidates = [company]
        first_word = company.split()[0] if company.split() else ""
        if first_word and first_word != company:
            candidates.append(first_word)
        for candidate in candidates:
            pattern = re.compile(rf"^\s*{re.escape(candidate)}\s*[:\-]\s+", re.IGNORECASE)
            stripped = pattern.sub("", title, count=1)
            if stripped != title:
                return stripped
        return title

    @staticmethod
    def _categories_to_tags(category: str | list[str] | None) -> list[str]:
        """Convert the RSS category field(s) into a tag list."""
        if category is None:
            return []
        if isinstance(category, list):
            return [c for c in category if c]
        return [category] if category else []

    @staticmethod
    def _extract_location(category: str | list[str] | None) -> str | None:
        """Best-effort extraction of a location from RSS category tags.

        WWR RSS does not provide a structured location field. Only category
        tags that positively match a known city or country are returned as the
        location, so geographically restricted jobs carry their restrictions
        into eligibility evaluation. Ordinary role/category tags (DevOps,
        Infrastructure, ...) are deliberately not treated as locations.
        """
        cats = record_category_list(category)
        if not cats:
            return None
        for cat in cats:
            lower = cat.lower().strip()
            if lower in _KNOWN_PLACES:
                return cat.strip()
        return None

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


# Known city/country names positively recognized as RSS category locations.
# WWR RSS does not provide a structured location field, so only tags that
# match this list are carried into NormalizedJob.location. Ordinary role and
# category tags (DevOps, Infrastructure, remote, ...) are not locations.
_KNOWN_PLACES = frozenset(
    {
        # African countries (primary focus of the board)
        "kenya",
        "nigeria",
        "ghana",
        "south africa",
        "egypt",
        "morocco",
        "ethiopia",
        "uganda",
        "tanzania",
        "rwanda",
        "senegal",
        "cameroon",
        "mali",
        "zambia",
        "zimbabwe",
        "botswana",
        "namibia",
        "mozambique",
        "angola",
        "ivory coast",
        "tunisia",
        "algeria",
        "libya",
        "sudan",
        "congo",
        "liberia",
        "sierra leone",
        "gambia",
        "guinea",
        "malawi",
        "drc",
        # African cities
        "nairobi",
        "mombasa",
        "kisumu",
        "lagos",
        "abuja",
        "kano",
        "ibadan",
        "accra",
        "kumasi",
        "cape town",
        "johannesburg",
        "pretoria",
        "durban",
        "cairo",
        "alexandria",
        "casablanca",
        "rabat",
        "tunis",
        "kigali",
        "kampala",
        "entebbe",
        "dar es salaam",
        "dodoma",
        "addis ababa",
        "dakar",
        "lusaka",
        "harare",
        "maputo",
        "luanda",
        "windhoek",
        "gaborone",
        "lilongwe",
        "kinshasa",
        "douala",
        "yaounde",
        "khartoum",
        "tripoli",
    }
)


def record_category_list(category: str | list[str] | None) -> list[str]:
    """Normalize a category field into a list of strings."""
    if category is None:
        return []
    if isinstance(category, list):
        return [c for c in category if c]
    return [category] if category else []


def _strip_html(html_text: str) -> str:
    """Strip HTML tags and unescape entities, returning plain text."""
    text = _HTML_TAG.sub(" ", html_text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()
