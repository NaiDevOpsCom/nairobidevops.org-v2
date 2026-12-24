"""Database-backed rate limiting with keyed, daily-rotating hashes.

Passenger workers share no memory and the host has no Redis, so the counters live in
MySQL (``RateLimitHit``) and are only ever changed through the atomic upsert in
``apps.common.upsert``.

The stored key is ``HMAC-SHA256(daily_key, identifier)`` where
``daily_key = HMAC-SHA256(master_secret, utc_date)``. A plain hash of an IPv4 address
can be reversed by trying all four billion of them; a keyed hash cannot, and because
the key changes every UTC day, yesterday's hashes cannot be linked to today's.

Rules for callers:

* Never store or log the raw identifier. Pass it to ``hit`` and keep nothing else.
* Windows are fixed, aligned to the UTC clock, and must divide a day evenly, so a
  window never straddles the midnight key rotation.
* Call ``hit`` outside ``transaction.atomic()`` where possible: a rollback would undo
  the count, and the row lock is held until the transaction ends.
* For a limit that counts failures only (admin login), ``hit`` before the attempt and
  ``release`` after a success. ``check`` reads the budget but reserves nothing, so it
  must not be the gate.

System Design v2.1 section 8 (Rate limiting), Task Plan v3.1 L4a.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache, wraps
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models, transaction
from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.utils import timezone

from apps.common.models import RateLimitHit
from apps.common.upsert import increment

logger = logging.getLogger(__name__)

DAY_SECONDS = 24 * 60 * 60
RETENTION = timedelta(hours=24)
PURGE_BATCH_SIZE = 500  # short transactions (System Design section 10)
MAX_SCOPE_LENGTH = 40  # RateLimitHit.scope
# Shared bucket for requests whose peer address is missing or malformed. They are
# limited together instead of escaping the limit.
UNKNOWN_CLIENT = "unknown"

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True)
class Outcome:
    """Result of a rate-limit check.

    ``remaining`` is the budget left in the current window. ``retry_after`` is the
    number of seconds until that window ends and the budget is restored.
    """

    allowed: bool
    remaining: int
    retry_after: int


# --- key derivation ---------------------------------------------------------------


def _daily_key(day: date) -> bytes:
    secret = settings.RATELIMIT_MASTER_SECRET
    if not secret:
        raise ImproperlyConfigured("RATELIMIT_MASTER_SECRET must be set to use rate limiting")
    return hmac.new(secret.encode(), day.isoformat().encode(), hashlib.sha256).digest()


def key_hash(identifier: str, day: date) -> str:
    """Return the 64-character hex key stored for ``identifier`` on UTC date ``day``."""
    return hmac.new(_daily_key(day), identifier.encode(), hashlib.sha256).hexdigest()


# --- counting ---------------------------------------------------------------------


def _aware(now: datetime | None) -> datetime:
    """Return ``now`` (default: the current time), refusing a naive value.

    A naive datetime would be read as server-local time and put the window and the
    daily key on the wrong side of UTC midnight.
    """
    if now is None:
        return timezone.now()
    if timezone.is_naive(now):
        raise ValueError("now must be timezone-aware")
    return now


def _window(now: datetime, window: int) -> tuple[datetime, int]:
    """Return the start of the window containing ``now`` and the seconds until it ends."""
    if window <= 0 or DAY_SECONDS % window:
        raise ValueError(f"window must divide a day evenly, got {window} seconds")
    timestamp = int(now.timestamp())
    start = timestamp - timestamp % window
    return datetime.fromtimestamp(start, UTC), start + window - timestamp


def _lookup(scope: str, identifier: str, window: int, now: datetime) -> dict[str, Any]:
    if not scope or len(scope) > MAX_SCOPE_LENGTH:
        raise ValueError(f"scope must be 1 to {MAX_SCOPE_LENGTH} characters")
    start, _ = _window(now, window)
    return {"scope": scope, "key_hash": key_hash(identifier, start.date()), "window_start": start}


def hit(
    scope: str, identifier: str, limit: int, window: int, *, now: datetime | None = None
) -> Outcome:
    """Count one event for ``identifier`` in ``scope`` and say whether it is within ``limit``.

    ``identifier`` is the client address from ``client_ip`` (or a username for the
    per-username admin limit). ``window`` is in seconds. The event is counted even when
    it is denied, so a client that keeps hammering stays blocked until the window ends.
    """
    current = _aware(now)
    lookup = _lookup(scope, identifier, window, current)
    # One transaction: the upsert takes the row lock and keeps it until commit, so
    # the read returns this caller's own count and never one that a concurrent
    # worker has already pushed higher. Exactly ``limit`` callers are allowed.
    with transaction.atomic():
        increment(RateLimitHit, lookup, "count")
        count = RateLimitHit.objects.values_list("count", flat=True).get(**lookup)
    if count == limit + 1:  # log the first denial only, and never the identifier
        logger.warning("rate limit exceeded scope=%s key=%s", scope, lookup["key_hash"][:8])
    return Outcome(count <= limit, max(limit - count, 0), _window(current, window)[1])


def check(
    scope: str, identifier: str, limit: int, window: int, *, now: datetime | None = None
) -> Outcome:
    """Report the budget without counting anything. For display, not for enforcement.

    ``allowed`` means one more ``hit`` would still be allowed at the moment of the
    read. Nothing is reserved, so several concurrent requests can all see ``allowed``;
    gate on ``hit`` (with ``release`` where successes must not count).
    """
    current = _aware(now)
    lookup = _lookup(scope, identifier, window, current)
    count = RateLimitHit.objects.filter(**lookup).values_list("count", flat=True).first() or 0
    return Outcome(count < limit, max(limit - count, 0), _window(current, window)[1])


def release(scope: str, identifier: str, window: int, *, now: datetime | None = None) -> bool:
    """Give back one ``hit`` in the current window. Returns whether a count was returned.

    For limits that count failures only: every attempt reserves budget with ``hit``
    first, so concurrent attempts cannot exceed the limit, and a successful attempt
    returns its reservation here. The decrement is one atomic statement and never
    takes the count below zero.

        outcome = hit("admin_login_ip", ip, limit, window)
        if not outcome.allowed:
            return too_many_requests(outcome)
        if credentials_are_valid:
            release("admin_login_ip", ip, window)
    """
    lookup = _lookup(scope, identifier, window, _aware(now))
    updated = RateLimitHit.objects.filter(count__gt=0, **lookup).update(count=models.F("count") - 1)
    return updated == 1


def reset(scope: str, identifier: str, *, now: datetime | None = None) -> int:
    """Clear today's counters for ``identifier`` in ``scope``. Returns the rows deleted.

    Older rows cannot be matched (the key has rotated) and are already outside every
    window, so they are left for ``purge_expired``.
    """
    day = _aware(now).astimezone(UTC).date()
    deleted, _ = RateLimitHit.objects.filter(
        scope=scope, key_hash=key_hash(identifier, day)
    ).delete()
    return deleted


def purge_expired(*, now: datetime | None = None, batch_size: int = PURGE_BATCH_SIZE) -> int:
    """Delete counters older than 24 hours, in small batches. Returns the rows deleted.

    For the nightly ``purge_old`` command (L14B), which does not exist yet: until it
    does, nothing calls this on a schedule.
    """
    cutoff = _aware(now) - RETENTION
    total = 0
    while True:
        ids = list(
            RateLimitHit.objects.filter(window_start__lt=cutoff).values_list("pk", flat=True)[
                :batch_size
            ]
        )
        if not ids:
            return total
        deleted, _ = RateLimitHit.objects.filter(pk__in=ids).delete()
        total += deleted


# --- client address ---------------------------------------------------------------


@lru_cache(maxsize=4)
def _networks(ranges: tuple[str, ...]) -> tuple[IPNetwork, ...]:
    return tuple(ipaddress.ip_network(item) for item in ranges)


def _parse_ip(value: str | None) -> IPAddress | None:
    try:
        address = ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _is_cloudflare(address: IPAddress) -> bool:
    return any(address in network for network in _networks(tuple(settings.CLOUDFLARE_IP_RANGES)))


def client_ip(request: HttpRequest) -> str:
    """Return the address to rate-limit this request by.

    That is ``REMOTE_ADDR``. ``CF-Connecting-IP`` is used instead only when the peer
    itself is inside Cloudflare's published ranges: the origin stays directly
    reachable, so anyone else can send that header and it must be ignored.

    An IPv6 client is reduced to its /64, because one subscriber controls the whole
    prefix and could otherwise use a fresh address for every request.
    """
    peer = _parse_ip(request.META.get("REMOTE_ADDR"))
    if peer is None:
        return UNKNOWN_CLIENT
    address = peer
    if _is_cloudflare(peer):
        address = _parse_ip(request.headers.get("CF-Connecting-IP")) or peer
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


# --- views ------------------------------------------------------------------------


def too_many_requests(outcome: Outcome) -> JsonResponse:
    """The 429 response for a denied request, with ``Retry-After`` in seconds."""
    response = JsonResponse({"error": "rate_limited"}, status=429)
    response["Retry-After"] = str(outcome.retry_after)
    response["Cache-Control"] = "no-store"
    return response


def limit_for(name: str) -> tuple[int, int]:
    """Return ``(limit, window_seconds)`` for a rule named in ``settings.RATE_LIMITS``."""
    try:
        limit, window = settings.RATE_LIMITS[name]
    except KeyError:
        raise ImproperlyConfigured(f"Unknown rate limit {name!r}: add it to RATE_LIMITS") from None
    return limit, window


def rate_limited(
    *names: str,
) -> Callable[[Callable[..., HttpResponseBase]], Callable[..., HttpResponseBase]]:
    """Limit a view per client address by the named ``settings.RATE_LIMITS`` rules.

    Each rule name is also its scope. Rules are applied in order and the first one that
    is exhausted answers 429 with ``Retry-After``; the view does not run.

        @rate_limited("submit_hour", "submit_day")
        def submit(request): ...
    """
    if not names:
        raise ImproperlyConfigured("rate_limited() needs at least one rule name")
    for name in names:
        limit_for(name)  # fail at import time on a typo, not on the first request

    def decorator(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            identifier = client_ip(request)
            for name in names:
                limit, window = limit_for(name)
                outcome = hit(name, identifier, limit, window)
                if not outcome.allowed:
                    return too_many_requests(outcome)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
