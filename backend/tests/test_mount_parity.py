"""L3: Django sees paths without /job but generates URLs with it."""

from collections.abc import Iterator

import pytest
from django.conf import settings
from django.urls import reverse, set_script_prefix


@pytest.fixture
def job_prefix() -> Iterator[None]:
    """What Passenger (SCRIPT_NAME=/job) or FORCE_SCRIPT_NAME does for a request."""
    set_script_prefix("/job/")
    yield
    set_script_prefix("/")


@pytest.mark.usefixtures("job_prefix")
def test_generated_urls_carry_the_job_prefix() -> None:
    assert reverse("health") == "/job/health"
    assert settings.STATIC_URL == "/job/static/"


def test_urlconf_itself_has_no_prefix() -> None:
    """Routes are matched WITHOUT /job, exactly as on the server."""
    from django.test import Client

    assert Client().get("/health").status_code in {200, 503}
    assert Client().get("/job/health").status_code == 404


def test_dev_static_route_serves_admin_css() -> None:
    """Local dev serves /static/... (from /job/static/...) like Apache on the server."""
    from django.test import Client, override_settings

    with override_settings(DEBUG=True):
        response = Client().get("/static/admin/css/base.css")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/css")


def test_static_route_is_off_with_debug_false() -> None:
    """In production Apache serves /job/static/*; Django never does."""
    from django.test import Client, override_settings

    with override_settings(DEBUG=False):
        response = Client().get("/static/admin/css/base.css")
    assert response.status_code == 404
