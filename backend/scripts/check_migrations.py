"""Fail the build if a migration drops or renames anything (expand-then-contract).

Every migration must work with the PREVIOUS release, so an automatic code rollback is
always safe. Dropping or renaming a column, table or model happens in a later release,
after the release that stopped using it has been live for one deploy cycle.

A contract migration is allowed only when its file contains a line:

    # allow-contract: <reason, and the release that stopped using the thing>

Usage:  python scripts/check_migrations.py [apps_dir]      (exit 1 on violations)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

OPERATIONS = re.compile(
    r"migrations\.(RemoveField|DeleteModel|RenameField|RenameModel|AlterModelTable)\("
)
RAW_SQL = re.compile(
    r"\b(DROP\s+(COLUMN|TABLE)|RENAME\s+(COLUMN|TABLE|TO)|CHANGE\s+COLUMN)\b", re.IGNORECASE
)
# ``CHANGE old_name new_name ...`` without the COLUMN keyword is rare in Django
# migrations (RenameField is caught by OPERATIONS above) and a fully optional
# COLUMN would flag the English word "change" in docstrings, so COLUMN stays
# required here to keep the gate free of false positives.
ALLOW = re.compile(r"^\s*#\s*allow-contract:\s*\S+", re.MULTILINE)


def find_violations(apps_dir: Path) -> list[str]:
    violations: list[str] = []
    for path in sorted(apps_dir.glob("*/migrations/0*.py")):
        text = path.read_text(encoding="utf-8")
        if ALLOW.search(text):
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if line.lstrip().startswith("#"):
                continue
            if OPERATIONS.search(line) or RAW_SQL.search(line):
                violations.append(f"{path}:{number}: {line.strip()}")
    return violations


def main() -> int:
    apps_dir = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "apps"
    )
    violations = find_violations(apps_dir)
    for violation in violations:
        print(f"contract change without '# allow-contract: <reason>': {violation}")
    if violations:
        print("Migrations must be expand-only. See System Design v2.1, section 7.")
        return 1
    print("migrations: expand-only OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
