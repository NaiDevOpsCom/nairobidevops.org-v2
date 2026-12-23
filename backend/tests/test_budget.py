"""Fetch budget arithmetic. Needs the database: the budget is the SyncRun table."""

import logging
import threading
from datetime import UTC, datetime, timedelta
from datetime import timezone as fixed_offset
from typing import Any

import pytest
from django.db import close_old_connections, connection, transaction

from apps.catalog.models import Source, SyncRun
from apps.sources import budget
from apps.sources.budget import BudgetExhaustedError, RunOutsideBudgetDayError

pytestmark = pytest.mark.django_db

NOON = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def make_source(slug: str = "remotive", limit: int = 4) -> Source:
    return Source.objects.create(
        slug=slug, name=slug.title(), kind=Source.Kind.API_JSON, daily_fetch_limit=limit
    )


def make_run(source: Source, at: datetime = NOON, **extra: Any) -> SyncRun:
    return SyncRun.objects.create(source=source, started_at=at, **extra)


def scheduled_run(source: Source, at: datetime) -> SyncRun:
    """A scheduled run that makes one request, as the collector would."""
    run = make_run(source, at)
    budget.consume(run, now=at)
    return run


# --- allowance ----------------------------------------------------------------------


def test_scheduled_requests_may_use_the_limit_minus_one() -> None:
    source = make_source(limit=4)
    assert budget.allowance(source) == 3
    assert budget.allowance(source, reserved=True) == 4
    assert budget.remaining(source, now=NOON) == 3
    assert budget.remaining(source, reserved=True, now=NOON) == 4


def test_sources_with_no_published_limit_default_to_24_a_day() -> None:
    source = Source.objects.create(slug="wwr", name="WWR", kind=Source.Kind.RSS)
    assert source.daily_fetch_limit == budget.DEFAULT_DAILY_FETCH_LIMIT == 24
    assert budget.allowance(source) == 23
    source.daily_fetch_limit = 0  # an unset value must not mean "never fetch"
    assert budget.daily_limit(source) == 24


def test_a_limit_of_one_leaves_nothing_for_scheduled_runs() -> None:
    source = make_source(limit=1)
    assert budget.allowance(source) == 0
    scheduled = make_run(source)
    with pytest.raises(BudgetExhaustedError):
        budget.consume(scheduled, now=NOON)
    assert budget.consume(make_run(source), reserved=True, now=NOON) == 0


# --- consume -----------------------------------------------------------------------


def test_consume_counts_on_the_run_before_the_request_is_made() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    assert budget.consume(run, now=NOON) == 2
    assert run.http_requests == 1  # the object in hand is up to date
    assert SyncRun.objects.get(pk=run.pk).http_requests == 1  # and so is the row
    assert budget.used_today(source, NOON) == 1


def test_three_scheduled_fetches_then_the_fourth_is_refused() -> None:
    source = make_source(limit=4)
    for hour in (3, 11, 19):
        scheduled_run(source, NOON.replace(hour=hour))
    late = make_run(source, NOON.replace(hour=22))
    ten_pm = NOON.replace(hour=22)
    with pytest.raises(BudgetExhaustedError) as refused:
        budget.consume(late, now=ten_pm)
    assert (refused.value.used, refused.value.allowance, refused.value.reserved) == (3, 3, False)
    assert "remotive" in str(refused.value)
    late.refresh_from_db()
    assert late.http_requests == 0  # a refusal counts nothing
    assert budget.used_today(source, NOON.replace(hour=22)) == 3


def test_the_reserved_fetch_is_for_a_retry_or_a_manual_run() -> None:
    source = make_source(limit=4)
    for hour in (3, 11):
        scheduled_run(source, NOON.replace(hour=hour))
    evening = NOON.replace(hour=19)
    run = make_run(source, evening)
    budget.consume(run, now=evening)  # third scheduled fetch: fails, say
    with pytest.raises(BudgetExhaustedError):
        budget.consume(run, now=evening)  # a fourth scheduled one is refused
    assert budget.consume(run, reserved=True, now=evening) == 0  # the retry may use it
    assert run.http_requests == 2
    with pytest.raises(BudgetExhaustedError):
        budget.consume(run, reserved=True, now=evening)  # and then nothing is left


