#!/usr/bin/env bash
# Backend security scan (Python dependencies and source).
#
# Run from anywhere; the script changes to the repository root first.
# Uses the existing project virtual environment (backend/.venv), so it never
# installs Python packages into the system interpreter (important on Kali
# Linux, which marks its Python as externally managed).
# Checks:
#   1. pip check (installed environment consistency)
#   2. pip-audit against backend/requirements.txt with reviewed exceptions from
#      backend/pip-audit-ignore.txt
#   3. Bandit SAST with .security/bandit.yaml
#
# Policy: .security/SECURITY-POLICY.md.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
BACKEND_DIR="$REPO_ROOT/backend"
VENV_BIN="$BACKEND_DIR/.venv/bin"

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_tool() {
  local path="$1" label="$2"
  if [ ! -x "$path" ]; then
    printf 'ERROR: %s not found at %s\n' "$label" "$path" >&2
    printf 'Create/refresh the project virtual environment without touching system Python:\n' >&2
    printf '  cd backend && python3.12 -m venv .venv && .venv/bin/pip install --require-hashes --only-binary=:all: -r requirements-dev.txt\n' >&2
    printf 'Or run: cd backend && make install\n' >&2
    exit 127
  fi
}

[ -d "$BACKEND_DIR" ] || die "backend directory not found at $BACKEND_DIR"
[ -f "$BACKEND_DIR/requirements.txt" ] || die "backend/requirements.txt not found"
[ -f "$BACKEND_DIR/pip-audit-ignore.txt" ] || die "backend/pip-audit-ignore.txt not found"
[ -f "$REPO_ROOT/.security/bandit.yaml" ] || die ".security/bandit.yaml not found"

require_tool "$VENV_BIN/python" "backend Python"
require_tool "$VENV_BIN/pip" "backend pip"
require_tool "$VENV_BIN/pip-audit" "pip-audit"
require_tool "$VENV_BIN/bandit" "Bandit"

cd "$BACKEND_DIR"

# Same parsing rule as backend/Makefile: one ID per line, comments/blank lines
# ignored. Add entries only through the review process in SECURITY-POLICY.md.
AUDIT_IGNORES=()
while IFS= read -r line || [ -n "$line" ]; do
  id="$(printf '%s\n' "$line" | grep -Eo '^[A-Za-z0-9-]+' || true)"
  if [ -n "$id" ]; then
    AUDIT_IGNORES+=(--ignore-vuln "$id")
  fi
done < "$BACKEND_DIR/pip-audit-ignore.txt"

printf '==> pip check\n'
"$VENV_BIN/pip" check

printf '==> pip-audit (backend/requirements.txt)\n'
"$VENV_BIN/pip-audit" -r requirements.txt "${AUDIT_IGNORES[@]}"

printf '==> Bandit SAST (.security/bandit.yaml)\n'
"$VENV_BIN/bandit" -c "$REPO_ROOT/.security/bandit.yaml" -r apps config scripts

printf 'Backend scan passed.\n'
