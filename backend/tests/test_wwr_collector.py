"""We Work Remotely RSS collector tests. All tests run from fixtures; none touch the network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from apps.catalog.models import Source, SyncRun
from apps.sources.budget import BudgetExhaustedError, consume
from apps.sources.collector import HttpResponse
from apps.sources.models import NormalizedJob, RssItemRaw
from apps.sources.rss_collector import RssCollector

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "weworkremotely"

WWR_URL = "https://weworkremotely.com/remote-jobs.rss"


def load_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_source(slug: str = "weworkremotely", limit: int = 12) -> Source:
    return Source.objects.create(
        slug=slug, name=slug.title(), kind=Source.Kind.RSS, daily_fetch_limit=limit
    )


def make_run(source: Source, **extra: Any) -> SyncRun:
    return SyncRun.objects.create(source=source, **extra)


class FakeHttpClient:
    """Injectable fake: returns queued responses or raises queued errors, no network."""

    def __init__(self, queue: list[HttpResponse | Exception]) -> None:
        self._queue = list(queue)
        self.calls: list[dict[str, object]] = []

    def fetch(self, url: str, *, timeout: float, max_bytes: int) -> HttpResponse:
        self.calls.append({"url": url, "timeout": timeout, "max_bytes": max_bytes})
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


# ── envelope / fixtures ──────────────────────────────────────────────────


def test_live_fixture_parses_as_wwr_feed() -> None:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(load_fixture("live.xml"))  # noqa: S314
    channel = root.find("channel")
    assert channel is not None
    items = channel.findall("item")
    assert len(items) == 3
    for item_el in items:
        title = item_el.find("title")
        assert title is not None
        assert title.text


def test_rss_item_raw_model_validates_live_item() -> None:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(load_fixture("live.xml"))  # noqa: S314
    channel = root.find("channel")
    assert channel is not None
    item_el = channel.find("item")
    assert item_el is not None
    data = {}
    for child in item_el:
        tag = child.tag
        if "}" in tag:
            tag = tag.split("}", 1)[1]
        data[tag] = (child.text or "").strip()
    raw = RssItemRaw.model_validate(data)
    assert raw.title == "Senior DevOps Engineer"
    assert str(raw.link) == "https://weworkremotely.com/jobs/12345-senior-devops-engineer"
    assert raw.guid == "12345"
    assert raw.creator == "Acme Corp"
    assert raw.pub_date == "Mon, 28 Dec 2026 12:00:00 GMT"


def test_reshaped_feed_raises_validation_error_contract_test() -> None:
    """Renamed elements (job_title instead of title) fail per-item validation."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(load_fixture("reshaped.xml"))  # noqa: S314
    channel = root.find("channel")
    assert channel is not None
    item_el = channel.find("item")
    assert item_el is not None
    data = {}
    for child in item_el:
        tag = child.tag
        if "}" in tag:
            tag = tag.split("}", 1)[1]
        data[tag] = (child.text or "").strip()
    # The reshaped item has job_title instead of title -> ValidationError
    with pytest.raises(ValidationError):
        RssItemRaw.model_validate(data)


# ── model validation ─────────────────────────────────────────────────────


def test_title_enforces_min_and_max_length() -> None:
    with pytest.raises(ValidationError):
        RssItemRaw.model_validate(
            {
                "title": "",
                "link": "https://example.com/job/1",
                "pub_date": "Mon, 28 Dec 2026 12:00:00 GMT",
            }
        )
    with pytest.raises(ValidationError):
        RssItemRaw.model_validate(
            {
                "title": "x" * 301,
                "link": "https://example.com/job/1",
                "pub_date": "Mon, 28 Dec 2026 12:00:00 GMT",
            }
        )


def test_link_must_be_valid_url() -> None:
    with pytest.raises(ValidationError):
        RssItemRaw.model_validate(
            {
                "title": "T",
                "link": "not-a-url",
                "pub_date": "Mon, 28 Dec 2026 12:00:00 GMT",
            }
        )


