#!/usr/bin/env bash
# Frontend security scan (TypeScript/React dependencies and lockfile).
#
# Run from anywhere; the script changes to the repository root first.
# Checks:
#   1. frontend/package-lock.json integrity and registry policy (lockfile-lint)
#   2. npm audit adjudicated by scripts/audit-gate.mjs at AUDIT_FAIL_LEVEL
#
# Policy: .security/SECURITY-POLICY.md (npm audit blocks at moderate or above).
# Set AUDIT_FAIL_LEVEL (info|low|moderate|high|critical) to override locally.
# Set SECURITY_REPORT_DIR to keep the JSON report; otherwise a temp dir is used.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
FRONTEND_DIR="$REPO_ROOT/frontend"
AUDIT_FAIL_LEVEL="${AUDIT_FAIL_LEVEL:-moderate}"
AUDIT_RETRIES="${AUDIT_RETRIES:-3}"

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

case "$AUDIT_FAIL_LEVEL" in
  info|low|moderate|high|critical) ;;
  *)
    die "AUDIT_FAIL_LEVEL must be one of info, low, moderate, high, critical (got '$AUDIT_FAIL_LEVEL')"
    ;;
esac
case "$AUDIT_RETRIES" in
  ''|*[!0-9]*|0)
    die "AUDIT_RETRIES must be a positive integer (got '$AUDIT_RETRIES')"
    ;;
esac

require_command() {
  local name="$1" hint="$2"
  if ! command -v "$name" >/dev/null 2>&1; then
    printf 'ERROR: required tool "%s" was not found on PATH.\n%s\n' "$name" "$hint" >&2
    exit 127
  fi
}

require_command node 'Install Node.js 22 (the project version): use nvm, nodesource, or your distribution package.'
require_command npm 'npm ships with Node.js. Install Node.js 22 and re-run.'

[ -d "$FRONTEND_DIR" ] || die "frontend directory not found at $FRONTEND_DIR"
[ -f "$FRONTEND_DIR/package.json" ] || die "frontend/package.json not found"
[ -f "$FRONTEND_DIR/package-lock.json" ] || die "frontend/package-lock.json not found"

LOCKFILE_LINT="$FRONTEND_DIR/node_modules/.bin/lockfile-lint"
if [ ! -x "$LOCKFILE_LINT" ]; then
  if command -v lockfile-lint >/dev/null 2>&1; then
    LOCKFILE_LINT="$(command -v lockfile-lint)"
  else
    printf 'ERROR: lockfile-lint is not installed.\n' >&2
    printf 'Install frontend dependencies from the lockfile:\n  cd frontend && npm ci --ignore-scripts\n' >&2
    printf 'Or use a pinned standalone install (same major as frontend/package.json):\n' >&2
    printf '  npm install --global --ignore-scripts lockfile-lint@5.1.1\n' >&2
    exit 127
  fi
fi

if [ -n "${SECURITY_REPORT_DIR:-}" ]; then
  REPORT_DIR="$SECURITY_REPORT_DIR"
  mkdir -p "$REPORT_DIR"
  cleanup() { :; }
else
  REPORT_DIR="$(mktemp -d)"
  cleanup() { rm -rf "$REPORT_DIR"; }
fi
trap cleanup EXIT

cd "$FRONTEND_DIR"

printf '==> Lockfile validation (lockfile-lint)\n'
"$LOCKFILE_LINT" \
  --path package-lock.json \
  --type npm \
  --validate-https \
  --allowed-hosts npm \
  --validate-integrity \
  --validate-package-names

printf '==> npm audit (threshold: %s)\n' "$AUDIT_FAIL_LEVEL"
attempt=1
while [ "$attempt" -le "$AUDIT_RETRIES" ]; do
  npm audit --json > "$REPORT_DIR/npm-audit.json" 2> "$REPORT_DIR/npm-audit.err" || true

  rc=0
  node "$REPO_ROOT/scripts/audit-gate.mjs" \
    --level "$AUDIT_FAIL_LEVEL" \
    --report "$REPORT_DIR/npm-audit.json" || rc=$?

  case "$rc" in
    0)
      printf 'Frontend scan passed.\n'
      exit 0
      ;;
    1)
      printf 'ERROR: npm audit found vulnerabilities at or above "%s".\n' "$AUDIT_FAIL_LEVEL" >&2
      if [ -n "${SECURITY_REPORT_DIR:-}" ]; then
        printf 'Report: %s\n' "$REPORT_DIR/npm-audit.json" >&2
      else
        printf 'Set SECURITY_REPORT_DIR to a directory to keep the npm audit report.\n' >&2
      fi
      exit 1
      ;;
  esac

  printf 'WARNING: npm audit returned no usable report (attempt %s/%s).\n' "$attempt" "$AUDIT_RETRIES" >&2
  sed -n '1,15p' "$REPORT_DIR/npm-audit.err" >&2 2>/dev/null || true
  attempt=$((attempt + 1))
  if [ "$attempt" -le "$AUDIT_RETRIES" ]; then
    sleep $(( (attempt - 1) * 2 ))
  fi
done

printf 'ERROR: npm audit could not complete after %s attempts (registry/advisory endpoint unreachable).\n' "$AUDIT_RETRIES" >&2
exit 1
