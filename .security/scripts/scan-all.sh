#!/usr/bin/env bash
# Complete repository security scan:
#   - frontend: lockfile-lint + npm audit
#   - backend:  pip check + pip-audit + Bandit
#   - repository-wide: Semgrep + Gitleaks + Trivy filesystem scan (mandatory)
#   - optional cross-check: OSV-Scanner (non-blocking, matching CI policy)
#
# Run from anywhere; the script changes to the repository root first.
# Each mandatory stage runs even if an earlier stage fails, then the script
# exits non-zero if any mandatory stage failed. Optional stages are labelled
# and never turn a failing scan green.
# Reports are written to a temporary directory (or to SECURITY_REPORT_DIR if
# set) and are never written into the repository.
#
# Usage:
#   .security/scripts/scan-all.sh              # run the full scan
#   .security/scripts/scan-all.sh --check-tools # print tool status and exit
#
# Policy: .security/SECURITY-POLICY.md. Local install notes:
# .security/LOCAL-TOOLS.md.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"

SEMGREP_VERSION="1.190.0"
GITLEAKS_VERSION="8.24.0"
TRIVY_VERSION="0.70.0"
OSV_VERSION="2.8.1"
MISSING_MANDATORY=0
OPTIONAL_SKIPPED=0

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  local name="$1" hint="$2"
  if ! command -v "$name" >/dev/null 2>&1; then
    printf 'ERROR: required tool "%s" was not found on PATH.\n%s\n' "$name" "$hint" >&2
    MISSING_MANDATORY=1
    return 1
  fi
  return 0
}

# Compare the detected tool version against the CI pin.
# Args: label, detected, expected, hint
check_version() {
  local label="$1" detected="$2" expected="$3" hint="$4"
  if [ -z "$detected" ]; then
    printf 'ERROR: could not determine %s version from the installed binary.\n%s\n' \
      "$label" "$hint" >&2
    MISSING_MANDATORY=1
    return 1
  fi
  if [ "$detected" != "$expected" ]; then
    printf 'ERROR: %s %s does not match the CI pin (%s).\n%s\n' \
      "$label" "$detected" "$expected" "$hint" >&2
    MISSING_MANDATORY=1
    return 1
  fi
  return 0
  printf 'ERROR: %s %s does not match the CI pin (%s).\n%s\n' \
    "$label" "$detected" "$expected" "$hint" >&2
  MISSING_MANDATORY=1
  return 1
}

detect_gitleaks_version() {
  gitleaks version 2>/dev/null | head -n1 | sed -E 's/^v?([0-9][0-9.]*).*/\1/' || true
}

detect_semgrep_version() {
  semgrep --version 2>/dev/null | head -n1 | sed -E 's/.*([0-9]+\.[0-9]+\.[0-9]+).*/\1/' || true
}

detect_trivy_version() {
  trivy --version 2>/dev/null | sed -nE 's/^Version:[[:space:]]*v?([^[:space:]]+).*/\1/p' | head -n1 || true
}

detect_osv_version() {
  osv-scanner --version 2>/dev/null | head -n1 | sed -E 's/.*([0-9]+\.[0-9]+\.[0-9]+).*/\1/' || true
}

