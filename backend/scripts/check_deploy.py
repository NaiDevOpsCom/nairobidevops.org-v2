"""Run ``manage.py check --deploy`` against production settings and judge the result.

Django exits 0 on warnings, so a new security warning would pass unnoticed. This
wrapper fails on any finding that is not in ``EXPECTED``: the warnings we stage in
deliberately (see the README, "Quality gates"). Remove an entry here in the same
change that turns the setting on.

It fails closed: the number of issues Django reports must equal the number of expected
findings recognised, so a finding with no id, or in a format this script does not
know, is a failure and never a silent pass.

The secrets are generated for this run only, so no real one is needed and the weak-key
warning (W009) cannot hide a real problem. The check does not open a database
connection.

Usage:  python scripts/check_deploy.py      (exit 1 on an unexpected finding)
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess  # nosec B404 - used once below with a fixed argument list
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent

EXPECTED = {
    "security.W005": "HSTS include-subdomains: off until every subdomain is HTTPS-only",
    "security.W008": "SSL redirect: off until we confirm what Passenger forwards",
    "security.W021": "HSTS preload: off until include-subdomains is on",
}

# "System check identified no issues (0 silenced)." / "... identified 3 issues (...)."
SUMMARY = re.compile(r"^System check identified (no|\d+) issues? \(", re.MULTILINE)
# Django prints one finding per line as "<object>: (<id>) <message>" or, for a check
# with no id, "<object>: <message>". Hints follow on tab-indented lines.
FINDING = re.compile(r": \S")
SUMMARY_PREFIX = "System check identified"


def _finding_lines(output: str) -> list[str]:
    """Lines that report a finding: not indented, not the summary, "<object>: <text>"."""
    return [
        line
        for line in output.splitlines()
        if line
        and not line[0].isspace()
        and not line.startswith(SUMMARY_PREFIX)
        and FINDING.search(line)
    ]


def _is_expected(line: str) -> bool:
    return any(f": ({check}) " in line for check in EXPECTED)


def unexpected_findings(output: str) -> list[str]:
    """Return a description of everything in ``output`` that should fail the gate."""
    summary = SUMMARY.search(output)
    if summary is None:
        return ["no 'System check identified ...' summary line in the output"]
    total = 0 if summary[1] == "no" else int(summary[1])
    findings = _finding_lines(output)
    unexpected = [line for line in findings if not _is_expected(line)]
    accepted = len(findings) - len(unexpected)
    if not unexpected and accepted != total:
        # Something was reported in a form this script does not recognise.
        return [f"Django reported {total} issue(s) but {accepted} were recognised as expected"]
    return unexpected


def run_deploy_check() -> tuple[int, str]:
    """Run the deploy check in a child process with production settings."""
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
    # Safe: the argument list is fixed, no shell is involved, and nothing in it
    # comes from user input. The interpreter is the one running this script.
    result = subprocess.run(  # nosec B603
        [sys.executable, "manage.py", "check", "--deploy"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def main() -> int:
    """Print Django's output and return the exit status for the gate."""
    status, output = run_deploy_check()
    print(output.strip())
    if status != 0:
        print(f"check-deploy: manage.py check --deploy exited {status}")
        return 1
    unexpected = unexpected_findings(output)
    if unexpected:
        print("check-deploy: FAILED, unexpected findings:")
        for line in unexpected:
            print(f"  {line}")
        return 1
    print("check-deploy: OK (only the expected staged warnings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
