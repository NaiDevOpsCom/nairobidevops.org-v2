"""Rate-limit tests. The counting tests need a real MySQL 8 (atomic upsert)."""

import hashlib
import hmac
import ipaddress
import logging
import secrets
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, connection
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory

from apps.common import ratelimit, upsert
from apps.common.models import RateLimitHit

NOON = datetime(2026, 12, 23, 12, 0, 30, tzinfo=UTC)
CLIENT = "203.0.113.7"
CLOUDFLARE_PEER = "173.245.48.10"  # inside 173.245.48.0/20


def request_from(remote_addr: str | None, **headers: str) -> HttpRequest:
    request = RequestFactory().get("/", headers=headers)
    if remote_addr is None:
        del request.META["REMOTE_ADDR"]
    else:
        request.META["REMOTE_ADDR"] = remote_addr
    return request


# --- key derivation ---------------------------------------------------------------


def test_key_is_hmac_of_the_daily_key(settings: pytest.FixtureRequest) -> None:
    master = secrets.token_urlsafe(32)
    settings.RATELIMIT_MASTER_SECRET = master  # type: ignore[attr-defined]
    day = date(2026, 12, 23)
    daily_key = hmac.new(master.encode(), b"2026-12-23", hashlib.sha256).digest()
    expected = hmac.new(daily_key, CLIENT.encode(), hashlib.sha256).hexdigest()
    assert ratelimit.key_hash(CLIENT, day) == expected
    assert len(expected) == 64


def test_key_differs_per_day_per_client_and_per_secret(settings: pytest.FixtureRequest) -> None:
    day = date(2026, 12, 23)
    today = ratelimit.key_hash(CLIENT, day)
    assert today == ratelimit.key_hash(CLIENT, day)  # stable within a day
    assert today != ratelimit.key_hash(CLIENT, day + timedelta(days=1))
    assert today != ratelimit.key_hash("203.0.113.8", day)
    settings.RATELIMIT_MASTER_SECRET = secrets.token_urlsafe(32)  # type: ignore[attr-defined]
    assert today != ratelimit.key_hash(CLIENT, day)


def test_key_needs_the_master_secret(settings: pytest.FixtureRequest) -> None:
    settings.RATELIMIT_MASTER_SECRET = None  # type: ignore[attr-defined]  # not configured
    with pytest.raises(ImproperlyConfigured):
        ratelimit.key_hash(CLIENT, date(2026, 12, 23))


@pytest.mark.django_db(transaction=True)
def test_stored_hash_cannot_be_reversed_without_the_master_secret() -> None:
    """An attacker with the table, the date and the algorithm, but not the secret."""
    ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON)
    stored = RateLimitHit.objects.get().key_hash
    day = b"2026-12-23"
    unkeyed_daily_key = hashlib.sha256(day).digest()
    guesses: set[str] = set()
    for host in ipaddress.ip_network("203.0.113.0/24"):  # the client is in this range
        address = str(host).encode()
        guesses.add(hashlib.sha256(address).hexdigest())
        guesses.add(hashlib.sha256(day + address).hexdigest())
        guesses.add(hmac.new(day, address, hashlib.sha256).hexdigest())
        guesses.add(hmac.new(unkeyed_daily_key, address, hashlib.sha256).hexdigest())
        guesses.add(hmac.new(b"", address, hashlib.sha256).hexdigest())
    assert stored not in guesses


@pytest.mark.django_db(transaction=True)
def test_same_client_is_stored_under_a_different_hash_the_next_day() -> None:
    ratelimit.hit("submit_day", CLIENT, 10, 86400, now=NOON)
    ratelimit.hit("submit_day", CLIENT, 10, 86400, now=NOON + timedelta(days=1))
    first, second = RateLimitHit.objects.order_by("window_start")
    assert first.key_hash != second.key_hash
    assert (first.count, second.count) == (1, 1)


# --- counting ---------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_hit_allows_up_to_the_limit_then_denies() -> None:
    outcomes = [ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON) for _ in range(5)]
    assert [o.allowed for o in outcomes] == [True, True, True, False, False]
    assert [o.remaining for o in outcomes] == [2, 1, 0, 0, 0]
    assert {o.retry_after for o in outcomes} == {3600 - 30}  # NOON is 30 s into the hour
    assert RateLimitHit.objects.get().count == 5  # denied hits are counted too


