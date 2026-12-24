"""Cache keys, the global cache version and the rule for what may be cached.

The cache is Django's file-based backend in a directory shared by every Passenger
worker (``settings.CACHE_DIR``). Nothing is ever deleted key by key. Every key
contains a global version, and ``bump_version()`` replaces that version, so all
earlier entries stop being found and are left to expire or be culled.

The version is a random token, not a counter, and it is stored in the cache itself:

* If the token is lost (the backend culls entries at random when it is full, or the
  directory is wiped), a new one is generated. Losing it therefore invalidates the
  cache; it can never bring old entries back, which a counter restarting at 1 could.
* If the cache directory cannot be read or written, the helpers log the error and
  behave as if every lookup missed. A broken cache must not break a page or a sync.

System Design v2.1 section 9, Task Plan v3.1 L4a and L11.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import HttpRequest, QueryDict
from django.http.response import HttpResponseBase

logger = logging.getLogger(__name__)

PREFIX = "ndc"
VERSION_KEY = f"{PREFIX}:cache-version"

# The listing API's parameters (System Design section 9, "Query and write limits").
# Keep these in step with the API: a parameter missing here is left out of the key,
# and two different responses would then share one cache entry.
LISTING_MULTI = frozenset({"track", "role_type", "location_type", "eligibility"})
LISTING_SINGLE = frozenset({"q", "experience", "posted_within", "sort", "page", "per_page"})
LISTING_INTEGERS = frozenset({"page", "per_page"})
LISTING_DEFAULTS: Mapping[str, str] = MappingProxyType(
    {"sort": "newest", "page": "1", "per_page": "20"}
)
LISTING_MAX_Q = 100


# --- version ----------------------------------------------------------------------


def _new_token() -> str:
    return secrets.token_hex(8)


def current_version() -> str:
    """Return the global cache version, creating it if it does not exist yet."""
    try:
        version = cache.get(VERSION_KEY)
        if isinstance(version, str) and version:
            return version
        # add() keeps a token another worker stored a moment ago; reading it back
        # makes both workers settle on the same one.
        cache.add(VERSION_KEY, _new_token(), timeout=None)
        version = cache.get(VERSION_KEY)
        if isinstance(version, str) and version:
            return version
    except OSError:
        logger.exception("cache version could not be read; treating the cache as empty")
    return _new_token()  # matches nothing stored, so every lookup misses


def bump_version() -> str:
    """Invalidate every cached entry by replacing the global version.

    Call it after a sync that changed a job, after expiry, and after an admin edit.
    Saving or deleting a ``Job`` through the ORM does this already (see
    ``apps.catalog.signals``); code that changes jobs with ``QuerySet.update()`` or
    ``bulk_*`` sends no signal and must call ``bump_version_on_commit()`` itself.

    Never raises. If the new version cannot be written (a full disk or quota), the
    old one is deleted instead, which invalidates just the same and needs no space.
    Only when that fails too does the old version stay in force, and the error is
    logged; entries then live until their own timeout, at most ten minutes.
    """
    token = _new_token()
    try:
        cache.set(VERSION_KEY, token, timeout=None)
    except OSError:
        logger.exception("cache version could not be written; deleting it instead")
        try:
            cache.delete(VERSION_KEY)
        except OSError:
            logger.exception("cache version could not be bumped: stale entries remain")
    return token


def bump_version_on_commit(using: str | None = None) -> None:
    """Bump the version once the current transaction commits (now, if there is none).

    Bumping inside a transaction would let another worker re-cache the old rows
    under the new version before the change is visible to it.

    Inside one transaction the bump is scheduled once however often this is called,
    so a sync that saves a thousand jobs rotates the version once.
    """
    connection = transaction.get_connection(using)
    if connection.in_atomic_block and any(
        entry[1] is bump_version for entry in connection.run_on_commit
    ):
        return  # already scheduled; a rollback removes the entry, so this stays true
    transaction.on_commit(bump_version, using=using)


# --- keys -------------------------------------------------------------------------


def make_key(namespace: str, *parts: str) -> str:
    """Return ``ndc:<version>:<namespace>:<digest of parts>``.

    The parts are hashed, so the key has a fixed length and is safe for any backend
    whatever the parts contain. Each part is length-prefixed, so no two different
    lists of parts can produce the same input to the hash.
    """
    framed = "".join(f"{len(part)}:{part}" for part in parts)
    digest = hashlib.sha256(framed.encode()).hexdigest()[:32]
    return f"{PREFIX}:{current_version()}:{namespace}:{digest}"


def job_page_key(slug: str) -> str:
    """Key for the server-rendered page ``/job/<slug>``."""
    return make_key("job-page", slug)


def stats_key(name: str = "stats") -> str:
    """Key for ``/job/api/stats`` and the facet counts."""
    return make_key("stats", name)


def listing_key(params: QueryDict | Mapping[str, str]) -> str:
    """Key for ``/job/api/jobs``, from the request's query parameters.

    Validate first. A request the API rejects (an unknown ``sort``, too many filter
    values) must get its 400 before any cache lookup: normalisation drops empty and
    unknown input, so an invalid request can reduce to the key of a valid one. Where
    the API clamps a value (``per_page=1000`` becomes 50), pass the effective values
    so both requests share an entry.
    """
    return make_key("listing", normalise_query(params))


def normalise_query(
    params: QueryDict | Mapping[str, str],
    *,
    multi: Collection[str] = LISTING_MULTI,
    single: Collection[str] = LISTING_SINGLE,
    integers: Collection[str] = LISTING_INTEGERS,
    defaults: Mapping[str, str] = LISTING_DEFAULTS,
) -> str:
    """Reduce query parameters to one canonical string.

    Requests that must get the same response get the same string:

    * parameter order does not matter, and neither does the order of the values in
      a comma-separated filter (``track=core,qa`` equals ``track=qa,core``);
    * unknown parameters are dropped, as the API ignores them. Without this, anyone
      could fill the disk by adding a random parameter to every request;
    * empty values and values equal to the API default are dropped;
    * ``q`` is trimmed, cut to the API's limit and lower-cased, in the API's own
      order; integers lose leading zeros.

    It does not validate, and it does not know which values the API treats as equal
    beyond the rules above. See ``listing_key``.

    When a parameter is repeated the last value wins, as in ``QueryDict.get``.
    """
    normalised: dict[str, str] = {}
    for name in sorted(set(multi) | set(single)):
        value = (params.get(name) or "").strip()
        if name in multi:
            value = ",".join(sorted({item.strip() for item in value.split(",") if item.strip()}))
        elif name in integers:
            value = _canonical_int(value)
        elif name == "q":
            value = value[:LISTING_MAX_Q].lower()  # trimmed above, as the API does
        if value and value != defaults.get(name):
            normalised[name] = value
    return urlencode(normalised)


def _canonical_int(value: str) -> str:
    try:
        return str(int(value))
    except ValueError:
        return value  # the API answers 400, and a 400 is never cached


# --- what may be cached -------------------------------------------------------------

_NEVER_SHARED = ("private", "no-store", "no-cache")
# The keys are built from the URL alone, so a response that varies on any other
# request header cannot share an entry. Compression is applied after the cache.
_VARY_ALLOWED = frozenset({"accept-encoding"})


def is_cacheable(request: HttpRequest, response: HttpResponseBase) -> bool:
    """Say whether ``response`` may be stored in the shared cache.

    Only a complete, successful answer to a GET that is the same for every visitor.
    A response that sets a cookie is never cached: it would hand one visitor's
    cookie, such as a session or CSRF token, to everyone after them. Nor is one that
    varies on a request header (``Cookie``, ``Authorization``, ``*``), since the
    keys do not include headers. HEAD is refused so a bodyless answer can never be
    stored under the key a GET reads.
    """
    if request.method != "GET" or response.status_code != 200:
        return False
    if getattr(response, "streaming", False):
        return False
    if response.cookies or response.has_header("Set-Cookie"):
        return False
    vary = {item.strip().lower() for item in response.get("Vary", "").split(",") if item.strip()}
    if not vary <= _VARY_ALLOWED:
        return False
    cache_control = response.get("Cache-Control", "").lower()
    return not any(directive in cache_control for directive in _NEVER_SHARED)


# --- disk and inode use -------------------------------------------------------------


@dataclass(frozen=True)
class CacheUsage:
    """What the cache directory holds. Each entry is one file, so one inode."""

    entries: int
    bytes: int
    max_entries: int


def cache_usage() -> CacheUsage:
    """Count the entries and bytes in the cache directory, for ``rollup_stats``.

    Shared hosting counts files (inodes) as well as bytes, and running out of either
    looks like random failures. The backend culls at ``MAX_ENTRIES``, so ``entries``
    staying near ``max_entries`` means the limit, not the disk, is evicting pages.
    """
    max_entries = int(settings.CACHES["default"].get("OPTIONS", {}).get("MAX_ENTRIES", 300))
    entries = size = 0
    try:
        for path in Path(settings.CACHE_DIR).glob("*.djcache"):
            try:
                size += path.stat().st_size
            except OSError:  # removed by another worker between listing and stat
                continue
            entries += 1
    except OSError:
        logger.exception("cache directory could not be read")
    return CacheUsage(entries=entries, bytes=size, max_entries=max_entries)
