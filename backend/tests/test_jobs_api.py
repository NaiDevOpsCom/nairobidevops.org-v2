"""Database-backed behaviour, security and query tests for the jobs API (#542)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.db.utils import DatabaseError
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.catalog.models import Posting, Source
from tests.jobs_api_support import make_job, make_run, make_source

pytestmark = pytest.mark.django_db


@pytest.fixture
def dataset() -> dict[str, Any]:
    now = timezone.now()
    remotive = make_source("remotive", name="Remotive", is_affiliate=True)
    wwr = make_source("weworkremotely", name="We Work Remotely")
    make_run(remotive, started_at=now - timedelta(minutes=5), finished_at=now)
    make_run(wwr, started_at=now - timedelta(minutes=5), finished_at=now)
    core = make_job(
        remotive,
        title="Senior Platform Engineer",
        company="Alpha",
        track="core",
        role_type="SRE",
        experience_level="senior",
        location_type="africa_remote",
        eligibility="africa_based",
        posted_at=now - timedelta(hours=1),
        closes_at=now + timedelta(days=2),
        salary_min=5000,
        salary_max=7000,
        description="Build xylophone systems",
        tags=["hidden-tag"],
        apply_url="https://remotive.com/apply/core",
    )
    data = make_job(
        wwr,
        title="Junior Data Engineer",
        company="Beta",
        track="data_ai",
        role_type="Data Engineer",
        experience_level="junior",
        location_type="international_remote",
        eligibility="open_worldwide",
        posted_at=now - timedelta(days=2),
        closes_at=now + timedelta(days=20),
        salary_min=1000,
        salary_max=2000,
        description="Python role",
        apply_url="https://weworkremotely.com/apply/data",
    )
    security = make_job(
        remotive,
        title="Lead Security Engineer",
        company="Gamma",
        track="security",
        role_type="Security",
        experience_level="lead",
        location_type="africa_onsite",
        eligibility="unclear",
        posted_at=now - timedelta(days=10),
        closes_at=None,
        salary_min=3000,
        salary_max=None,
        description="Security role",
        apply_url="https://remotive.com/apply/security",
    )
    restricted = make_job(
        remotive,
        title="Senior Restricted Role",
        company="Delta",
        track="core",
        role_type="SRE",
        experience_level="senior",
        location_type="international_remote",
        eligibility="restricted",
        posted_at=now - timedelta(hours=3),
        closes_at=now + timedelta(days=1),
    )
    hidden = [
        make_job(remotive, title="Sales Role", company="Hidden", role_type="Uncategorised"),
        make_job(remotive, title="Expired Role", company="Old", status="expired"),
        make_job(remotive, title="Pending Role", company="Queue", status="pending_review"),
        make_job(remotive, title="Orphan Role", company="NoPosting", with_posting=False),
    ]
    return {
        "now": now,
        "remotive": remotive,
        "wwr": wwr,
        "core": core,
        "data": data,
        "security": security,
        "restricted": restricted,
        "hidden": hidden,
    }


def get_json(client: Client, path: str) -> tuple[int, dict[str, Any], str | None]:
    response = client.get(path)
    return response.status_code, json.loads(response.content), response.get("Cache-Control")


def test_empty_database_returns_valid_zero_payload() -> None:
    status, body, cache = get_json(Client(), "/api/jobs")
    assert status == 200
    assert body["jobs"] == []
    assert body["total"] == 0 and body["total_pages"] == 0
    assert body["stats"] == {
        "open_count": 0,
        "closing_this_week": 0,
        "last_synced_at": None,
    }
    assert body["facets"] == {
        "track": {},
        "eligibility": {},
        "location_type": {},
        "role_type": {},
    }
    assert body["source_status"] == []
    assert cache is not None and cache.startswith("public")


def test_filters_combine_and_exclude_non_public_jobs(dataset: dict[str, Any]) -> None:
    client = Client()
    cases = {
        "": {"core", "data", "security"},
        "track=core": {"core"},
        "track=core,data_ai": {"core", "data"},
        "role_type=SRE": {"core"},
        "role_type=Uncategorised": set(),
        "location_type=africa_onsite": {"security"},
        "eligibility=restricted": {"restricted"},
        "experience=junior": {"data"},
        "posted_within=24h": {"core"},
        "track=core&experience=senior&posted_within=7d": {"core"},
        "track=security&eligibility=africa_based": set(),
    }
    expected_ids = {name: dataset[name].pk for name in ("core", "data", "security", "restricted")}
    for query, expected in cases.items():
        status, body, _ = get_json(client, f"/api/jobs?{query}")
        assert status == 200, query
        ids = {job["id"] for job in body["jobs"]}
        assert ids == {expected_ids[name] for name in expected}, query


def test_sorts_are_deterministic(dataset: dict[str, Any]) -> None:
    client = Client()
    _, newest, _ = get_json(client, "/api/jobs?sort=newest")
    assert [j["id"] for j in newest["jobs"]] == [
        dataset["core"].pk,
        dataset["data"].pk,
        dataset["security"].pk,
    ]

    _, closing, _ = get_json(client, "/api/jobs?sort=closing_soon")
    assert [j["id"] for j in closing["jobs"]] == [
        dataset["core"].pk,
        dataset["data"].pk,
        dataset["security"].pk,
    ]

    _, salary, _ = get_json(client, "/api/jobs?sort=salary_desc")
    assert [j["id"] for j in salary["jobs"]] == [
        dataset["core"].pk,
        dataset["security"].pk,
        dataset["data"].pk,
    ]


@pytest.mark.django_db(transaction=True)  # InnoDB FULLTEXT only sees committed rows
def test_search_uses_fulltext_description_and_restricted_short_fallback(
    dataset: dict[str, Any],
) -> None:
    now = dataset["now"]
    client = Client()

    _, xylophone, _ = get_json(client, "/api/jobs?q=xylophone")
    assert [j["id"] for j in xylophone["jobs"]] == [dataset["core"].pk]

    tag_only = make_job(
        dataset["remotive"],
        title="Operations Role",
        company="TagCo",
        posted_at=now,
        tags=["zebra"],
        description="Nothing matching here",
    )
    _, tags, _ = get_json(client, "/api/jobs?q=zebra")
    assert tag_only.pk not in {j["id"] for j in tags["jobs"]}

    title_match = make_job(
        dataset["remotive"],
        title="Kubernetes Platform Engineer",
        company="TitleCo",
        posted_at=now - timedelta(hours=2),
        description="Short",
    )
    description_match = make_job(
        dataset["remotive"],
        title="Operations Engineer",
        company="DescCo",
        posted_at=now,
        description="Kubernetes is used here",
    )
    _, relevance, _ = get_json(client, "/api/jobs?q=kubernetes&sort=relevance")
    ids = [j["id"] for j in relevance["jobs"]]
    assert title_match.pk in ids and description_match.pk in ids
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, MATCH(title, company_name, description) "
            "AGAINST (%s IN NATURAL LANGUAGE MODE) "
            "FROM catalog_job WHERE id IN (%s, %s)",
            ["kubernetes", title_match.pk, description_match.pk],
        )
        scores = dict(cursor.fetchall())
    assert [scores[job_id] for job_id in ids] == sorted(scores.values(), reverse=True)

    go_job = make_job(
        dataset["remotive"],
        title="Go Engineer",
        company="ShortCo",
        posted_at=now,
        description="No mention in searchable fields",
    )
    description_only = make_job(
        dataset["remotive"],
        title="Platform Role",
        company="OtherCo",
        posted_at=now,
        description="We go places",
    )
    _, short, _ = get_json(client, "/api/jobs?q=go")
    short_ids = {j["id"] for j in short["jobs"]}
    assert go_job.pk in short_ids
    assert description_only.pk not in short_ids


def test_sql_injection_shaped_search_is_data_not_sql(dataset: dict[str, Any]) -> None:
    status, body, _ = get_json(Client(), "/api/jobs?q=%27%20OR%201%3D1%20--")
    assert status == 200
    assert body["jobs"] == []
    assert body["total"] == 0


def test_pagination_is_bounded_and_counts_match(dataset: dict[str, Any]) -> None:
    client = Client()
    _, first, _ = get_json(client, "/api/jobs?per_page=2")
    assert len(first["jobs"]) == 2
    assert first["total"] == 3 and first["total_pages"] == 2

    _, second, _ = get_json(client, "/api/jobs?per_page=2&page=2")
    assert len(second["jobs"]) == 1
    assert {j["id"] for j in first["jobs"]}.isdisjoint(j["id"] for j in second["jobs"])

    _, capped, _ = get_json(client, "/api/jobs?per_page=1000&page=9999")
    assert capped["per_page"] == 50 and capped["page"] == 200
    assert capped["jobs"] == [] and capped["total"] == 3


def test_statistics_and_facets_use_the_default_public_universe(
    dataset: dict[str, Any],
) -> None:
    _, body, _ = get_json(Client(), "/api/jobs")
    assert body["stats"]["open_count"] == 3
    assert body["stats"]["closing_this_week"] == 1
    assert body["stats"]["last_synced_at"] is not None
    assert body["facets"] == {
        "track": {"core": 1, "data_ai": 1, "security": 1},
        "eligibility": {"africa_based": 1, "open_worldwide": 1, "unclear": 1},
        "location_type": {
            "africa_onsite": 1,
            "africa_remote": 1,
            "international_remote": 1,
        },
        "role_type": {"Data Engineer": 1, "SRE": 1, "Security": 1},
    }


def test_stats_endpoint_matches_embedded_stats(dataset: dict[str, Any]) -> None:
    client = Client()
    status, stats_body, cache = get_json(client, "/api/stats")
    _, listing, _ = get_json(client, "/api/jobs?track=security")
    assert status == 200
    assert stats_body == {"stats": listing["stats"], "facets": listing["facets"]}
    assert cache == "public, max-age=60, s-maxage=300"
    assert "jobs" not in stats_body and "source_status" not in stats_body


def test_source_status_is_derived_from_runs_without_leaking_errors(
    dataset: dict[str, Any],
) -> None:
    now = timezone.now()

    stale = make_source("stale", name="Stale", freshness_limit_hours=24)
    make_run(
        stale,
        started_at=now - timedelta(hours=49),
        finished_at=now - timedelta(hours=48),
    )
    degraded = make_source("degraded", name="Degraded")
    make_run(degraded)
    make_run(degraded, status="partial", complete=False, started_at=now, finished_at=now)
    down = make_source("down", name="Down")
    make_run(down, started_at=now - timedelta(hours=2), finished_at=now - timedelta(hours=2))
    failure = make_run(down, status="failed", complete=False, started_at=now, finished_at=now)
    failure.error = "secret token https://internal.example"
    failure.save(update_fields=["error"])
    make_source("disabled", enabled=False)
    make_source("employer", kind=Source.Kind.EMPLOYER)
    make_source("new-source", name="New")

    _, body, _ = get_json(Client(), "/api/jobs")
    by_slug = {row["slug"]: row for row in body["source_status"]}

    assert set(by_slug) == {"remotive", "weworkremotely", "stale", "degraded", "down", "new-source"}
    assert by_slug["remotive"]["status"] == "ok"
    assert by_slug["weworkremotely"]["status"] == "ok"
    assert by_slug["stale"]["status"] == "degraded"
    assert by_slug["degraded"]["status"] == "degraded"
    assert by_slug["down"]["status"] == "down"
    assert by_slug["new-source"]["status"] == "degraded"
    for row in body["source_status"]:
        assert set(row) == {"slug", "name", "status", "last_success_at"}
        assert "secret" not in json.dumps(row)
        assert "error" not in row


def test_only_enabled_non_employer_sources_are_public(dataset: dict[str, Any]) -> None:
    make_source("private", enabled=False)
    make_source("employer", kind=Source.Kind.EMPLOYER)
    _, body, _ = get_json(Client(), "/api/jobs")
    slugs = {row["slug"] for row in body["source_status"]}
    assert "private" not in slugs and "employer" not in slugs


def test_affiliate_flag_comes_from_primary_posting_source(dataset: dict[str, Any]) -> None:
    _, body, _ = get_json(Client(), "/api/jobs?per_page=50")
    by_id = {j["id"]: j for j in body["jobs"]}
    assert by_id[dataset["core"].pk]["is_affiliate"] is True
    assert by_id[dataset["core"].pk]["source"] == "Remotive"
    assert by_id[dataset["data"].pk]["is_affiliate"] is False
    assert by_id[dataset["data"].pk]["source"] == "We Work Remotely"


@pytest.mark.django_db(transaction=True)
def test_cache_hit_avoids_database_and_job_change_invalidates(
    dataset: dict[str, Any],
) -> None:
    client = Client()
    _, first, _ = get_json(client, "/api/jobs")
    with CaptureQueriesContext(connection) as queries:
        _, second, _ = get_json(client, "/api/jobs")
    assert len(queries) == 0
    assert first == second

    make_job(
        dataset["remotive"],
        title="Brand New Role",
        company="FreshCo",
        posted_at=timezone.now(),
    )
    _, after, _ = get_json(client, "/api/jobs")
    assert after["total"] == first["total"] + 1


@pytest.mark.django_db(transaction=True)
def test_sync_run_change_invalidates_stats_cache(dataset: dict[str, Any]) -> None:
    client = Client()
    _, before, _ = get_json(client, "/api/stats")
    make_run(
        dataset["remotive"],
        started_at=timezone.now(),
        finished_at=timezone.now() + timedelta(seconds=5),
    )
    _, after, _ = get_json(client, "/api/stats")
    assert after["stats"]["last_synced_at"] != before["stats"]["last_synced_at"]


def test_listing_query_budget_and_limit_are_bounded(dataset: dict[str, Any]) -> None:
    for index in range(30):
        make_job(
            dataset["remotive"],
            title=f"Role {index}",
            company=f"Company {index}",
            posted_at=timezone.now() - timedelta(minutes=index),
        )
    with CaptureQueriesContext(connection) as queries:
        _, body, _ = get_json(Client(), "/api/jobs?per_page=20")
    sql = [query["sql"] for query in queries]
    assert body["per_page"] == 20
    assert len(queries) <= 8, "\n".join(sql)
    job_selects = [
        statement
        for statement in sql
        if "FROM `catalog_job`" in statement and "COUNT(" not in statement
    ]
    assert any("LIMIT 20" in statement for statement in job_selects)
    assert all("`description`" not in statement.split("FROM")[0] for statement in job_selects)


def test_database_failure_is_generic_503(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise DatabaseError("secret database host and SQL")

    monkeypatch.setattr("apps.catalog.api_views.build_listing", fail)
    response = Client().get("/api/jobs")
    assert response.status_code == 503
    assert json.loads(response.content) == {"error": "Service unavailable"}
    assert b"secret" not in response.content
    assert response["Cache-Control"] == "no-store"


def test_stats_database_failure_is_generic_503(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise DatabaseError("secret database host and SQL")

    monkeypatch.setattr("apps.catalog.api_views.build_stats_and_facets", fail)
    response = Client().get("/api/stats")
    assert response.status_code == 503
    assert json.loads(response.content) == {"error": "Service unavailable"}
    assert b"secret" not in response.content
    assert response["Cache-Control"] == "no-store"


def test_only_get_is_allowed(dataset: dict[str, Any]) -> None:
    assert Client().post("/api/jobs").status_code == 405
    assert Client().post("/api/stats").status_code == 405
    assert Client().post(f"/out/{dataset['core'].pk}").status_code == 405


def test_out_redirect_refuses_blocked_broken_and_non_http_urls() -> None:
    source = make_source("remotive")
    blocked = make_job(source, apply_url="https://example.com/blocked", apply_url_status="blocked")
    broken = make_job(source, apply_url="https://example.com/broken", apply_url_status="broken")
    javascript = make_job(source, apply_url="javascript:alert(1)", apply_url_status="ok")
    client = Client()
    for url in (
        f"/out/{blocked.pk}",
        f"/out/{broken.pk}",
        f"/out/{javascript.pk}",
        "/out/99999",
    ):
        response = client.get(url)
        assert response.status_code == 404
        assert response["Cache-Control"] == "no-store"


def test_out_redirect_prefers_active_posting_and_allows_unchecked() -> None:
    now = timezone.now()
    source = make_source("remotive")
    job = make_job(
        source,
        apply_url="https://example.com/gone",
        apply_url_status="ok",
        first_seen_at=now - timedelta(days=2),
        gone_at=now - timedelta(days=1),
    )
    Posting.objects.create(
        job=job,
        source=source,
        external_id="second",
        apply_url="https://example.com/active",
        apply_url_status=Posting.ApplyUrlStatus.UNCHECKED,
        first_seen_at=now,
    )
    response = Client().get(f"/out/{job.pk}")
    assert response.status_code == 302
    assert response["Location"] == "https://example.com/active"
    assert response["Cache-Control"] == "no-store"