@pytest.mark.django_db(transaction=True)
def test_budget_is_separate_per_client_scope_and_window() -> None:
    for _ in range(3):
        ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON)
    assert not ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON).allowed
    assert ratelimit.hit("submit_hour", "203.0.113.8", 3, 3600, now=NOON).allowed
    assert ratelimit.hit("submit_confirm", CLIENT, 10, 3600, now=NOON).allowed
    next_hour = NOON + timedelta(hours=1)
    assert ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=next_hour).remaining == 2


@pytest.mark.django_db(transaction=True)
def test_window_start_is_aligned_to_the_utc_clock() -> None:
    ratelimit.hit("admin_login_ip", CLIENT, 5, 900, now=NOON.replace(minute=44, second=59))
    assert RateLimitHit.objects.get().window_start == NOON.replace(minute=30, second=0)


@pytest.mark.parametrize("window", [0, -60, 7 * 60, 2 * 86400])
def test_window_must_divide_a_day(window: int) -> None:
    with pytest.raises(ValueError, match="divide a day"):
        ratelimit.hit("submit_hour", CLIENT, 3, window, now=NOON)


@pytest.mark.parametrize("scope", ["", "x" * 41])
def test_scope_must_fit_the_column(scope: str) -> None:
    with pytest.raises(ValueError, match="scope"):
        ratelimit.hit(scope, CLIENT, 3, 3600, now=NOON)


def test_naive_datetimes_are_refused() -> None:
    naive = NOON.replace(tzinfo=None)
    for call in (
        lambda: ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=naive),
        lambda: ratelimit.check("submit_hour", CLIENT, 3, 3600, now=naive),
        lambda: ratelimit.release("submit_hour", CLIENT, 3600, now=naive),
        lambda: ratelimit.reset("submit_hour", CLIENT, now=naive),
        lambda: ratelimit.purge_expired(now=naive),
    ):
        with pytest.raises(ValueError, match="timezone-aware"):
            call()


@pytest.mark.django_db(transaction=True)
def test_release_returns_a_reservation_so_only_failures_count() -> None:
    """The admin login flow: hit before the attempt, release after a success."""
    args = ("admin_login_ip", CLIENT, 5, 900)
    assert not ratelimit.release("admin_login_ip", CLIENT, 900, now=NOON)  # nothing to return
    assert not RateLimitHit.objects.exists()

    for _ in range(20):  # successful logins never use up the budget
        assert ratelimit.hit(*args, now=NOON).allowed
        assert ratelimit.release("admin_login_ip", CLIENT, 900, now=NOON)
    assert RateLimitHit.objects.get().count == 0
    assert not ratelimit.release("admin_login_ip", CLIENT, 900, now=NOON)  # never below zero
    assert RateLimitHit.objects.get().count == 0

    for _ in range(5):  # failures keep their reservation
        assert ratelimit.hit(*args, now=NOON).allowed
    assert not ratelimit.hit(*args, now=NOON).allowed  # the sixth attempt is refused


@pytest.mark.django_db(transaction=True)
def test_check_reports_without_counting_and_reset_clears() -> None:
    assert ratelimit.check("admin_login_user", "amina", 5, 900, now=NOON).remaining == 5
    assert not RateLimitHit.objects.exists()
    for _ in range(5):
        assert ratelimit.check("admin_login_user", "amina", 5, 900, now=NOON).allowed
        ratelimit.hit("admin_login_user", "amina", 5, 900, now=NOON)
    blocked = ratelimit.check("admin_login_user", "amina", 5, 900, now=NOON)
    assert (blocked.allowed, blocked.remaining, blocked.retry_after) == (False, 0, 900 - 30)
    assert RateLimitHit.objects.get().count == 5

    ratelimit.hit("admin_login_user", "wanjiru", 5, 900, now=NOON)
    assert ratelimit.reset("admin_login_user", "amina", now=NOON) == 1
    assert ratelimit.check("admin_login_user", "amina", 5, 900, now=NOON).allowed
    assert RateLimitHit.objects.count() == 1  # the other user is untouched


