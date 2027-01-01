"""Contract tests for docs/jobs-api-contract.md (v0.4).

These run against the real database-backed API, not the removed stub.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from tests.jobs_api_support import make_job, make_run, make_source

pytestmark = pytest.mark.django_db

JOB_FIELDS = {
    "id",
    "slug",
    "page_path",
    "apply_path",
    "is_affiliate",
    "title",
    "company",
    "role_type",
    "track",
    "experience_level",
    "location_type",
    "location_detail",
    "eligibility",
    "eligibility_evidence",
    "verified",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "tags",
    "source",
    "posted_at",
    "closes_at",
    "days_remaining",
    "is_featured",
}
ENVELOPE_FIELDS = {
    "jobs",
    "page",
    "per_page",
    "total",
    "total_pages",
    "stats",
    "facets",
    "source_status",
}
TRACKS = {"core", "security", "software", "data_ai", "product", "qa"}
ELIGIBILITIES = {"africa_based", "open_worldwide", "unclear", "restricted"}
LOCATION_TYPES = {"africa_remote", "africa_onsite", "international_remote"}
SOURCE_STATUSES = {"ok", "degraded", "down"}


@pytest.fixture
def sample_data() -> dict[str, Any]:
    now = timezone.now()
    remotive = make_source("remotive", name="Remotive", is_affiliate=True)
    wwr = make_source("weworkremotely", name="We Work Remotely")
    make_run(remotive)
    make_run(wwr)
    job = make_job(
        remotive,
        title="Senior DevOps Engineer",
        company="Safaricom",
        posted_at=now - timedelta(hours=1),
        closes_at=now + timedelta(days=3),
        apply_url="https://remotive.com/jobs/1",
    )
    make_job(
        wwr,
        title="Cloud Security Engineer",
        company="SecureCo",
        track="security",
        role_type="Security",
        eligibility="open_worldwide",
        location_type="international_remote",
        posted_at=now - timedelta(hours=2),
        apply_url="https://weworkremotely.com/jobs/2",
    )
    make_job(
        remotive,
        title="Restricted SRE",
        company="LocalCo",
        eligibility="restricted",
        posted_at=now - timedelta(hours=3),
        apply_url="https://remotive.com/jobs/3",
    )
    return {"job": job, "sources": [remotive, wwr]}


@pytest.fixture(autouse=True)
def _use_sample_data(sample_data: dict[str, Any]) -> None:
    return None


def get_json(path: str) -> tuple[int, dict[str, Any], str | None]:
    response = Client().get(path)
    body: dict[str, Any] = json.loads(response.content)
    return response.status_code, body, response.get("Cache-Control")


def test_success_envelope_contract() -> None:
    status, body, cache_control = get_json("/api/jobs")

    assert status == 200
    assert set(body) == ENVELOPE_FIELDS
    assert isinstance(body["jobs"], list) and body["jobs"]
    assert isinstance(body["page"], int) and body["page"] >= 1
    assert isinstance(body["per_page"], int) and 1 <= body["per_page"] <= 50
    assert isinstance(body["total"], int) and body["total"] >= len(body["jobs"])
    assert isinstance(body["total_pages"], int)
    assert cache_control == "public, max-age=30, s-maxage=60, stale-while-revalidate=120"

    stats = body["stats"]
    assert {"open_count", "closing_this_week", "last_synced_at"} <= stats.keys()
    assert isinstance(stats["open_count"], int)
    assert isinstance(stats["closing_this_week"], int)

    facets = body["facets"]
    assert {"track", "eligibility", "location_type", "role_type"} <= facets.keys()

    assert isinstance(body["source_status"], list)
    for source in body["source_status"]:
        assert {"slug", "name", "status", "last_success_at"} <= source.keys()
        assert source["status"] in SOURCE_STATUSES


def test_job_fields_and_types_match_contract() -> None:
    _, body, _ = get_json("/api/jobs?per_page=50")

    for job in body["jobs"]:
        assert set(job) == JOB_FIELDS
        assert "description" not in job
        assert "apply_url" not in job
        assert isinstance(job["id"], int)
        assert isinstance(job["title"], str) and job["title"]
        assert isinstance(job["company"], str) and job["company"]
        assert job["track"] in TRACKS
        assert job["eligibility"] in ELIGIBILITIES
        assert job["location_type"] in LOCATION_TYPES or job["location_type"] is None
        assert job["apply_path"] == f"/job/out/{job['id']}"
        assert job["page_path"].startswith("/job/")
        assert isinstance(job["tags"], list)
        assert isinstance(job["verified"], bool)
        assert isinstance(job["is_featured"], bool)
        assert isinstance(job["is_affiliate"], bool)
        assert job["experience_level"] in {"junior", "senior", "lead", "unspecified"}
        assert job["eligibility_evidence"] is None or isinstance(job["eligibility_evidence"], str)


def test_pagination_clamps_and_empty_result_has_zero_total_pages() -> None:
    _, low, _ = get_json("/api/jobs?page=0&per_page=0")
    assert low["page"] == 1 and low["per_page"] == 1

    _, high, _ = get_json("/api/jobs?page=9999&per_page=1000")
    assert high["page"] == 200 and high["per_page"] == 50

    _, empty, _ = get_json("/api/jobs?q=this-string-matches-no-job-listing")
    assert empty["total"] == 0
    assert empty["jobs"] == []
    assert empty["total_pages"] == 0


def test_query_is_truncated_at_100_chars_not_rejected() -> None:
    status, body, _ = get_json(f"/api/jobs?q={'a' * 150}")
    assert status == 200
    assert "jobs" in body
    _, truncated, _ = get_json(f"/api/jobs?q={'a' * 100}")
    assert body["jobs"] == truncated["jobs"]
    assert body["total"] == truncated["total"]


def test_filter_does_not_change_stats_or_facets() -> None:
    _, default_body, _ = get_json("/api/jobs")
    _, filtered, _ = get_json("/api/jobs?track=security")

    for key in ("open_count", "closing_this_week"):
        assert filtered["stats"][key] == default_body["stats"][key]
    assert filtered["facets"] == default_body["facets"]
    assert filtered["total"] <= default_body["total"]

    _, restricted, _ = get_json("/api/jobs?eligibility=restricted")
    assert restricted["stats"] == default_body["stats"]
    assert restricted["facets"] == default_body["facets"]
    assert restricted["total"] == 1


def test_restricted_hidden_by_default_and_public_roles_only() -> None:
    _, body, _ = get_json("/api/jobs?per_page=50")
    assert all(job["eligibility"] != "restricted" for job in body["jobs"])
    assert all(job["role_type"] != "Uncategorised" for job in body["jobs"])


def test_invalid_parameters_return_400_with_error_message() -> None:
    bad_queries = [
        "track=not-a-track",
        "eligibility=not-an-eligibility",
        "location_type=not-a-location",
        "experience=mid",
        "posted_within=1y",
        "sort=not-a-sort",
        "page=abc",
        "per_page=1.5",
        "track=" + ",".join(["core"] * 11),
        "role_type=" + ",".join(["SRE"] * 11),
        "role_type=Uncategorised",
    ]
    for query in bad_queries:
        status, body, cache = get_json(f"/api/jobs?{query}")
        assert status == 400, query
        assert isinstance(body.get("error"), str), query
        assert cache == "no-store"


def test_relevance_without_query_falls_back_to_newest() -> None:
    status_newest, newest, _ = get_json("/api/jobs?sort=newest")
    status_rel, relevance, _ = get_json("/api/jobs?sort=relevance")

    assert status_newest == status_rel == 200
    assert [job["id"] for job in relevance["jobs"]] == [job["id"] for job in newest["jobs"]]


def test_out_redirect_contract(sample_data: dict[str, Any]) -> None:
    job = sample_data["job"]
    ok = Client().get(f"/out/{job.pk}")
    assert ok.status_code == 302
    assert ok["Location"] == "https://remotive.com/jobs/1"
    assert ok["Cache-Control"] == "no-store"

    missing = Client().get("/out/99999")
    assert missing.status_code == 404

    non_integer = Client().get("/out/https://evil.example")
    assert non_integer.status_code == 404
