"""HTTP views for the public jobs API (issue #542).

GET only. Invalid input is rejected before any cache read or database query.
Read failures return a generic 503; internal details stay in server logs.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.common import cachekeys
from apps.common.upsert import increment
from apps.stats.models import DailyStat

from .api_params import BadRequest, parse_listing_query
from .api_queries import build_listing, build_stats_and_facets, public_posting
from .models import Posting

logger = logging.getLogger(__name__)

JOBS_CACHE_CONTROL = "public, max-age=30, s-maxage=60, stale-while-revalidate=120"
STATS_CACHE_CONTROL = "public, max-age=60, s-maxage=300"
NO_STORE = "no-store"
_BOT_USER_AGENT_MARKERS = (
    "bot",
    "crawler",
    "spider",
    "slurp",
    "facebookexternalhit",
    "preview",
)


def _cache_get(key: str) -> Any | None:
    try:
        return cache.get(key)
    except OSError:
        logger.exception("jobs api cache read failed; treating as a miss")
        return None


def _cache_set(key: str, value: dict[str, Any], timeout: int) -> None:
    try:
        cache.set(key, value, timeout)
    except OSError:
        logger.exception("jobs api cache write failed; serving the fresh response")


def _bad_request(message: str) -> JsonResponse:
    response = JsonResponse({"error": message}, status=400)
    response["Cache-Control"] = NO_STORE
    return response


def _unavailable() -> JsonResponse:
    response = JsonResponse({"error": "Service unavailable"}, status=503)
    response["Cache-Control"] = NO_STORE
    return response


@require_GET
def jobs(request: HttpRequest) -> JsonResponse:
    try:
        query = parse_listing_query(request)
    except BadRequest as exc:
        return _bad_request(str(exc))

    key = cachekeys.listing_key(query.cache_params())
    body = _cache_get(key)
    if not isinstance(body, dict):
        try:
            body = build_listing(query, timezone.now())
        except DatabaseError:
            logger.exception("jobs api listing database error")
            return _unavailable()
        _cache_set(key, body, settings.CACHE_TTL["listing"])

    response = JsonResponse(body)
    response["Cache-Control"] = JOBS_CACHE_CONTROL
    return response


@require_GET
def stats(request: HttpRequest) -> JsonResponse:
    key = cachekeys.stats_key()
    body = _cache_get(key)
    if not isinstance(body, dict):
        try:
            body = build_stats_and_facets(timezone.now())
        except DatabaseError:
            logger.exception("jobs api stats database error")
            return _unavailable()
        _cache_set(key, body, settings.CACHE_TTL["stats"])

    response = JsonResponse(body)
    response["Cache-Control"] = STATS_CACHE_CONTROL
    return response


def _not_found() -> HttpResponse:
    response = HttpResponse("Not found", status=404)
    response["Cache-Control"] = NO_STORE
    return response


def _is_known_bot(request: HttpRequest) -> bool:
    agent = request.META.get("HTTP_USER_AGENT", "").lower()
    return any(marker in agent for marker in _BOT_USER_AGENT_MARKERS)


def _record_apply_click(request: HttpRequest, job_id: int) -> None:
    """Count an anonymous per-job daily apply click; never store identifiers."""
    if _is_known_bot(request):
        return
    try:
        increment(
            DailyStat,
            {"job_id": job_id, "date": timezone.localdate()},
            "apply_clicks",
        )
    except DatabaseError:
        logger.exception("jobs api apply click counter failed")


@require_GET
def out(request: HttpRequest, job_id: int) -> HttpResponse:
    """Redirect only to a validated stored posting URL; never fetch the target."""
    try:
        posting = public_posting(job_id)
    except DatabaseError:
        logger.exception("jobs api redirect database error")
        return _unavailable()
    if posting is None:
        return _not_found()

    if posting.apply_url_status in {
        Posting.ApplyUrlStatus.BROKEN,
        Posting.ApplyUrlStatus.BLOCKED,
    }:
        return _not_found()

    try:
        parsed = urlsplit(posting.apply_url)
    except ValueError:
        return _not_found()
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return _not_found()

    _record_apply_click(request, job_id)
    response = HttpResponseRedirect(posting.apply_url)
    response["Cache-Control"] = NO_STORE
    return response