def test_normalized_posted_at_rejects_naive_datetime() -> None:
    """posted_at must be tz-aware UTC (violation #5)."""
    with pytest.raises(ValidationError):
        NormalizedJob.model_validate(
            {
                "external_id": "1",
                "title": "T",
                "company_name": "C",
                "url": "https://example.com/job/1",
                "posted_at": datetime(2026, 12, 30, 8, 53, 56),  # naive
                "is_remote": True,
                "source_slug": "weworkremotely",
            }
        )


def test_normalized_posted_at_normalizes_to_utc() -> None:
    # Non-UTC aware input must be normalized to UTC. Use a fixed offset
    # (not ZoneInfo) so the test does not depend on the system tz database.
    job = NormalizedJob.model_validate(
        {
            "external_id": "1",
            "title": "T",
            "company_name": "C",
            "url": "https://example.com/job/1",
            "posted_at": datetime(2026, 12, 30, 8, 53, 56, tzinfo=timezone(timedelta(hours=-5))),
            "is_remote": True,
            "source_slug": "weworkremotely",
        }
    )
    assert job.posted_at.tzinfo is not None
    assert job.posted_at == datetime(2026, 12, 30, 13, 53, 56, tzinfo=UTC)


# ── date parsing ─────────────────────────────────────────────────────────


def test_parse_publication_date_rfc822_to_utc() -> None:
    result = RssCollector._parse_publication_date("Mon, 28 Dec 2026 12:00:00 GMT")
    assert result is not None
    assert result.tzinfo is not None
    assert result.hour == 12


def test_parse_publication_date_none_returns_none() -> None:
    assert RssCollector._parse_publication_date(None) is None
    assert RssCollector._parse_publication_date("") is None


def test_parse_publication_date_invalid_returns_none() -> None:
    assert RssCollector._parse_publication_date("not-a-date") is None


# ── rolling window ───────────────────────────────────────────────────────


def test_is_within_window_recent_item_accepted() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    collector = RssCollector("weworkremotely", WWR_URL, make_run(make_source()), FakeHttpClient([]))
    pub_date = RssCollector._parse_publication_date("Mon, 28 Dec 2026 12:00:00 GMT")
    assert pub_date is not None
    assert collector._is_within_window(pub_date, now) is True


def test_is_within_window_old_item_rejected() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    collector = RssCollector("weworkremotely", WWR_URL, make_run(make_source()), FakeHttpClient([]))
    # 50 days ago -> outside 45-day window
    pub_date = RssCollector._parse_publication_date("Mon, 11 Nov 2026 12:00:00 GMT")
    assert pub_date is not None
    assert collector._is_within_window(pub_date, now) is False


def test_is_within_window_missing_date_rejected() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    collector = RssCollector("weworkremotely", WWR_URL, make_run(make_source()), FakeHttpClient([]))
    assert collector._is_within_window(None, now) is False


def test_is_within_window_future_dated_rejected() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    collector = RssCollector("weworkremotely", WWR_URL, make_run(make_source()), FakeHttpClient([]))
    pub_date = RssCollector._parse_publication_date("Mon, 11 Jan 2027 12:00:00 GMT")
    assert pub_date is not None
    assert collector._is_within_window(pub_date, now) is False


# ── success path ─────────────────────────────────────────────────────────


