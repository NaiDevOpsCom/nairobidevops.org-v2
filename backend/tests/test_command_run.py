"""Run history written by MonitoredCommand. Needs MySQL for the lock and the JSON column."""

import json
import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.models.query import QuerySet
from django.test.utils import CaptureQueriesContext

from apps.common import runlog
from apps.common.models import CommandRun
from apps.common.monitored import MonitoredCommand

pytestmark = pytest.mark.django_db

NAME = "test_command_run"  # MonitoredCommand names a command after its module
NOON = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


class Succeeds(MonitoredCommand):
    use_lock = False

    def run(self, *args: Any, **options: Any) -> dict[str, Any]:
        return {"fetched": 12, "accepted": 9, "source": "remotive"}


class Fails(MonitoredCommand):
    use_lock = False

    def run(self, *args: Any, **options: Any) -> dict[str, Any]:
        raise RuntimeError("upstream returned 500")


class ReturnsNothing(MonitoredCommand):
    use_lock = False

    def run(self, *args: Any, **options: Any) -> None:
        return None


class Locks(MonitoredCommand):
    def run(self, *args: Any, **options: Any) -> dict[str, Any]:
        return {"done": 1}


@pytest.fixture
def pings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(
        "apps.common.monitored.heartbeat.ping", lambda env, suffix="": seen.append(suffix)
    )
    return seen


def started_run(at: datetime, command: str = NAME, **extra: Any) -> CommandRun:
    extra.setdefault("run_id", uuid.uuid4().hex[:12])
    return CommandRun.objects.create(command=command, started_at=at, **extra)


# --- one row per run ------------------------------------------------------------------


def test_a_successful_run_leaves_one_finished_row(pings: list[str]) -> None:
    Succeeds().handle()
    run = CommandRun.objects.get()
    assert run.command == NAME
    assert run.outcome == CommandRun.Outcome.SUCCESS
    assert run.counts == {"fetched": 12, "accepted": 9, "source": "remotive"}
    assert run.error == ""
    assert run.finished_at is not None
    assert run.finished_at >= run.started_at
    assert run.duration_ms is not None
    assert run.duration_ms >= 0
    assert len(run.run_id) == 12
    assert pings == ["/start", ""]


def test_the_row_and_the_log_line_share_a_run_id(
    pings: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="commands"):
        Succeeds().handle()
    line = json.loads(caplog.records[-1].getMessage())
    assert line["run_id"] == CommandRun.objects.get().run_id
    assert line["outcome"] == "success"
    assert line["fetched"] == 12  # the log line is unchanged


