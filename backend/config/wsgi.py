"""WSGI entry point (local gunicorn-style use and Passenger via passenger_wsgi.py)."""

from config.bootstrap import bootstrap

bootstrap()

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