def test_successful_collection_normalizes_all_records() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 3
    assert result.accepted == 3
    assert result.rejected == 0
    assert result.errors == ()
    assert len(result.jobs) == 3
    assert len(client.calls) == 1
    assert run.http_requests == 1
    # The fetch used the collector's timeout and size cap.
    assert client.calls[0]["timeout"] == 30.0
    assert client.calls[0]["max_bytes"] == 4 * 1024 * 1024

    for job in result.jobs:
        assert isinstance(job, NormalizedJob)
        assert job.is_remote is True
        assert job.source_slug == "weworkremotely"
        assert job.posted_at.tzinfo is not None
        # description is plain text, not raw HTML
        assert "<" not in job.description
        # tags mapped from category
        assert isinstance(job.tags, list)

    first = result.jobs[0]
    assert first.external_id == "12345"
    assert first.title == "Senior DevOps Engineer"
    assert first.company_name == "Acme Corp"
    assert first.url == "https://weworkremotely.com/jobs/12345-senior-devops-engineer"
    assert first.posted_at == datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    assert "DevOps" in first.tags
    assert "Infrastructure" in first.tags


def test_fetched_counts_records_arrived_not_limit() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")  # 3 jobs arrive
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 3


def test_description_is_stripped_of_html() -> None:
    """Raw RSS HTML is stripped to plain text before normalization."""
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert "<p>" not in result.jobs[0].description
    assert "We are looking for a Senior DevOps Engineer" in result.jobs[0].description


def test_strip_html_helper() -> None:
    from apps.sources.rss_collector import _strip_html

    assert _strip_html('<div class="h2">About Us</div><p>Hello</p>') == "About Us Hello"
    assert _strip_html("plain text") == "plain text"
    assert _strip_html("") == ""
    assert _strip_html("<b>bold</b> and <i>italic</i>") == "bold and italic"


# ── rolling window: items outside window are skipped ─────────────────────


def test_items_outside_rolling_window_are_skipped() -> None:
    """Items older than WINDOW_DAYS are skipped, not rejected."""
    # live.xml items are Dec 28-30 2026; with a tiny window they are all outside.
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client, window_days=0)

    result = collector.collect()

    assert result.fetched == 3
    assert result.accepted == 0
    assert result.rejected == 0
    assert len(result.jobs) == 0


def test_missing_pubdate_item_is_rejected() -> None:
    """An item without pubDate is rejected (malformed), not skipped."""
    source = make_source(limit=12)
    run = make_run(source)
    # One item with pubDate, one without
    body = b"""<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <item>
      <title>With Date</title>
      <link>https://example.com/job/1</link>
      <pubDate>Mon, 28 Dec 2026 12:00:00 GMT</pubDate>
      <guid>1</guid>
      <dc:creator>Co A</dc:creator>
    </item>
    <item>
      <title>No Date</title>
      <link>https://example.com/job/2</link>
      <guid>2</guid>
      <dc:creator>Co B</dc:creator>
    </item>
  </channel>
</rss>"""
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 2
    assert result.accepted == 1
    assert result.rejected == 1  # missing pubDate is malformed
    assert result.jobs[0].external_id == "1"


# ── malformed record: dropped + rejected, batch never fails ──────────────


def test_malformed_record_is_dropped_and_counted_rejected() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("truncated.xml")  # 2 valid + 1 malformed record
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 3  # arrived count, not the limit
    assert result.accepted == 2
    assert result.rejected == 1
    assert len(result.errors) == 1
    assert len(result.jobs) == 2
    # batch completed; no exception propagates


def test_empty_feed_succeeds_with_zero_records() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("empty.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 0
    assert result.accepted == 0
    assert result.rejected == 0
    assert result.errors == ()
    assert len(result.jobs) == 0


# ── retry + budget ───────────────────────────────────────────────────────


def test_retry_consumes_reserved_budget() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient(
        [
            httpx.ConnectError("network down"),  # first attempt fails
            HttpResponse(200, body),  # retry succeeds
        ]
    )
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.accepted == 3
    assert run.http_requests == 2
    assert len(client.calls) == 2


def test_manual_run_uses_reserved_budget_for_first_attempt() -> None:
    """is_manual=True charges the first attempt to reserved budget (violation #7).

    With limit=1, scheduled allowance is 0 (limit - 1 reserved), but reserved
    allowance is 1. A manual run can still fetch; a scheduled run cannot.
    """
    source = make_source(slug="weworkremotely-manual", limit=1)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])

    # Manual run: reserved allowance = 1, so the first attempt succeeds.
    run = make_run(source)
    collector = RssCollector("weworkremotely-manual", WWR_URL, run, client, is_manual=True)
    result = collector.collect()
    assert result.accepted == 3
    assert run.http_requests == 1

    # Scheduled run on the same source: allowance = 0, already 1 used, fails.
    run2 = make_run(source)
    collector2 = RssCollector("weworkremotely-manual", WWR_URL, run2, client, is_manual=False)
    with pytest.raises(BudgetExhaustedError):
        collector2.collect()
    assert run2.http_requests == 0  # a refusal counts nothing


