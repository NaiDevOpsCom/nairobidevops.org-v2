"""Health endpoint. Must keep the ``python`` key: the deploy gate greps for it."""

import platform

import django
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, JsonResponse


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
