"""Health endpoints. ``/health`` must keep the ``python`` key: the deploy gate greps for it."""

import platform

import django
from django.conf import settings
from django.db import Error as DatabaseLayerError
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .freshness import freshness_report


def database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return False
    return True


def health(request: HttpRequest) -> JsonResponse:
    """Liveness plus database check. Never depends on sync freshness."""
    db_ok = database_ok()
    response = JsonResponse(
        {
            "status": "ok" if db_ok else "error",
            "python": platform.python_version(),
            "django": django.get_version(),
            "db": "ok" if db_ok else "error",
            "release": settings.RELEASE,
        },
        status=200 if db_ok else 503,
    )
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def freshness(request: HttpRequest) -> JsonResponse:
    """Data freshness and outbox backlog: 200 inside the limits, 503 outside them.

    For the outside monitor only. Nothing in a deploy reads it, so a stale source
    cannot fail one. A database error also answers 503, with no detail.
    """
    try:
        report, healthy = freshness_report(timezone.now())
    except DatabaseLayerError:  # DatabaseError and InterfaceError (connection lost)
        report, healthy = {"status": "error", "problems": ["database_error"]}, False
    response = JsonResponse(report, status=200 if healthy else 503)
    response["Cache-Control"] = "no-store"
    return response
