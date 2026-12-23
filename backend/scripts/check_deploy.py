"""Fail the gate on unexpected Django deploy-security warnings.

Run as part of ``make gate`` with production settings. The three deliberate
warnings documented in System Design section 8 are allowed (W005, W021, W008);
W009 is allowed only when the placeholder secret key is used. Any other warning
or error fails the gate.

Usage:  python scripts/check_deploy.py        (exit 1 on unexpected issues)
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from pathlib import Path

from django.core.checks import WARNING, CheckMessage

ALLOWED_WARNING_IDS = frozenset({"security.W005", "security.W021", "security.W008"})
PLACEHOLDER_SECRET_KEY = "deploy-check-placeholder-not-a-real-secret"  # noqa: S105
PLACEHOLDER_WARNING_ID = "security.W009"

# Direct script execution (``python scripts/check_deploy.py``) has scripts/ on
# sys.path, not backend/; add it so ``config`` imports like manage.py does.
_BACKEND_DIR = str(Path(__file__).resolve().parent.parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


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
    os.environ.setdefault("DJANGO_SECRET_KEY", PLACEHOLDER_SECRET_KEY)
    os.environ.setdefault("ALLOWED_HOSTS", "nairobidevops.org")
    os.environ.setdefault("FORCE_SCRIPT_NAME", "/job")

    from config.bootstrap import bootstrap

    bootstrap()

    import django

    django.setup()

    from django.core import checks

    messages = checks.run_checks(include_deployment_checks=True)
    placeholder_key = os.environ.get("DJANGO_SECRET_KEY") == PLACEHOLDER_SECRET_KEY
    unexpected = unexpected_issues(messages, placeholder_key=placeholder_key)
    if unexpected:
        print("deploy check: unexpected issues:", file=sys.stderr)
        for issue in unexpected:
            print(f"  {issue.id or '?'}: {issue.msg}", file=sys.stderr)
        return 1
    print("deploy check: only documented deliberate warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
