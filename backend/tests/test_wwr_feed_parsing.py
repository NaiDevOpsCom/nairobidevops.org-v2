"""We Work Remotely RSS fixture parsing, model validation and date parsing tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import defusedxml.ElementTree as DefusedElementTree  # type: ignore[import-untyped]
import pytest
from pydantic import ValidationError

from apps.sources.models import NormalizedJob, RssItemRaw
from apps.sources.rss_collector import RssCollector

FIXTURES = Path(__file__).parent / "fixtures" / "weworkremotely"


def load_fixture(name: str) -> bytes:
    """Read a We Work Remotely XML fixture from disk."""
    return (FIXTURES / name).read_bytes()


# ── envelope / fixtures ──────────────────────────────────────────────────


def test_live_fixture_parses_as_wwr_feed() -> None:
    root = DefusedElementTree.fromstring(load_fixture("live.xml"))
    channel = root.find("channel")
    assert channel is not None
    items = channel.findall("item")
    assert len(items) == 3
    for item_el in items:
        title = item_el.find("title")
        assert title is not None
        assert title.text


def test_rss_item_raw_model_validates_live_item() -> None:
    root = DefusedElementTree.fromstring(load_fixture("live.xml"))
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
    root = DefusedElementTree.fromstring(load_fixture("reshaped.xml"))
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
    """The posted_at field must be tz-aware UTC (violation #5)."""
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
    result = RssCollector._parse_publication_date("Mon, 28 Dec 2026 07:00:00 -0500")
    assert result is not None
    assert result == datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    assert result.tzinfo is UTC


def test_parse_publication_date_none_returns_none() -> None:
    assert RssCollector._parse_publication_date(None) is None
    assert RssCollector._parse_publication_date("") is None


def test_parse_publication_date_invalid_returns_none() -> None:
    assert RssCollector._parse_publication_date("not-a-date") is None