check_tools() {
  local check_only="${1:-0}"
  local node_ok=1 npm_ok=1 lockfile_ok=1 semgrep_ok=1 gitleaks_ok=1 trivy_ok=1 osv_present=1 osv_ok=1 backend_ok=1

  # Node.js: CI pins Node 22; engines field allows ^22.22.2 || ^24.15.0 || >=26.0.0
  if require_command node 'Install Node.js (needed for the frontend scan and SARIF checks).'; then
    local node_v node_major
    node_v="$(node --version 2>/dev/null | sed 's/^v//')"
    node_major="${node_v%%.*}"
    case "$node_major" in
      22|24) printf 'OK   node %s\n' "$node_v" ;;
      *) if [ "$node_major" -ge 26 ] 2>/dev/null; then
           printf 'OK   node %s\n' "$node_v";
         else
           printf 'ERROR: Node.js %s is outside the supported engines range (^22.22.2 || ^24.15.0 || >=26.0.0).\n' "$node_v" >&2;
           MISSING_MANDATORY=1; node_ok=0;
         fi ;;
    esac
  else
    node_ok=0
  fi

  # npm (bundled with Node)
  if require_command npm 'npm ships with Node.js. Install Node.js 22 and re-run.'; then
    printf 'OK   npm %s\n' "$(npm --version 2>/dev/null)"
  else
    npm_ok=0
  fi

  # lockfile-lint 5.1.1 (standalone, never from frontend/node_modules)
  if require_command lockfile-lint "Install lockfile-lint 5.1.1 from .security/tools/lockfile-lint/ (see .security/LOCAL-TOOLS.md)."; then
    local lockfile_v
    lockfile_v="$(lockfile-lint --version 2>/dev/null || true)"
    if [ "$lockfile_v" != "5.1.1" ]; then
      printf 'ERROR: lockfile-lint %s does not match the CI pin (5.1.1).\n' "${lockfile_v:-unknown}" >&2
      MISSING_MANDATORY=1
      lockfile_ok=0
    else
      printf 'OK   lockfile-lint %s\n' "$lockfile_v"
    fi
  else
    lockfile_ok=0
  fi

  # Backend tools (.venv)
  if [ -x "$REPO_ROOT/backend/.venv/bin/python" ] && [ -x "$REPO_ROOT/backend/.venv/bin/pip-audit" ] && [ -x "$REPO_ROOT/backend/.venv/bin/bandit" ]; then
    printf 'OK   backend .venv (python, pip-audit, bandit)\n'
  else
    printf 'WARN backend .venv tools not all present; run cd backend && make install (see .security/LOCAL-TOOLS.md).\n'
    backend_ok=0
  fi

  if require_command semgrep "Install Semgrep ${SEMGREP_VERSION} in an isolated environment, e.g.: pipx install semgrep==${SEMGREP_VERSION} (see .security/LOCAL-TOOLS.md)."; then
    local semgrep_v
    semgrep_v="$(detect_semgrep_version)"
    if check_version "Semgrep" "$semgrep_v" "$SEMGREP_VERSION" "Install Semgrep ${SEMGREP_VERSION} exactly (see .security/LOCAL-TOOLS.md)."; then
      printf 'OK   semgrep %s\n' "$semgrep_v"
    else
      semgrep_ok=0
    fi
  else
    semgrep_ok=0
  fi

  if require_command gitleaks "Install Gitleaks v${GITLEAKS_VERSION} from the official release into ~/.local/bin (verify the checksum; see .security/LOCAL-TOOLS.md)."; then
    local gitleaks_v
    gitleaks_v="$(detect_gitleaks_version)"
    if check_version "Gitleaks" "$gitleaks_v" "$GITLEAKS_VERSION" "Install Gitleaks ${GITLEAKS_VERSION} exactly (see .security/LOCAL-TOOLS.md)."; then
      printf 'OK   gitleaks %s\n' "$gitleaks_v"
    else
      gitleaks_ok=0
    fi
  else
    gitleaks_ok=0
  fi

  if require_command trivy "Install Trivy v${TRIVY_VERSION} from the official release (see .security/LOCAL-TOOLS.md). A local 'dev' build is not equivalent to the CI pin."; then
    local trivy_v
    trivy_v="$(detect_trivy_version)"
    if check_version "Trivy" "$trivy_v" "$TRIVY_VERSION" "Install Trivy ${TRIVY_VERSION} exactly; local 'Version: dev' builds are rejected (see .security/LOCAL-TOOLS.md)."; then
      printf 'OK   trivy %s\n' "$trivy_v"
    else
      trivy_ok=0
    fi
  else
    trivy_ok=0
  fi

  if command -v osv-scanner >/dev/null 2>&1; then
    local osv_v
    osv_v="$(detect_osv_version)"
    if [ "$osv_v" = "$OSV_VERSION" ]; then
      printf 'OK   osv-scanner %s (optional cross-check)\n' "$osv_v"
    else
      printf 'WARN osv-scanner %s does not match the optional CI pin (%s); optional stage will be skipped.\n' \
        "${osv_v:-unknown}" "$OSV_VERSION"
      osv_ok=0
    fi
  else
    printf 'SKIP osv-scanner not installed (optional cross-check, non-blocking).\n'
    osv_present=0
  fi

  if [ "$check_only" -eq 1 ]; then
    if [ "$MISSING_MANDATORY" -ne 0 ]; then
      printf '\nTool check failed: one or more mandatory tools are missing or version-mismatched.\n' >&2
      return 1
    fi
    printf '\nAll mandatory security tools are available with the pinned versions.\n'
    return 0
  fi
  [ "$node_ok" = 1 ] && [ "$npm_ok" = 1 ] && [ "$lockfile_ok" = 1 ] && [ "$semgrep_ok" = 1 ] && [ "$gitleaks_ok" = 1 ] && [ "$trivy_ok" = 1 ] && [ "$backend_ok" = 1 ] && [ "$osv_present" = 1 ] && [ "$osv_ok" = 1 ]
}

