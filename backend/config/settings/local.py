"""Local development settings."""

from .base import *  # noqa: F403
from .base import env_str

DEBUG = True
SECRET_KEY = env_str("DJANGO_SECRET_KEY") or "insecure-local-only-key-not-for-deployment"

# Seed-data API used while the real collectors/pipeline are being built (L11).
JOBS_API_STUB_ENABLED = True
