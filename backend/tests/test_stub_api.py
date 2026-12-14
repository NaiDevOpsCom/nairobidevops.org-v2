import json
from typing import Any

import pytest
from django.test import Client


def get(path: str) -> tuple[int, dict[str, Any]]:
    response = Client().get(path)
    return response.status_code, json.loads(response.content)


def test_default_listing_shape_and_visibility() -> None:
    status, body = get("/api/jobs")
    assert status == 200
    assert body["per_page"] == 20
    assert body["total"] == len(body["jobs"]) > 0
    eligibilities = {j["eligibility"] for j in body["jobs"]}
    assert "restricted" not in eligibilities  # hidden by default
    assert all(j["role_type"] != "Uncategorised" for j in body["jobs"])  # never public
    assert {"open_count", "closing_this_week", "last_synced_at"} <= body["stats"].keys()
    assert {"track", "eligibility", "location_type", "role_type"} <= body["facets"].keys()
    assert {s["slug"] for s in body["source_status"]} >= {"remotive", "weworkremotely"}
    job = body["jobs"][0]
    assert job["apply_path"].startswith("/job/out/") and job["page_path"].startswith("/job/")


def test_per_page_is_capped_at_50_not_1000() -> None:
    _, body = get("/api/jobs?per_page=1000")
    assert body["per_page"] == 50


def test_restricted_only_when_requested() -> None:
    _, body = get("/api/jobs?eligibility=restricted")
    assert body["total"] == 1 and body["jobs"][0]["eligibility"] == "restricted"


def test_filters_and_sort() -> None:
    _, body = get("/api/jobs?track=security&eligibility=open_worldwide,africa_based")
    assert [j["track"] for j in body["jobs"]] == ["security"]
    _, body = get("/api/jobs?q=kubernetes")
    assert body["total"] >= 2
    _, body = get("/api/jobs?sort=closing_soon")
    assert body["jobs"][0]["closes_at"] is not None
    _, body = get("/api/jobs?sort=salary_desc")
    assert body["jobs"][-1]["salary_min"] is None


@pytest.mark.parametrize(
    "query",
    ["track=nope", "sort=random", "page=abc", "eligibility=" + ",".join(["unclear"] * 11)],
)
def test_malformed_params_are_400(query: str) -> None:
    status, body = get(f"/api/jobs?{query}")
    assert status == 400 and "error" in body


def test_stub_failure_switches_only_in_debug(settings: Any) -> None:
    settings.DEBUG = False
    assert Client().get("/api/jobs?_stub=503").status_code == 200
    settings.DEBUG = True
    assert Client().get("/api/jobs?_stub=503").status_code == 503
    _, body = get("/api/jobs?_stub=degraded")
    assert any(s["status"] == "degraded" for s in body["source_status"])


def test_out_redirects_by_id_only() -> None:
    response = Client().get("/out/1")
    assert response.status_code == 302 and response["Location"].startswith("https://")
    assert Client().get("/out/99999").status_code == 404
    assert Client().get("/out/https://evil.example").status_code == 404