if [ "${1:-}" = "--check-tools" ]; then
  check_tools 1
  exit $?
fi

if [ "$#" -gt 0 ]; then
  die "Unknown argument: $1 (supported: --check-tools)"
fi

check_tools 0 || true
if [ "$MISSING_MANDATORY" -ne 0 ]; then
  printf '\nERROR: refusing to run an incomplete security scan. Install the missing/mismatched tools listed above.\n' >&2
  exit 127
fi

require_command node 'Install Node.js 22 (needed for the frontend scan and SARIF checks).'

[ -d "$REPO_ROOT/frontend" ] || die "frontend directory not found"
[ -d "$REPO_ROOT/backend" ] || die "backend directory not found"
[ -f "$REPO_ROOT/.security/semgrep.yml" ] || die ".security/semgrep.yml not found"
[ -f "$REPO_ROOT/.security/gitleaks.toml" ] || die ".security/gitleaks.toml not found"
[ -f "$REPO_ROOT/.security/trivy.yaml" ] || die ".security/trivy.yaml not found"

if [ -n "${SECURITY_REPORT_DIR:-}" ]; then
  mkdir -p "$SECURITY_REPORT_DIR"
  REPORT_DIR="$(cd -- "$SECURITY_REPORT_DIR" && pwd)"
  # Export the normalized path so child scan scripts resolve the same
  # directory after this script changes to the repository root.
  export SECURITY_REPORT_DIR="$REPORT_DIR"
else
  REPORT_DIR="$(mktemp -d)"
  trap 'rm -rf -- "$REPORT_DIR"' EXIT
fi

cd "$REPO_ROOT"

overall=0
run_stage() {
  local name="$1"
  shift
  printf '\n==> %s\n' "$name"
  local rc=0
  "$@" || rc=$?
  if [ "$rc" -eq 0 ]; then
    printf 'PASS: %s\n' "$name"
  else
    printf 'FAIL: %s (exit %s)\n' "$name" "$rc" >&2
    overall=1
  fi
}

run_stage "Frontend scan" "$SCRIPT_DIR/scan-frontend.sh"
run_stage "Backend scan" "$SCRIPT_DIR/scan-backend.sh"

printf '\n==> Semgrep SAST (p/default + .security/semgrep.yml)\n'
semgrep_rc=0
semgrep scan \
  --config p/default \
  --config "$REPO_ROOT/.security/semgrep.yml" \
  --sarif \
  --output "$REPORT_DIR/semgrep.sarif" \
  --metrics=off \
  --quiet \
  "$REPO_ROOT" || semgrep_rc=$?
if [ "$semgrep_rc" -ne 0 ]; then
  printf 'FAIL: Semgrep scan (exit %s)\n' "$semgrep_rc" >&2
  overall=1
elif [ ! -s "$REPORT_DIR/semgrep.sarif" ]; then
  printf 'FAIL: Semgrep did not produce a SARIF report\n' >&2
  overall=1
else
  # Policy: unsuppressed WARNING and ERROR findings block; INFO/note and
  # in-source-suppressed findings (for example audited # nosemgrep lines) are
  # reported for visibility only. See .security/SECURITY-POLICY.md.
  if node - "$REPORT_DIR/semgrep.sarif" <<'NODE'
const fs = require("fs");
const sarif = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const runs = sarif.runs || [];
const blocking = [];
let suppressed = 0;
let informational = 0;
for (const run of runs) {
  const rules = new Map(
    ((run.tool && run.tool.driver && run.tool.driver.rules) || []).map((rule) => [rule.id, rule]),
  );
  for (const result of run.results || []) {
    if (Array.isArray(result.suppressions) && result.suppressions.length > 0) {
      suppressed += 1;
      continue;
    }
    const rule = rules.get(result.ruleId);
    const level = String(
      result.level ||
        (rule && rule.defaultConfiguration && rule.defaultConfiguration.level) ||
        "warning",
    ).toLowerCase();
    if (level === "error" || level === "warning") {
      blocking.push(result);
    } else {
      informational += 1;
    }
  }
}
if (blocking.length > 0) {
  console.error(
    `ERROR: Semgrep found ${blocking.length} blocking finding(s) (WARNING/ERROR); ` +
      `${informational} informational, ${suppressed} suppressed.`,
  );
  for (const r of blocking.slice(0, 20)) {
    const loc = (r.locations && r.locations[0] && r.locations[0].physicalLocation) || {};
    const uri = (loc.artifactLocation && loc.artifactLocation.uri) || "?";
    const line = (loc.region && loc.region.startLine) || "?";
    console.error(`  - ${r.ruleId || "semgrep"} ${uri}:${line}`);
  }
  process.exit(1);
}
console.log(
  `PASS: Semgrep (${blocking.length} blocking, ${informational} informational, ${suppressed} suppressed)`,
);
NODE
  then
    printf 'PASS: Semgrep SAST\n'
  else
    printf 'FAIL: Semgrep SAST\n' >&2
    overall=1
  fi