def test_a_failed_run_leaves_one_failed_row_and_exits_one(pings: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        Fails().handle()
    assert exit_info.value.code == 1
    run = CommandRun.objects.get()
    assert run.outcome == CommandRun.Outcome.FAILED
    assert run.error == "RuntimeError: upstream returned 500"
    assert run.finished_at is not None
    assert run.counts == {}
    assert pings == ["/start", "/fail"]


def test_a_run_that_reports_nothing_stores_empty_counts(pings: list[str]) -> None:
    ReturnsNothing().handle()
    assert CommandRun.objects.get().counts == {}


def test_a_long_error_is_truncated(pings: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(self: Any, *args: Any, **options: Any) -> None:
        raise RuntimeError("x" * 5000)

    monkeypatch.setattr(Fails, "run", explode)
    with pytest.raises(SystemExit):
        Fails().handle()
    assert len(CommandRun.objects.get().error) == runlog.MAX_ERROR_LENGTH


def test_counts_that_are_not_json_are_stored_as_text(
    pings: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(Succeeds, "run", lambda self, *a, **o: {"at": NOON, "n": 1})
    with caplog.at_level(logging.INFO, logger="commands"):
        Succeeds().handle()
    assert CommandRun.objects.get().counts == {"at": str(NOON), "n": 1}
    # The log line copes with the same value instead of crashing after the work is done.
    assert json.loads(caplog.records[-1].getMessage())["at"] == str(NOON)


def test_oversized_counts_are_replaced_not_stored(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Succeeds, "run", lambda self, *a, **o: {"blob": "x" * 10_000})
    Succeeds().handle()
    assert CommandRun.objects.get().counts == {"truncated": True}


def test_a_real_command_is_recorded_under_its_own_name(pings: list[str]) -> None:
    call_command("check_setup")
    run = CommandRun.objects.get()
    assert run.command == "check_setup"
    assert run.outcome == CommandRun.Outcome.SUCCESS
    assert "sql_mode" in run.counts


# --- skipped because locked -------------------------------------------------------------


def test_a_run_that_finds_the_lock_taken_leaves_a_skipped_row(pings: list[str]) -> None:
    if connection.vendor != "mysql":
        pytest.skip("GET_LOCK needs MySQL")
    holding = threading.Event()
    release = threading.Event()

    def holder() -> None:
        # Another connection stands in for the overlapping cron run.
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT GET_LOCK(%s, 0)", [f"ndc:{NAME}"])
                holding.set()
                release.wait(timeout=30)
                cursor.execute("SELECT RELEASE_LOCK(%s)", [f"ndc:{NAME}"])
        finally:
            connection.close()

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert holding.wait(timeout=10)
        Locks().handle()  # returns quietly: exit code 0
    finally:
        release.set()
        thread.join(timeout=30)

    run = CommandRun.objects.get()
    assert run.outcome == CommandRun.Outcome.SKIPPED_LOCKED
    assert run.finished_at == run.started_at
    assert run.duration_ms == 0
    assert pings == []  # a skipped run never pings, as before

    Locks().handle()  # the lock is free again
    assert list(CommandRun.objects.order_by("pk").values_list("outcome", flat=True)) == [
        "skipped_locked",
        "success",
    ]


# --- the history must never break the command ------------------------------------------------


def broken_create(*args: Any, **kwargs: Any) -> Any:
    raise DatabaseError("table common_commandrun does not exist")


def test_command_succeeds_when_the_start_row_cannot_be_written(
    pings: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(CommandRun.objects, "create", broken_create)
    with caplog.at_level(logging.INFO, logger="commands"):
        Succeeds().handle()  # no exception, so exit code 0
    assert pings == ["/start", ""]
    assert CommandRun.objects.count() == 0
    assert any("could not record the start" in r.getMessage() for r in caplog.records)
    assert json.loads(caplog.records[-1].getMessage())["outcome"] == "success"


def test_command_succeeds_when_the_end_row_cannot_be_written(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_update(self: Any, **kwargs: Any) -> int:
        raise DatabaseError("server has gone away")

    monkeypatch.setattr(QuerySet, "update", broken_update)
    Succeeds().handle()
    assert pings == ["/start", ""]
    monkeypatch.undo()
    # The start row is still there; mark_stale will turn it into a failure later.
    assert CommandRun.objects.get().outcome == CommandRun.Outcome.RUNNING


def test_a_failing_command_still_exits_one_when_history_is_broken(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CommandRun.objects, "create", broken_create)
    with pytest.raises(SystemExit) as exit_info:
        Fails().handle()
    assert exit_info.value.code == 1
    assert pings == ["/start", "/fail"]


def test_a_skipped_run_stays_quiet_when_history_is_broken(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CommandRun.objects, "create", broken_create)
    monkeypatch.setattr(Locks, "_acquire_lock", lambda self: False)
    Locks().handle()
    assert pings == []


def test_a_broken_history_write_does_not_poison_the_commands_own_queries(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real failing statement, not a mock: the unique run_id is violated.
    started_run(NOON, run_id="duplicate")
    monkeypatch.setattr(
        "apps.common.monitored.uuid",
        SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="duplicate")),
    )

    class Counts(MonitoredCommand):
        use_lock = False

        def run(self, *args: Any, **options: Any) -> dict[str, Any]:
            return {"rows": CommandRun.objects.count()}  # must still be able to query

    Counts().handle()
    assert pings == ["/start", ""]
    assert CommandRun.objects.count() == 1


@pytest.mark.parametrize("call", ["start", "finish", "skipped", "mark_stale_quietly"])
def test_runlog_writes_swallow_any_error(call: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr("apps.common.runlog.transaction", SimpleNamespace(atomic=boom))
    if call == "start":
        assert runlog.start(NAME, "abc") is None
    elif call == "finish":
        assert runlog.finish(1, outcome="success", duration_s=0.1) is False
    elif call == "skipped":
        assert runlog.skipped(NAME, "abc") is False
    else:
        runlog.mark_stale_quietly(NAME)


def test_finish_without_a_start_row_writes_nothing() -> None:
    assert runlog.finish(None, outcome="success", duration_s=1.0) is False
    assert CommandRun.objects.count() == 0


# --- runs that never finished ------------------------------------------------------------


def test_a_run_that_died_is_marked_failed_after_the_timeout() -> None:
    dead = started_run(NOON - timedelta(hours=3))
    recent = started_run(NOON - timedelta(minutes=5))
    finished = started_run(
        NOON - timedelta(hours=5), outcome=CommandRun.Outcome.SUCCESS, finished_at=NOON
    )
    assert runlog.mark_stale(now=NOON) == 1
    dead.refresh_from_db()
    recent.refresh_from_db()
    finished.refresh_from_db()
    assert dead.outcome == CommandRun.Outcome.FAILED
    assert dead.error == runlog.STALE_ERROR
    assert dead.finished_at is None  # we do not know when it died
    assert recent.outcome == CommandRun.Outcome.RUNNING
    assert finished.outcome == CommandRun.Outcome.SUCCESS


def test_mark_stale_can_be_limited_to_one_command() -> None:
    mine = started_run(NOON - timedelta(hours=3))
    other = started_run(NOON - timedelta(hours=3), command="other")
    assert runlog.mark_stale(NAME, now=NOON) == 1
    mine.refresh_from_db()
    other.refresh_from_db()
    assert mine.outcome == CommandRun.Outcome.FAILED
    assert other.outcome == CommandRun.Outcome.RUNNING


def test_the_next_run_of_a_command_marks_its_dead_predecessor(pings: list[str]) -> None:
    dead = CommandRun.objects.create(
        command=NAME, run_id="dead", started_at=datetime(2020, 1, 1, tzinfo=UTC)
    )
    Succeeds().handle()
    dead.refresh_from_db()
    assert dead.outcome == CommandRun.Outcome.FAILED
    assert runlog.last_run(NAME).outcome == CommandRun.Outcome.SUCCESS  # type: ignore[union-attr]


def test_a_command_can_set_its_own_timeout(pings: list[str]) -> None:
    class Slow(Succeeds):
        stale_after = timedelta(days=4000)

    old = CommandRun.objects.create(
        command=NAME, run_id="old", started_at=datetime(2020, 1, 1, tzinfo=UTC)
    )
    Slow().handle()
    old.refresh_from_db()
    assert old.outcome == CommandRun.Outcome.RUNNING


# --- retention ----------------------------------------------------------------------------


def test_purge_deletes_rows_older_than_90_days_in_batches() -> None:
    for day in (91, 95, 120, 200, 400):
        started_run(NOON - timedelta(days=day), outcome=CommandRun.Outcome.SUCCESS)
    kept = [
        started_run(NOON - timedelta(days=89), outcome=CommandRun.Outcome.SUCCESS),
        started_run(NOON - timedelta(days=1), outcome=CommandRun.Outcome.FAILED),
    ]
    assert runlog.purge_old(now=NOON, batch=2) == 5
    assert set(CommandRun.objects.values_list("pk", flat=True)) == {run.pk for run in kept}
    assert runlog.purge_old(now=NOON) == 0


def test_purge_also_marks_stale_runs() -> None:
    dead = started_run(NOON - timedelta(days=2))
    runlog.purge_old(now=NOON)
    dead.refresh_from_db()
    assert dead.outcome == CommandRun.Outcome.FAILED


@pytest.mark.parametrize("kwargs", [{"days": 0}, {"batch": 0}])
def test_purge_refuses_nonsense(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        runlog.purge_old(**kwargs)


# --- reading -------------------------------------------------------------------------------


def test_last_run_is_one_query_on_the_command_index() -> None:
    started_run(NOON - timedelta(hours=2), outcome=CommandRun.Outcome.SUCCESS)
    newest = started_run(NOON - timedelta(hours=1), outcome=CommandRun.Outcome.FAILED)
    started_run(NOON, command="other", outcome=CommandRun.Outcome.SUCCESS)
    with CaptureQueriesContext(connection) as queries:
        found = runlog.last_run(NAME)
    assert found == newest
    assert len(queries) == 1
    assert runlog.last_run("never_ran") is None
    if connection.vendor == "mysql":
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN " + queries[0]["sql"])
            plan = " ".join(str(value) for row in cursor.fetchall() for value in row)
        assert "commandrun_cmd_started_idx" in plan


# --- review follow-ups ------------------------------------------------------------------


def test_a_run_is_recorded_as_finished_even_if_releasing_the_lock_fails(
    pings: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_release(self: MonitoredCommand) -> None:
        raise DatabaseError("connection lost")

    monkeypatch.setattr(MonitoredCommand, "_release_lock", broken_release)
    with pytest.raises(DatabaseError):
        Succeeds().handle()
    row = CommandRun.objects.get()
    assert row.outcome == CommandRun.Outcome.SUCCESS
    assert row.finished_at is not None
    assert row.counts["fetched"] == 12


def test_a_run_wrongly_marked_stale_records_its_real_outcome_when_it_ends() -> None:
    row_id = runlog.start(NAME, "slow-run")
    assert row_id is not None
    CommandRun.objects.filter(pk=row_id).update(started_at=NOON - timedelta(hours=3))
    assert runlog.mark_stale(now=NOON) == 1

    assert runlog.finish(row_id, outcome="success", duration_s=10_800, details={"done": 1})

    row = CommandRun.objects.get()
    assert (row.outcome, row.error) == (CommandRun.Outcome.SUCCESS, "")
    assert row.finished_at is not None


def test_purge_leaves_a_long_command_alone_until_a_full_day_has_passed() -> None:
    # A command may set a limit longer than the two-hour default; the purge cannot know it.
    row_id = runlog.start(NAME, "long-run")
    assert row_id is not None
    CommandRun.objects.filter(pk=row_id).update(started_at=NOON - timedelta(hours=5))
    runlog.purge_old(now=NOON)
    assert CommandRun.objects.get().outcome == CommandRun.Outcome.RUNNING

    runlog.purge_old(now=NOON + timedelta(hours=20))
    row = CommandRun.objects.get()
    assert (row.outcome, row.error) == (CommandRun.Outcome.FAILED, runlog.STALE_ERROR)