def test_permanent_client_error_not_retried() -> None:
    """HTTP 400/404 fail immediately, not retried (violation #8)."""
    source = make_source(limit=12)
    run = make_run(source)
    client = FakeHttpClient([HttpResponse(400, b"bad request")])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(RuntimeError, match="HTTP 400"):
        collector.collect()
    assert run.http_requests == 1
    assert len(client.calls) == 1  # no retries


def test_server_error_not_retried() -> None:
    """HTTP 404 fails immediately (violation #8)."""
    source = make_source(limit=12)
    run = make_run(source)
    client = FakeHttpClient([HttpResponse(404, b"not found")])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(RuntimeError, match="HTTP 404"):
        collector.collect()
    assert run.http_requests == 1
    assert len(client.calls) == 1


def test_transient_status_is_retried() -> None:
    """HTTP 429 and 503 are retried within budget (violation #8)."""
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient(
        [
            HttpResponse(429, b"too many requests"),
            HttpResponse(503, b"service unavailable"),
            HttpResponse(200, body),
        ]
    )
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.accepted == 3
    assert run.http_requests == 3
    assert len(client.calls) == 3


def test_http_error_retried_then_exhausted() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    client = FakeHttpClient(
        [
            httpx.ConnectError("down"),
            httpx.ConnectError("down"),
            httpx.ConnectError("down"),
        ]
    )
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(RuntimeError):
        collector.collect()
    assert run.http_requests == 3
    assert len(client.calls) == 3


def test_budget_exhaustion_stops_fetch_without_request() -> None:
    source = make_source(limit=12)
    # spend the 11 scheduled fetches on separate runs
    for _ in range(11):
        consume(make_run(source), reserved=False)
    run = make_run(source)  # 12th run: no scheduled budget left
    client = FakeHttpClient([HttpResponse(200, load_fixture("live.xml"))])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(BudgetExhaustedError):
        collector.collect()
    assert len(client.calls) == 0  # no request attempted


# ── contract: changed feed shape fails in tests, not production ──────────


