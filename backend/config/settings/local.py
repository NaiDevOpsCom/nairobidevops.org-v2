"""Local development settings."""

from .base import *  # noqa: F403
from .base import env_str

DEBUG = True
SECRET_KEY = env_str("DJANGO_SECRET_KEY") or "insecure-local-only-key-not-for-deployment"
RATELIMIT_MASTER_SECRET = (
    env_str("RATELIMIT_MASTER_SECRET") or "insecure-local-only-ratelimit-secret-not-for-deployment"
)

# Seed-data API used while the real collectors/pipeline are being built (L11).
JOBS_API_STUB_ENABLED = True

# Print outgoing mail to the terminal unless .env.local names another backend.
EMAIL_BACKEND = env_str("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
