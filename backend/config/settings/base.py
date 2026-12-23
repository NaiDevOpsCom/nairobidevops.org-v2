"""Settings shared by every environment."""

from __future__ import annotations

import os
from typing import Any

from config.bootstrap import BASE_DIR, bootstrap

# Idempotent. Guarantees env loading and the PyMySQL shim for every entry point
# that imports settings (pytest, mypy's Django plugin), not just manage.py and WSGI.
bootstrap()


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env_str(name, default).split(",") if item.strip()]


DJANGO_ENV = env_str("DJANGO_ENV", "local")
SECRET_KEY = env_str("DJANGO_SECRET_KEY")
DEBUG = False  # local.py turns it on. Staging and production never do.
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")

# Mount parity (Task Plan L3). On the server Passenger supplies SCRIPT_NAME=/job
# and this stays empty. Locally the Vite proxy strips /job, so we add it back.
FORCE_SCRIPT_NAME = env_str("FORCE_SCRIPT_NAME") or None

# Secret admin path segment, served at /job/<ADMIN_PATH>/.
ADMIN_PATH = env_str("ADMIN_PATH", "admin-change-me").strip("/")

RELEASE = env_str("RELEASE", "local")

# TEMPORARY (L11/L12): the seed-data job API is a development aid. It is on in
# local settings only; staging and production must opt in explicitly.
JOBS_API_STUB_ENABLED = env_bool("JOBS_API_STUB_ENABLED", False)

# Rate limiting (System Design section 8, apps.common.ratelimit). The master secret
# keys the daily HMAC of client addresses; it lives in the env file only.
RATELIMIT_MASTER_SECRET = env_str("RATELIMIT_MASTER_SECRET")

# Rule name (also the stored scope) -> (limit, window in seconds). A window must
# divide a day evenly. Admin login rules count failures only.
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "submit_hour": (3, 60 * 60),
    "submit_day": (10, 24 * 60 * 60),
    "submit_confirm": (10, 60 * 60),
    "admin_login_ip": (5, 15 * 60),
    "admin_login_user": (5, 15 * 60),
}

# Cloudflare's published ranges (https://www.cloudflare.com/ips/, checked 2026-12-23).
# CF-Connecting-IP is trusted only when the peer address is inside one of these.
CLOUDFLARE_IP_RANGES: tuple[str, ...] = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.common",
    "apps.sources",
    "apps.ingest",
    "apps.catalog",
    "apps.notify",
    "apps.stats",
    "apps.submissions",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# MySQL 8.0, utf8mb4, strict mode on every connection (Task Plan L2, S6).
DATABASES: dict[str, dict[str, Any]] = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": env_str("DB_NAME", "ndc_jobs_local"),
        "USER": env_str("DB_USER"),
        "PASSWORD": env_str("DB_PASSWORD"),
        "HOST": env_str("DB_HOST", "127.0.0.1"),
        "PORT": env_str("DB_PORT", "3306"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# Relative on purpose: Django prefixes it with SCRIPT_NAME, giving /job/static/
# both on the server (Passenger) and locally (FORCE_SCRIPT_NAME).
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 8 * 60 * 60  # 8-hour admin session (System Design section 8)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