def test_a_manual_run_may_use_the_last_fetch_but_no_more() -> None:
    source = make_source(limit=4)
    for hour in (3, 11, 19):
        scheduled_run(source, NOON.replace(hour=hour))
    manual = make_run(source, NOON.replace(hour=20))
    assert budget.consume(manual, reserved=True, now=NOON.replace(hour=20)) == 0
    eight_pm = NOON.replace(hour=20)
    with pytest.raises(BudgetExhaustedError) as refused:
        budget.consume(manual, reserved=True, now=eight_pm)
    assert refused.value.reserved is True


def test_remotive_never_exceeds_four_requests_a_day_whatever_is_tried() -> None:
    source = make_source(limit=4)
    made = 0
    for attempt in range(40):  # scheduled runs, retries and manual runs, interleaved
        at = NOON.replace(hour=attempt % 24)
        run = make_run(source, at)
        for reserved in (False, True, True):
            try:
                budget.consume(run, reserved=reserved, now=NOON.replace(hour=23))
                made += 1
            except BudgetExhaustedError:
                pass
    assert made == 4
    assert budget.used_today(source, NOON) == 4


def test_budgets_are_separate_per_source() -> None:
    remotive, other = make_source("remotive", 4), make_source("other", 4)
    for _ in range(3):
        scheduled_run(remotive, NOON)
    assert budget.remaining(remotive, now=NOON) == 0
    assert budget.remaining(other, now=NOON) == 3


# --- the UTC day boundary ------------------------------------------------------------


def test_the_budget_resets_at_midnight_utc() -> None:
    source = make_source(limit=4)
    late = datetime(2026, 12, 23, 23, 59, 59, tzinfo=UTC)
    for _ in range(3):
        scheduled_run(source, late)
    refused_run = make_run(source, late)
    with pytest.raises(BudgetExhaustedError):
        budget.consume(refused_run, now=late)

    midnight = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
    assert budget.used_today(source, midnight) == 0
    assert budget.consume(make_run(source, midnight), now=midnight) == 2


def test_the_day_is_utc_not_nairobi_time() -> None:
    """02:00 EAT on the 24th is still 23:00 UTC on the 23rd: the same budget day."""
    source = make_source(limit=4)
    for _ in range(3):
        scheduled_run(source, datetime(2026, 12, 23, 20, 0, tzinfo=UTC))
    nairobi = fixed_offset(timedelta(hours=3))
    two_am_eat = datetime(2026, 12, 24, 2, 0, tzinfo=nairobi)
    assert budget.start_of_utc_day(two_am_eat) == datetime(2026, 12, 23, tzinfo=UTC)
    assert budget.remaining(source, now=two_am_eat) == 0
    four_am_eat = datetime(2026, 12, 24, 4, 0, tzinfo=nairobi)  # 01:00 UTC on the 24th
    assert budget.remaining(source, now=four_am_eat) == 3


def test_yesterdays_requests_are_not_counted() -> None:
    source = make_source(limit=4)
    make_run(source, NOON - timedelta(days=1), http_requests=4)
    assert budget.used_today(source, NOON) == 0


def test_a_run_still_going_at_midnight_may_not_fetch_on_the_new_day() -> None:
    source = make_source(limit=4)
    late = datetime(2026, 12, 23, 23, 59, 50, tzinfo=UTC)
    run = make_run(source, late)
    budget.consume(run, now=late)
    after_midnight = late + timedelta(seconds=20)
    with pytest.raises(RunOutsideBudgetDayError) as refused:
        budget.consume(run, now=after_midnight)
    assert str(refused.value.run_day) == "2026-12-23"
    assert str(refused.value.today) == "2026-12-24"
    run.refresh_from_db()
    assert run.http_requests == 1  # nothing was counted on the wrong day
    # The new day's total is untouched, so a fresh run gets the full allowance.
    assert budget.used_today(source, now=after_midnight) == 0
    assert budget.remaining(source, now=after_midnight) == 3


def test_a_run_dated_tomorrow_spends_nothing_today() -> None:
    source = make_source(limit=4)
    tomorrow = NOON + timedelta(days=1)
    run = make_run(source, tomorrow, http_requests=3)  # clock skew, or created ahead
    assert budget.used_today(source, now=NOON) == 0
    assert budget.remaining(source, now=NOON) == 3
    with pytest.raises(RunOutsideBudgetDayError):
        budget.consume(run, now=NOON)


def test_consume_refuses_to_run_inside_a_transaction_that_could_roll_back() -> None:
    source = make_source(limit=4)
    run = make_run(source)
    with pytest.raises(RuntimeError, match="durable"), transaction.atomic():
        budget.consume(run, now=NOON)
    run.refresh_from_db()
    assert run.http_requests == 0


