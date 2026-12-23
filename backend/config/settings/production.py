"""Staging and production settings. DEBUG is always off."""

from .base import *  # noqa: F403
from .base import RATELIMIT_MASTER_SECRET, SECRET_KEY, env_bool, env_str

if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set in staging and production")
if not RATELIMIT_MASTER_SECRET:
    raise RuntimeError("RATELIMIT_MASTER_SECRET must be set in staging and production")

DEBUG = False

# Deploy-security block (System Design section 8).
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = int(env_str("SECURE_HSTS_SECONDS", "300"))  # stage: 300, 1 week, 1 year
# Both stay off until every subdomain is confirmed HTTPS-only. Enable them per
# environment with these variables instead of editing code for the rollout.
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)

# Do NOT set SECURE_PROXY_SSL_HEADER until we have confirmed what Passenger
# forwards (Unverified, Task Plan L2): a wrong value causes redirect loops.
# Likewise the redirect stays off by default; Apache/Cloudflare handle HTTP->HTTPS.
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", False)