def _hit_from_workers(
    workers: int, per_worker: int, limit: int, *, release: bool = False
) -> list[ratelimit.Outcome]:
    """Hit one key from ``workers`` threads that all start together."""
    outcomes: list[ratelimit.Outcome] = []
    errors: list[BaseException] = []
    lock = threading.Lock()
    start = threading.Barrier(workers)

    def worker() -> None:
        try:
            start.wait(timeout=30)
            for _ in range(per_worker):
                outcome = ratelimit.hit("submit_hour", CLIENT, limit, 3600, now=NOON)
                with lock:
                    outcomes.append(outcome)
                if release and outcome.allowed:
                    ratelimit.release("submit_hour", CLIENT, 3600, now=NOON)
        except BaseException as exc:
            errors.append(exc)
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    return outcomes


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("limit", [1, 7, 40])
def test_concurrent_hits_from_several_workers_never_lose_a_count(limit: int) -> None:
    workers, per_worker = 8, 10
    outcomes = _hit_from_workers(workers, per_worker, limit)
    assert RateLimitHit.objects.get().count == workers * per_worker  # no count lost
    allowed = [outcome for outcome in outcomes if outcome.allowed]
    # Each caller is judged on its own count: exactly the budget is allowed, and the
    # allowed callers saw every remaining value once. A caller that read another
    # worker's count would repeat a value and deny a request still within the limit.
    assert sorted(outcome.remaining for outcome in allowed) == list(range(limit))
    assert all(outcome.remaining == 0 for outcome in outcomes if not outcome.allowed)


@pytest.mark.django_db(transaction=True)
def test_each_caller_is_judged_on_its_own_count(monkeypatch: pytest.MonkeyPatch) -> None:
    # Deterministic version of the race: every worker pauses between its increment
    # and its read. If the read were not tied to the increment, all eight would read
    # 8 and a limit of 7 would deny every one of them.
    real_increment = upsert.increment

    def slow_increment(*args: Any, **kwargs: Any) -> None:
        real_increment(*args, **kwargs)
        time.sleep(0.05)

    monkeypatch.setattr(ratelimit, "increment", slow_increment)
    outcomes = _hit_from_workers(8, 1, 7)
    assert sorted(outcome.remaining for outcome in outcomes if outcome.allowed) == list(range(7))
    assert sum(not outcome.allowed for outcome in outcomes) == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservations_never_exceed_the_limit_and_all_come_back() -> None:
    """Hit-then-release from several workers: the count returns to exactly zero."""
    outcomes = _hit_from_workers(8, 10, 3, release=True)
    assert any(outcome.allowed for outcome in outcomes)
    assert RateLimitHit.objects.get().count == sum(not outcome.allowed for outcome in outcomes)


# --- purge ------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_purge_removes_rows_older_than_24_hours_in_batches() -> None:
    RateLimitHit.objects.bulk_create(
        RateLimitHit(
            scope="submit_hour",
            key_hash=f"{i:064x}",
            window_start=NOON - timedelta(hours=24, seconds=1),
            count=1,
        )
        for i in range(7)
    )
    ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON - timedelta(hours=23))
    ratelimit.hit("submit_hour", CLIENT, 3, 3600, now=NOON)
    assert ratelimit.purge_expired(now=NOON, batch_size=3) == 7
    assert RateLimitHit.objects.count() == 2
    assert ratelimit.purge_expired(now=NOON) == 0


# --- client address ---------------------------------------------------------------


def test_client_ip_is_the_peer_address() -> None:
    assert ratelimit.client_ip(request_from(CLIENT)) == CLIENT


@pytest.mark.parametrize("peer", ["198.51.100.4", "127.0.0.1", "10.0.0.5", "2001:db8::1"])
def test_spoofed_cf_connecting_ip_from_a_non_cloudflare_peer_is_ignored(peer: str) -> None:
    honest = ratelimit.client_ip(request_from(peer))
    spoofed = ratelimit.client_ip(request_from(peer, **{"CF-Connecting-IP": CLIENT}))
    assert spoofed == honest != CLIENT


def test_x_forwarded_for_is_never_used() -> None:
    request = request_from("198.51.100.4", **{"X-Forwarded-For": CLIENT})
    assert ratelimit.client_ip(request) == "198.51.100.4"


@pytest.mark.parametrize("peer", [CLOUDFLARE_PEER, "2606:4700::1234", "::ffff:173.245.48.10"])
def test_cf_connecting_ip_is_used_when_the_peer_is_cloudflare(peer: str) -> None:
    assert ratelimit.client_ip(request_from(peer, **{"CF-Connecting-IP": CLIENT})) == CLIENT