fi

printf '\n==> Gitleaks secret detection (.security/gitleaks.toml)\n'
if gitleaks detect \
  --source "$REPO_ROOT" \
  --config "$REPO_ROOT/.security/gitleaks.toml" \
  --report-format sarif \
  --report-path "$REPORT_DIR/gitleaks.sarif" \
  --redact \
  --exit-code 1 \
  --verbose; then
  if [ ! -s "$REPORT_DIR/gitleaks.sarif" ]; then
    printf 'FAIL: Gitleaks did not produce a SARIF report\n' >&2
    overall=1
  elif ! node - "$REPORT_DIR/gitleaks.sarif" <<'NODE'
const fs = require("fs");
const sarif = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
if (!Array.isArray(sarif.runs)) {
  throw new Error("SARIF report has no runs array");
}
let findings = 0;
for (const run of sarif.runs) {
  findings += (run.results || []).length;
}
if (findings > 0) {
  console.error(`ERROR: Gitleaks SARIF contains ${findings} finding(s)`);
  process.exit(1);
}
NODE
  then
    printf 'FAIL: Gitleaks SARIF report is malformed or contains findings\n' >&2
    overall=1
  else
    printf 'PASS: Gitleaks secret detection\n'
  fi
else
  printf 'FAIL: Gitleaks found secrets or could not complete\n' >&2
  overall=1
fi

printf '\n==> Trivy filesystem scan (.security/trivy.yaml)\n'
if trivy --config "$REPO_ROOT/.security/trivy.yaml" --quiet fs "$REPO_ROOT" \
  --format sarif \
  --output "$REPORT_DIR/trivy.sarif"; then
  if [ ! -s "$REPORT_DIR/trivy.sarif" ]; then
    printf 'FAIL: Trivy did not produce a SARIF report\n' >&2
    overall=1
  else
    printf 'PASS: Trivy filesystem scan\n'
  fi
else
  printf 'FAIL: Trivy reported HIGH/CRITICAL findings or could not complete\n' >&2
  overall=1
fi

# Optional non-blocking cross-check, mirroring .github/workflows/security.yml.
# A finding or failure here is informational; the authoritative dependency
# gates remain npm audit and pip-audit.
printf '\n==> OSV-Scanner cross-check (optional, non-blocking)\n'
if ! command -v osv-scanner >/dev/null 2>&1; then
  printf 'SKIP (optional): osv-scanner not installed.\n'
  OPTIONAL_SKIPPED=1
elif [ "$(detect_osv_version)" != "$OSV_VERSION" ]; then
  printf 'SKIP (optional): osv-scanner %s does not match CI pin %s.\n' \
    "$(detect_osv_version)" "$OSV_VERSION"
  OPTIONAL_SKIPPED=1
else
  osv_rc=0
  osv-scanner scan source \
    --lockfile "$REPO_ROOT/frontend/package-lock.json" \
    --lockfile "$REPO_ROOT/backend/requirements.txt" \
    --format sarif \
    --output-file "$REPORT_DIR/osv-scanner.sarif" || osv_rc=$?
  if [ "$osv_rc" -eq 0 ]; then
    printf 'PASS (optional): OSV-Scanner cross-check\n'
  else
    printf 'INFO (optional): OSV-Scanner reported findings or failed (exit %s); non-blocking.\n' "$osv_rc"
  fi
fi

if [ -n "${SECURITY_REPORT_DIR:-}" ]; then
  printf '\nReports written to: %s\n' "$REPORT_DIR"
fi

if [ "$overall" -ne 0 ]; then
  printf '\nSecurity scan failed.\n' >&2
  exit 1
fi
printf '\nAll mandatory security scans passed.\n'
if [ "$OPTIONAL_SKIPPED" -ne 0 ]; then
  printf 'Note: optional OSV-Scanner cross-check was skipped.\n'
fi
