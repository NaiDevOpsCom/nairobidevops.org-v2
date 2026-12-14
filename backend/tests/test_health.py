import json

import pytest
from django.test import Client

from apps.catalog import views


@pytest.mark.parametrize(("db_ok", "status", "db"), [(True, 200, "ok"), (False, 503, "error")])
def test_health_keeps_python_key(
    monkeypatch: pytest.MonkeyPatch, db_ok: bool, status: int, db: str
) -> None:
    monkeypatch.setattr(views, "database_ok", lambda: db_ok)
    response = Client().get("/health")
    body = json.loads(response.content)
    assert response.status_code == status
    assert "python" in body  # the CI deploy gate greps for this key
    assert body["db"] == db
    assert response["Cache-Control"] == "no-store"


def test_root_redirects_to_jobs() -> None:
    response = Client().get("/")
    assert response.status_code == 302
    assert response["Location"] == "/jobs"