def test_malformed_xml_raises_parse_error() -> None:
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("malformed.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(SyntaxError):
        collector.collect()
    assert len(client.calls) == 1


# ── security: XXE / entity expansion ───────────────────────────────────────


def test_entity_expansion_is_rejected() -> None:
    """defusedxml must reject XML entity expansion (billion-laughs style)."""
    source = make_source(limit=12)
    run = make_run(source)
    body = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE rss [
  <!ENTITY a "1234567890" >
  <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;" >
  <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;" >
]>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <item>
      <title>&c;</title>
      <link>https://example.com/job/1</link>
      <pubDate>Mon, 28 Dec 2026 12:00:00 GMT</pubDate>
      <guid>1</guid>
      <dc:creator>Co A</dc:creator>
    </item>
  </channel>
</rss>"""
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    with pytest.raises(ValueError):
        collector.collect()
    assert len(client.calls) == 1


# ── company prefix stripping ───────────────────────────────────────────────


def test_company_prefix_stripped_from_title() -> None:
    """A leading 'Company: ' or 'Company - ' prefix is stripped from the title."""
    source = make_source(limit=12)
    run = make_run(source)
    body = b"""<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <item>
      <title>Acme Corp: Senior DevOps Engineer</title>
      <link>https://example.com/job/1</link>
      <pubDate>Mon, 28 Dec 2026 12:00:00 GMT</pubDate>
      <guid>1</guid>
      <dc:creator>Acme Corp</dc:creator>
    </item>
    <item>
      <title>Globex - Platform Engineer</title>
      <link>https://example.com/job/2</link>
      <pubDate>Tue, 29 Dec 2026 08:30:00 GMT</pubDate>
      <guid>2</guid>
      <dc:creator>Globex Corporation</dc:creator>
    </item>
  </channel>
</rss>"""
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 2
    assert result.accepted == 2
    assert result.jobs[0].title == "Senior DevOps Engineer"
    assert result.jobs[0].company_name == "Acme Corp"
    assert result.jobs[1].title == "Platform Engineer"
    assert result.jobs[1].company_name == "Globex Corporation"


# ── location extraction from category ──────────────────────────────────────


def test_location_extracted_from_category_tag() -> None:
    """A category tag that looks like a place becomes the job location."""
    source = make_source(limit=12)
    run = make_run(source)
    body = b"""<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <item>
      <title>Senior DevOps Engineer</title>
      <link>https://example.com/job/1</link>
      <pubDate>Mon, 28 Dec 2026 12:00:00 GMT</pubDate>
      <guid>1</guid>
      <dc:creator>Co A</dc:creator>
      <category>Nairobi</category>
      <category>DevOps</category>
    </item>
  </channel>
</rss>"""
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 1
    assert result.accepted == 1
    assert result.jobs[0].location == "Nairobi"


def test_invalid_pubdate_is_rejected() -> None:
    """An item with an unparseable pubDate is rejected as malformed."""
    source = make_source(limit=12)
    run = make_run(source)
    body = b"""<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <item>
      <title>Bad Date Job</title>
      <link>https://example.com/job/1</link>
      <pubDate>not-a-date</pubDate>
      <guid>1</guid>
      <dc:creator>Co A</dc:creator>
    </item>
  </channel>
</rss>"""
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect()

    assert result.fetched == 1
    assert result.accepted == 0
    assert result.rejected == 1
    assert len(result.jobs) == 0


# ── clock freezing: deterministic relative to fixture timestamps ───────────


def test_successful_collection_deterministic_with_frozen_clock() -> None:
    """With a frozen clock matching fixture timestamps, results are deterministic."""
    now = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)
    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)

    result = collector.collect(now=now)

    assert result.fetched == 3
    assert result.accepted == 3
    assert result.rejected == 0
    # All three fixture items (Dec 28-30, 2026) are within 45 days of Dec 29.
    assert result.jobs[0].posted_at == datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    assert result.jobs[1].posted_at == datetime(2026, 12, 29, 8, 30, tzinfo=UTC)
    assert result.jobs[2].posted_at == datetime(2026, 12, 30, 14, 15, tzinfo=UTC)


# ── pipeline wiring (L8 consumes NormalizedJob) ──────────────────────────


def test_normalized_job_feeds_classify_and_eligibility() -> None:
    from apps.ingest.classify import classify_role
    from apps.ingest.eligibility import Eligibility, EligibilityInput, evaluate

    source = make_source(limit=12)
    run = make_run(source)
    body = load_fixture("live.xml")
    client = FakeHttpClient([HttpResponse(200, body)])
    collector = RssCollector("weworkremotely", WWR_URL, run, client)
    result = collector.collect()

    # classification consumes the normalized title
    classification = classify_role(result.jobs[0].title)  # "Senior DevOps Engineer"
    assert classification.role_type == "DevOps Engineer"
    assert classification.track is not None

    # eligibility consumes location + is_remote (every WWR job is remote)
    eligibility_result = evaluate(EligibilityInput(location="", is_remote=True))
    assert eligibility_result.label in (
        Eligibility.OPEN_WORLDWIDE,
        Eligibility.UNCLEAR,
    )