@pytest.mark.parametrize("header", ["", "not-an-ip", "203.0.113.7, 10.0.0.1"])
def test_bad_cf_connecting_ip_falls_back_to_the_peer(header: str) -> None:
    request = request_from(CLOUDFLARE_PEER, **{"CF-Connecting-IP": header})
    assert ratelimit.client_ip(request) == CLOUDFLARE_PEER


def test_ipv6_clients_share_one_bucket_per_64() -> None:
    first = ratelimit.client_ip(request_from("2001:db8:1:2:aaaa::1"))
    second = ratelimit.client_ip(request_from("2001:db8:1:2:bbbb::2"))
    other = ratelimit.client_ip(request_from("2001:db8:1:3::1"))
    assert first == second == "2001:db8:1:2::/64"
    assert other != first


def test_ipv4_mapped_ipv6_peer_is_treated_as_ipv4() -> None:
    assert ratelimit.client_ip(request_from("::ffff:203.0.113.7")) == CLIENT


@pytest.mark.parametrize("peer", [None, "", "garbage"])
def test_missing_or_malformed_peer_shares_one_bucket(peer: str | None) -> None:
    assert ratelimit.client_ip(request_from(peer)) == ratelimit.UNKNOWN_CLIENT


# --- views ------------------------------------------------------------------------


def test_configured_limits_match_the_design(settings: pytest.FixtureRequest) -> None:
    assert settings.RATE_LIMITS == {  # type: ignore[attr-defined]
        "submit_hour": (3, 3600),
        "submit_day": (10, 86400),
        "submit_confirm": (10, 3600),
        "admin_login_ip": (5, 900),
        "admin_login_user": (5, 900),
    }
    for name, (_, window) in settings.RATE_LIMITS.items():  # type: ignore[attr-defined]
        assert len(name) <= ratelimit.MAX_SCOPE_LENGTH
        assert 86400 % window == 0


def test_decorator_rejects_unknown_or_missing_rules() -> None:
    with pytest.raises(ImproperlyConfigured, match="no_such_rule"):
        ratelimit.rate_limited("no_such_rule")
    with pytest.raises(ImproperlyConfigured):
        ratelimit.rate_limited()


@pytest.mark.django_db(transaction=True)
def test_decorated_view_answers_429_with_retry_after(settings: pytest.FixtureRequest) -> None:
    settings.RATE_LIMITS = {"burst": (2, 60), "hourly": (3, 3600)}  # type: ignore[attr-defined]
    calls: list[str] = []

    @ratelimit.rate_limited("burst", "hourly")
    def view(request: HttpRequest) -> HttpResponse:
        calls.append(request.META["REMOTE_ADDR"])
        return HttpResponse("ok")

    assert [view(request_from(CLIENT)).status_code for _ in range(3)] == [200, 200, 429]
    denied = view(request_from(CLIENT))
    assert isinstance(denied, HttpResponse)
    assert denied.status_code == 429
    assert 1 <= int(denied["Retry-After"]) <= 60
    assert denied["Cache-Control"] == "no-store"
    assert denied.content == b'{"error": "rate_limited"}'
    assert calls == [CLIENT, CLIENT]  # the view did not run for denied requests
    # A denied burst does not spend the hourly budget.
    assert RateLimitHit.objects.get(scope="hourly").count == 2
    # Another client is unaffected, and a spoofed header does not move the count.
    assert view(request_from("198.51.100.4")).status_code == 200
    assert view(request_from(CLIENT, **{"CF-Connecting-IP": "198.51.100.99"})).status_code == 429


# --- privacy ----------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_no_raw_address_is_stored_or_logged(caplog: pytest.LogCaptureFixture) -> None:
    ipv6 = "2001:db8:1:2::9"
    with caplog.at_level(logging.DEBUG):
        for address in (CLIENT, ipv6):
            identifier = ratelimit.client_ip(request_from(address))
            for _ in range(5):
                ratelimit.hit("submit_hour", identifier, 3, 3600, now=NOON)
    assert "rate limit exceeded scope=submit_hour" in caplog.text  # the denial is logged
    with connection.cursor() as cursor:
        cursor.execute("SELECT scope, key_hash, window_start, count FROM common_ratelimithit")
        stored = " ".join(str(value) for row in cursor.fetchall() for value in row)
    for secret in (CLIENT, ipv6, "2001:db8:1:2"):
        assert secret not in stored
        assert secret not in caplog.text
