#!/usr/bin/env bash
# Complete repository security scan:
#   - frontend: lockfile-lint + npm audit
#   - backend:  pip check + pip-audit + Bandit
#   - repository-wide: Semgrep + Gitleaks + Trivy filesystem scan
#
# Run from anywhere; the script changes to the repository root first.
# Each stage runs even if an earlier stage fails, then the script exits non-zero
# if any stage failed. Reports are written to a temporary directory (or to
# SECURITY_REPORT_DIR if set) and are never written into the repository.
#
# Policy: .security/SECURITY-POLICY.md.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  local name="$1" hint="$2"
  if ! command -v "$name" >/dev/null 2>&1; then
    printf 'ERROR: required tool "%s" was not found on PATH.\n%s\n' "$name" "$hint" >&2
    exit 127
  fi
}

require_command node 'Install Node.js 22 (needed for the frontend scan and SARIF checks).'
require_command semgrep 'Install Semgrep 1.190.0 in an isolated environment, e.g.: pipx install semgrep==1.190.0 (on Kali/PEP 668 systems, prefer pipx over system pip). See .security/README.md.'
require_command gitleaks 'Install Gitleaks v8.24.0 from the official release into ~/.local/bin (verify the release checksum; do not use system pip). See .security/README.md.'
require_command trivy 'Install Trivy v0.70.0 from the official release or a distribution package. See .security/README.md.'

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
  printf 'PASS: Trivy filesystem scan\n'
else
  printf 'FAIL: Trivy reported HIGH/CRITICAL findings or could not complete\n' >&2
  overall=1
fi

if [ -n "${SECURITY_REPORT_DIR:-}" ]; then
  printf '\nReports written to: %s\n' "$REPORT_DIR"
fi

if [ "$overall" -ne 0 ]; then
  printf '\nSecurity scan failed.\n' >&2
  exit 1
fi
printf '\nAll security scans passed.\n'
