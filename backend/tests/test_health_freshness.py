"""``/health/freshness``: data age per source, outbox backlog, disk warnings."""

import json
import os
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.db import DatabaseError, InterfaceError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog import freshness, views
from apps.catalog.models import Source, SyncRun
from apps.common import diskusage
from apps.notify.models import EmailOutbox

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def plenty_of_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own disk out of the results."""
    monkeypatch.setattr(freshness, "disk_warnings", list)


def make_source(slug: str = "remotive", limit: int = 9, **extra: Any) -> Source:
    extra.setdefault("kind", Source.Kind.API_JSON)
    extra.setdefault("created_at", timezone.now() - timedelta(days=30))
    return Source.objects.create(slug=slug, name=slug.title(), freshness_limit_hours=limit, **extra)


def make_run(source: Source, hours_ago: float, **extra: Any) -> SyncRun:
    finished = timezone.now() - timedelta(hours=hours_ago)
    extra.setdefault("status", SyncRun.Status.SUCCESS)
    extra.setdefault("complete", True)
    return SyncRun.objects.create(
        source=source, started_at=finished - timedelta(minutes=2), finished_at=finished, **extra
    )


def make_email(status: str, hours_ago: float = 0, key: str = "") -> EmailOutbox:
    return EmailOutbox.objects.create(
        idempotency_key=key or f"submission_confirm:{EmailOutbox.objects.count() + 1}",
        kind=EmailOutbox.Kind.SUBMISSION_CONFIRM,
        to_email="employer@example.com",
        subject="Confirm your job post",
        body_text="Secret confirmation link",
        status=status,
        last_error="SMTP 550 mailbox unavailable",
        created_at=timezone.now() - timedelta(hours=hours_ago),
    )


def get() -> tuple[int, dict[str, Any], Any]:
    response = Client().get("/health/freshness")
    return response.status_code, json.loads(response.content), response


# --- the four cases named in the issue ------------------------------------------------


def test_fresh_sources_answer_200() -> None:
    make_run(make_source("remotive", limit=9), hours_ago=3)
    make_run(make_source("weworkremotely", limit=7), hours_ago=6.5)
    status, body, response = get()
    assert status == 200
    assert body["status"] == "ok"
    assert body["problems"] == []
    assert body["sources"] == [
        {"source": "remotive", "hours_since_complete_run": 3.0, "limit_hours": 9, "fresh": True},
        {
            "source": "weworkremotely",
            "hours_since_complete_run": 6.5,
            "limit_hours": 7,
            "fresh": True,
        },
    ]
    assert body["outbox"] == {"pending": 0, "failed": 0, "dead": 0, "oldest_pending_hours": None}
    assert response["Cache-Control"] == "no-store"


def test_a_source_past_its_limit_answers_503() -> None:
    make_run(make_source("remotive", limit=9), hours_ago=3)
    make_run(make_source("weworkremotely", limit=7), hours_ago=7.5)
    status, body, response = get()
    assert status == 503
    assert body["status"] == "stale"
    assert body["problems"] == ["source_stale"]
    assert [(s["source"], s["fresh"]) for s in body["sources"]] == [
        ("remotive", True),
        ("weworkremotely", False),
    ]
    assert response["Cache-Control"] == "no-store"


def test_a_dead_outbox_row_answers_503() -> None:
    make_run(make_source(), hours_ago=1)
    make_email(EmailOutbox.Status.DEAD)
    status, body, _ = get()
    assert status == 503
    assert body["problems"] == ["outbox_dead"]
    assert body["outbox"]["dead"] == 1


def test_no_data_yet_answers_200() -> None:
    status, body, _ = get()
    assert status == 200
    assert body == {
        "status": "ok",
        "problems": [],
        "sources": [],
        "outbox": {"pending": 0, "failed": 0, "dead": 0, "oldest_pending_hours": None},
        "warnings": [],
    }


# --- sources ---------------------------------------------------------------------


def test_a_new_source_with_no_run_gets_one_limit_of_grace() -> None:
    make_source("fresh-source", limit=7, created_at=timezone.now() - timedelta(hours=2))
    status, body, _ = get()
    assert status == 200
    assert body["sources"] == [
        {
            "source": "fresh-source",
            "hours_since_complete_run": None,
            "limit_hours": 7,
            "fresh": True,
        }
    ]


def test_a_source_that_never_completed_a_run_goes_stale_after_its_limit() -> None:
    make_source("never-ran", limit=7, created_at=timezone.now() - timedelta(hours=8))
    status, body, _ = get()
    assert status == 503
    assert body["sources"][0]["hours_since_complete_run"] is None
    assert body["sources"][0]["fresh"] is False


@pytest.mark.parametrize(
    "newer_run",
    [
        {"status": SyncRun.Status.FAILED, "complete": False},
        {"status": SyncRun.Status.PARTIAL, "complete": False},
        {"status": SyncRun.Status.SKIPPED_BUDGET, "complete": False},
        {"status": SyncRun.Status.SUCCESS, "complete": False},  # an anomaly was raised
    ],
)
def test_only_a_complete_successful_run_counts(newer_run: dict[str, Any]) -> None:
    source = make_source(limit=9)
    make_run(source, hours_ago=20)  # the last good one
    make_run(source, hours_ago=1, **newer_run)
    status, body, _ = get()
    assert status == 503
    assert body["sources"][0]["hours_since_complete_run"] == 20.0


def test_an_unfinished_run_does_not_count() -> None:
    source = make_source(limit=9)
    make_run(source, hours_ago=20)
    SyncRun.objects.create(source=source, status=SyncRun.Status.SUCCESS, complete=True)
    assert get()[1]["sources"][0]["hours_since_complete_run"] == 20.0


def test_the_newest_complete_run_is_the_one_measured() -> None:
    source = make_source(limit=9)
    for hours_ago in (30, 2, 12):
        make_run(source, hours_ago=hours_ago)
    assert get()[1]["sources"][0]["hours_since_complete_run"] == 2.0


def test_the_limit_itself_is_still_fresh() -> None:
    now = timezone.now()
    source = make_source(limit=7)
    SyncRun.objects.create(
        source=source,
        status=SyncRun.Status.SUCCESS,
        complete=True,
        finished_at=now - timedelta(hours=7),
    )
    assert freshness.source_freshness(now)[0]["fresh"] is True
    # One minute over still rounds to 7.0 hours, but it is past the limit.
    late = freshness.source_freshness(now + timedelta(minutes=1))[0]
    assert (late["hours_since_complete_run"], late["fresh"]) == (7.0, False)


def test_disabled_and_employer_sources_are_left_out() -> None:
    make_run(make_source("remotive"), hours_ago=1)
    make_source("paused", enabled=False)  # no runs: would be stale if counted
    make_source("employer", kind=Source.Kind.EMPLOYER)  # never synced
    status, body, _ = get()
    assert status == 200
    assert [s["source"] for s in body["sources"]] == ["remotive"]


# --- outbox ----------------------------------------------------------------------


def test_outbox_counts_and_oldest_pending_age() -> None:
    make_run(make_source(), hours_ago=1)
    make_email(EmailOutbox.Status.PENDING, hours_ago=1)
    make_email(EmailOutbox.Status.PENDING, hours_ago=5.5)
    make_email(EmailOutbox.Status.FAILED, hours_ago=30)
    make_email(EmailOutbox.Status.SENT, hours_ago=90)
    status, body, _ = get()
    assert status == 200  # pending and failed rows are a backlog, not an outage
    assert body["outbox"] == {"pending": 2, "failed": 1, "dead": 0, "oldest_pending_hours": 5.5}


def test_both_problems_are_reported_together() -> None:
    make_run(make_source(limit=7), hours_ago=10)
    make_email(EmailOutbox.Status.DEAD)
    status, body, _ = get()
    assert status == 503
    assert body["problems"] == ["source_stale", "outbox_dead"]


# --- what the endpoint must not reveal -------------------------------------------------


def test_response_holds_no_ids_secrets_or_personal_data() -> None:
    source = make_source()
    run = make_run(source, hours_ago=10, error="Traceback: token=abc123")
    email = make_email(EmailOutbox.Status.DEAD)
    status, body, response = get()
    assert status == 503
    text = response.content.decode()
    for leaked in (
        run.run_id,
        email.to_email,
        email.idempotency_key,
        email.subject,
        email.body_text,
        email.last_error,
        "Traceback",
        "token",
    ):
        assert leaked not in text
    assert set(body) == {"status", "problems", "sources", "outbox", "warnings"}
    assert set(body["sources"][0]) == {
        "source",
        "hours_since_complete_run",
        "limit_hours",
        "fresh",
    }
    assert set(body["outbox"]) == {"pending", "failed", "dead", "oldest_pending_hours"}


@pytest.mark.parametrize("error", [DatabaseError, InterfaceError])
def test_a_database_error_answers_503_without_detail(
    monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def broken(now: datetime) -> None:
        raise error("(2002) Can't connect to MySQL server on '10.0.0.5'")

    monkeypatch.setattr(views, "freshness_report", broken)
    status, body, response = get()
    assert status == 503
    assert body == {"status": "error", "problems": ["database_error"]}
    assert response["Cache-Control"] == "no-store"


def test_only_get_is_allowed_and_the_route_reverses() -> None:
    # "/health/freshness", or "/job/health/freshness" when FORCE_SCRIPT_NAME is set
    assert reverse("health-freshness").endswith("/health/freshness")
    assert Client().post("/health/freshness").status_code == 405


# --- /health stays independent ---------------------------------------------------------


def test_health_stays_200_while_freshness_is_503() -> None:
    make_run(make_source(limit=7), hours_ago=100)
    make_email(EmailOutbox.Status.DEAD)
    assert Client().get("/health/freshness").status_code == 503
    health = Client().get("/health")
    assert health.status_code == 200
    assert json.loads(health.content)["db"] == "ok"


def test_health_runs_no_freshness_query(django_assert_num_queries: Any) -> None:
    make_run(make_source(limit=7), hours_ago=100)
    with django_assert_num_queries(1):  # SELECT 1 and nothing else
        Client().get("/health")


# --- disk and inode warnings -------------------------------------------------------


def fake_statvfs(**fields: int) -> Any:
    values = {"f_blocks": 1000, "f_bfree": 500, "f_bavail": 500, "f_files": 1000, "f_ffree": 500}
    values.update(fields)
    result = os.statvfs_result(
        (
            4096,
            4096,
            values["f_blocks"],
            values["f_bfree"],
            values["f_bavail"],
            values["f_files"],
            values["f_ffree"],
            values["f_ffree"],
            0,
            255,
        )
    )
    return lambda path: result


def test_disk_usage_reports_percent_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "statvfs", fake_statvfs(f_bfree=250, f_bavail=250, f_ffree=900))
    assert diskusage.disk_usage() == diskusage.DiskUsage(disk_percent=75.0, inode_percent=10.0)
    assert diskusage.disk_warnings() == []


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"f_bfree": 190, "f_bavail": 190}, ["disk_above_80_percent"]),
        ({"f_ffree": 100}, ["inodes_above_80_percent"]),
        (
            {"f_bfree": 10, "f_bavail": 10, "f_ffree": 10},
            ["disk_above_80_percent", "inodes_above_80_percent"],
        ),
        ({"f_bfree": 200, "f_bavail": 200, "f_ffree": 200}, []),  # exactly 80% is not above
        # 80.04% rounds to 80.0 but is above the limit: the exact value is compared
        (
            {"f_blocks": 10000, "f_bfree": 1996, "f_bavail": 1996},
            ["disk_above_80_percent"],
        ),
        ({"f_files": 0, "f_ffree": 0}, []),  # filesystem that does not count inodes
    ],
)
def test_disk_warnings_above_80_percent(
    monkeypatch: pytest.MonkeyPatch, fields: dict[str, int], expected: list[str]
) -> None:
    monkeypatch.setattr(os, "statvfs", fake_statvfs(**fields))
    assert diskusage.disk_warnings() == expected


def test_reserved_blocks_count_as_used_like_df(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1000 blocks, 300 free but only 100 available to us: 700 used of 800 usable.
    monkeypatch.setattr(os, "statvfs", fake_statvfs(f_bfree=300, f_bavail=100))
    assert diskusage.disk_usage().disk_percent == 87.5


def test_a_failed_measurement_reports_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(path: Any) -> None:
        raise OSError("statvfs failed")

    monkeypatch.setattr(os, "statvfs", broken)
    assert diskusage.disk_warnings() == []


def test_disk_warnings_appear_but_do_not_change_the_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_run(make_source(), hours_ago=1)
    monkeypatch.setattr(freshness, "disk_warnings", lambda: ["disk_above_80_percent"])
    status, body, _ = get()
    assert status == 200
    assert body["status"] == "ok"
    assert body["warnings"] == ["disk_above_80_percent"]
    assert "%" not in json.dumps(body["warnings"])  # codes only, no figures