# --- persistence ---------------------------------------------------------------------


def test_the_count_survives_a_restart_and_a_run_that_died() -> None:
    """Nothing is held in memory: a new process sees what earlier ones spent."""
    source = make_source(limit=4)
    crashed = make_run(source, NOON.replace(hour=3))  # status stays "failed", never finished
    budget.consume(crashed, now=NOON.replace(hour=3))
    budget.consume(crashed, reserved=True, now=NOON.replace(hour=3))

    fresh_source = Source.objects.get(pk=source.pk)  # as a restarted process would load it
    assert budget.used_today(fresh_source, NOON) == 2
    assert budget.remaining(fresh_source, now=NOON) == 1
    assert budget.remaining(fresh_source, reserved=True, now=NOON) == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_runs_cannot_both_take_the_last_fetch() -> None:
    source = make_source(limit=4)
    runs = [make_run(source) for _ in range(8)]
    outcomes: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(len(runs))

    def worker(run: SyncRun) -> None:
        try:
            start.wait(timeout=30)
            budget.consume(run, reserved=True, now=NOON)
            result = "taken"
        except BudgetExhaustedError:
            result = "refused"
        except BaseException as exc:
            result = repr(exc)
        finally:
            close_old_connections()
            connection.close()
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=worker, args=(run,)) for run in runs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["refused"] * 4 + ["taken"] * 4
    assert budget.used_today(source, NOON) == 4


# --- skipped runs ---------------------------------------------------------------------


def test_a_skipped_run_is_recorded_and_expires_nothing() -> None:
    source = make_source(limit=4)
    for hour in (3, 11, 19):
        scheduled_run(source, NOON.replace(hour=hour))
    run = make_run(source, NOON.replace(hour=22), would_expire=17)
    ten_pm = NOON.replace(hour=22)
    with pytest.raises(BudgetExhaustedError):
        budget.consume(run, now=ten_pm)
    assert budget.record_skip(run, now=ten_pm) is False  # the first skip

    run.refresh_from_db()
    assert run.status == SyncRun.Status.SKIPPED_BUDGET
    assert run.complete is False  # expiry by absence only ever reads complete runs
    assert run.would_expire == 0
    assert run.http_requests == 0
    assert run.finished_at == NOON.replace(hour=22)


def test_two_skips_in_a_row_raise_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    source = make_source(limit=4)
    with caplog.at_level(logging.WARNING):
        assert budget.record_skip(make_run(source, NOON), now=NOON) is False
        assert "skipped" not in caplog.text
        later = NOON + timedelta(hours=8)
        assert budget.record_skip(make_run(source, later), now=later) is True
    assert "remotive skipped 2 runs in a row" in caplog.text
    assert budget.consecutive_skips(source) == 2


def test_a_run_that_fetched_breaks_the_run_of_skips() -> None:
    source = make_source(limit=4)
    budget.record_skip(make_run(source, NOON), now=NOON)
    make_run(source, NOON + timedelta(hours=8), status=SyncRun.Status.SUCCESS, complete=True)
    later = NOON + timedelta(hours=16)
    assert budget.record_skip(make_run(source, later), now=later) is False
    assert budget.consecutive_skips(source) == 1


def test_skips_of_another_source_do_not_count() -> None:
    remotive, other = make_source("remotive"), make_source("other")
    budget.record_skip(make_run(other, NOON), now=NOON)
    assert budget.record_skip(make_run(remotive, NOON), now=NOON) is False


def test_a_long_run_of_skips_is_counted_in_full() -> None:
    source = make_source(limit=1)
    make_run(source, NOON - timedelta(days=2), status=SyncRun.Status.SUCCESS)
    for hour in range(15):
        make_run(
            source,
            NOON - timedelta(days=1) + timedelta(hours=hour),
            status=SyncRun.Status.SKIPPED_BUDGET,
        )
    assert budget.consecutive_skips(source) == 15


def test_runs_that_share_a_start_time_are_ordered_by_id() -> None:
    source = make_source(limit=1)
    make_run(source, NOON, status=SyncRun.Status.SKIPPED_BUDGET)
    make_run(source, NOON, status=SyncRun.Status.SUCCESS)
    make_run(source, NOON, status=SyncRun.Status.SKIPPED_BUDGET)
    assert budget.consecutive_skips(source) == 1
