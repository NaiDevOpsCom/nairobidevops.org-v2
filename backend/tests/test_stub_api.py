import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone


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


def test_experience_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.catalog import stub_api

    def row(jid: int, title: str, hours_ago: int = 1) -> tuple[Any, ...]:
        return (
            jid,
            title,
            "SeedCo",
            "DevOps Engineer",
            "core",
            "africa_onsite",
            "Nairobi, Kenya",
            "africa_based",
            None,
            False,
            (None, None, "USD", None),
            [],
            "Employer",
            hours_ago,
            None,
            False,
            f"https://example.com/apply/{jid}",
        )

    # The built-in seed has one senior title but no junior/lead titles.
    monkeypatch.setattr(
        stub_api,
        "_SEED",
        [*stub_api._SEED, row(98, "Junior DevOps Engineer"), row(99, "Lead DevOps Engineer")],
    )

    _, junior = get("/api/jobs?experience=junior")
    assert junior["total"] == 1 and junior["jobs"][0]["title"] == "Junior DevOps Engineer"
    _, senior = get("/api/jobs?experience=senior")
    assert senior["total"] > 0
    assert all(j["experience_level"] == "senior" for j in senior["jobs"])
    assert any(j["title"] == "Senior DevOps Engineer" for j in senior["jobs"])
    _, lead = get("/api/jobs?experience=lead")
    assert lead["total"] == 1 and lead["jobs"][0]["title"] == "Lead DevOps Engineer"

    _, unspecified = get("/api/jobs?experience=unspecified")
    assert unspecified["total"] > 0
    assert all(j["experience_level"] == "unspecified" for j in unspecified["jobs"])


def test_posted_within_filter() -> None:
    # Capture one reference time; no seed sits exactly on a window boundary, so
    # the small delay between this clock and the server's is stable.
    now = timezone.now()
    windows = {
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
    }

    bodies: dict[str, dict[str, Any]] = {}
    for label, delta in windows.items():
        _, body = get(f"/api/jobs?posted_within={label}")
        bodies[label] = body
        assert body["total"] > 0
        cutoff = now - delta
        for job in body["jobs"]:
            posted_at = datetime.fromisoformat(job["posted_at"])
            assert posted_at >= cutoff, f"{job['id']} ({job['posted_at']}) outside {label}"

    day, week, month = bodies["24h"], bodies["7d"], bodies["30d"]
    assert week["total"] > day["total"]
    assert month["total"] >= week["total"]
    _, all_jobs = get("/api/jobs")
    assert month["total"] <= all_jobs["total"]

    # At least one older seed job must be excluded from the 24h window.
    day_ids = {j["id"] for j in day["jobs"]}
    day_cutoff = now - windows["24h"]
    older_ids = [
        j["id"]
        for j in all_jobs["jobs"]
        if datetime.fromisoformat(j["posted_at"]) < day_cutoff
    ]
    assert older_ids, "expected at least one seed job older than 24h"
    assert not (set(older_ids) & day_ids), "an older job leaked into the 24h window"


def test_experience_and_posted_within_invalid_values_are_400() -> None:
    for query in (
        "experience=mid",
        "experience=junior,senior",
        "posted_within=12h",
        "posted_within=24h,7d",
    ):
        status, body = get(f"/api/jobs?{query}")
        assert status == 400 and "error" in body, query


def test_empty_single_value_params_mean_no_filter() -> None:
    _, all_jobs = get("/api/jobs")
    _, experience = get("/api/jobs?experience=")
    _, posted = get("/api/jobs?posted_within=")
    assert [j["id"] for j in experience["jobs"]] == [j["id"] for j in all_jobs["jobs"]]
    assert [j["id"] for j in posted["jobs"]] == [j["id"] for j in all_jobs["jobs"]]


def test_sort_relevance_with_and_without_q() -> None:
    status, body = get("/api/jobs?sort=relevance")
    assert status == 200
    # Without q, relevance falls back to newest (same as default).
    _, default = get("/api/jobs")
    assert [j["id"] for j in body["jobs"]] == [j["id"] for j in default["jobs"]]

    # With q, title matches outrank company/tag-only matches.
    _, body = get("/api/jobs?q=kubernetes&sort=relevance")
    ids = [j["id"] for j in body["jobs"]]
    assert ids == [1, 3, 8]  # all tag matches: newest first
    assert body["total"] >= 2
    assert any("Kubernetes" in j["title"] or "Kubernetes" in j["tags"] for j in body["jobs"])


def test_restricted_still_opt_in_with_new_filters() -> None:
    _, default = get("/api/jobs?experience=unspecified")
    assert all(j["eligibility"] != "restricted" for j in default["jobs"])
    _, restricted = get("/api/jobs?eligibility=restricted&experience=unspecified")
    assert restricted["total"] == 1 and restricted["jobs"][0]["eligibility"] == "restricted"


def test_relevance_scoring_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.catalog import stub_api

    def row(jid: int, title: str, company: str, tags: list[str], hours_ago: int) -> tuple[Any, ...]:
        return (
            jid,
            title,
            company,
            "DevOps Engineer",
            "core",
            "africa_onsite",
            "Nairobi, Kenya",
            "africa_based",
            None,
            False,
            (None, None, "USD", None),
            tags,
            "Employer",
            hours_ago,
            None,
            False,
            f"https://example.com/apply/{jid}",
        )

    monkeypatch.setattr(
        stub_api,
        "_SEED",
        [
            row(1, "Kubernetes Platform Engineer", "OldCo", [], 200),  # title match, older
            row(2, "Ops Engineer", "Kubernetes Co", [], 1),  # company match, newer
            row(3, "Ops Engineer", "NewCo", ["Kubernetes"], 1),  # tag match, newer
        ],
    )
    _, body = get("/api/jobs?q=kubernetes&sort=relevance")
    assert [j["id"] for j in body["jobs"]] == [1, 2, 3]
