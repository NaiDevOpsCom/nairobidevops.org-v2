"""Run ``manage.py check --deploy`` against production settings and judge the result.

Django exits 0 on warnings, so a new security warning would pass unnoticed. This
wrapper fails on any finding that is not in ``EXPECTED``: the warnings we stage in
deliberately (see the README, "Quality gates"). Remove an entry here in the same
change that turns the setting on.

The secrets are generated for this run only, so no real one is needed and the weak-key
warning (W009) cannot hide a real problem. The check does not open a database
connection.

Usage:  python scripts/check_deploy.py      (exit 1 on an unexpected finding)
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent

EXPECTED = {
    "security.W005": "HSTS include-subdomains: off until every subdomain is HTTPS-only",
    "security.W008": "SSL redirect: off until we confirm what Passenger forwards",
    "security.W021": "HSTS preload: off until include-subdomains is on",
}

FINDING = re.compile(r"\(([a-z_]+\.[A-Z]\d{3})\)")


def unexpected_findings(output: str) -> list[str]:
    """Return the check ids in ``output`` that are not expected, sorted and unique."""
    return sorted(set(FINDING.findall(output)) - set(EXPECTED))


def run_deploy_check() -> tuple[int, str]:
    env = {
        **os.environ,
        # Pin the selector module: an inherited DJANGO_SETTINGS_MODULE (pytest sets
        # one) would otherwise load local settings and check the wrong thing.
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "DJANGO_ENV": "production",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "RATELIMIT_MASTER_SECRET": secrets.token_urlsafe(64),
        "ALLOWED_HOSTS": "nairobidevops.org",
        "FORCE_SCRIPT_NAME": "/job",
    }
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def main() -> int:
    status, output = run_deploy_check()
    print(output.strip())
    if status != 0:
        print(f"check-deploy: manage.py check --deploy exited {status}")
        return 1
    unexpected = unexpected_findings(output)
    if unexpected:
        print(f"check-deploy: unexpected findings: {', '.join(unexpected)}")
        return 1
    print("check-deploy: OK (only the expected staged warnings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
