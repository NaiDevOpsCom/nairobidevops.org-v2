"""Fail the gate on unexpected Django deploy-security warnings.

Run as part of ``make gate`` with production settings. The three deliberate
warnings documented in System Design section 8 are allowed (W005, W021, W008).
When no real secret key is configured, a short random fallback key is generated
at runtime; W009 is allowed only for that fallback. Any other warning or error
fails the gate. A missing ``RATELIMIT_MASTER_SECRET`` is also filled with a
throwaway value, because production settings will not load without one.

Usage:  python scripts/check_deploy.py        (exit 1 on unexpected issues)
"""

from __future__ import annotations

import os
import secrets
import sys
from collections.abc import Iterable
from pathlib import Path

from django.core.checks import WARNING, CheckMessage

ALLOWED_WARNING_IDS = frozenset({"security.W005", "security.W021", "security.W008"})
PLACEHOLDER_WARNING_ID = "security.W009"

# Direct script execution (``python scripts/check_deploy.py``) has scripts/ on
# sys.path, not backend/; add it so ``config`` imports like manage.py does.
_BACKEND_DIR = str(Path(__file__).resolve().parent.parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


def generate_fallback_secret_key() -> str:
    """Return a short random value used only when no secret key is configured.

    It is deliberately too short for Django's W009 check, which is allowed only
    when this fallback is in use. It is not a real secret and is never stored.
    """
    return secrets.token_hex(16)


def unexpected_issues(
    messages: Iterable[CheckMessage], *, placeholder_key: bool
) -> list[CheckMessage]:
    allowed = set(ALLOWED_WARNING_IDS)
    if placeholder_key:
        allowed.add(PLACEHOLDER_WARNING_ID)
    return [
        message
        for message in messages
        if message.level >= WARNING and not (message.level == WARNING and message.id in allowed)
    ]


def main() -> int:
    os.environ["DJANGO_ENV"] = "production"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

    from config.bootstrap import bootstrap

    # Load ENV_FILE/.env.local before deciding whether a fallback key is needed,
    # so a real key from the env file is what production settings and checks see.
    bootstrap()

    os.environ.setdefault("ALLOWED_HOSTS", "nairobidevops.org")
    os.environ.setdefault("FORCE_SCRIPT_NAME", "/job")
    # Production settings refuse to load without the rate-limit secret. The check is
    # about Django's deploy warnings, not about this value, so CI and a developer
    # machine get a throwaway one. A configured value is left alone.
    if not os.environ.get("RATELIMIT_MASTER_SECRET", "").strip():
        os.environ["RATELIMIT_MASTER_SECRET"] = secrets.token_urlsafe(48)
    used_fallback_key = not os.environ.get("DJANGO_SECRET_KEY", "").strip()
    if used_fallback_key:
        os.environ["DJANGO_SECRET_KEY"] = generate_fallback_secret_key()

    import django

    django.setup()

    from django.core import checks

    messages = checks.run_checks(include_deployment_checks=True)
    unexpected = unexpected_issues(messages, placeholder_key=used_fallback_key)
    if unexpected:
        print("deploy check: unexpected issues:", file=sys.stderr)
        for issue in unexpected:
            print(f"  {issue.id or '?'}: {issue.msg}", file=sys.stderr)
        return 1
    print("deploy check: only documented deliberate warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
