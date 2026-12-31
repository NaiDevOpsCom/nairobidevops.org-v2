#!/usr/bin/env bash
# Verify the project Semgrep rules against positive and negative fixtures:
#   1. validate the rule file
#   2. assert the repository has no project-rule findings
#   3. assert every positive fixture line is flagged
#   4. assert the negative fixture is clean
#
# Requires semgrep 1.190.0 on PATH (see .security/LOCAL-TOOLS.md).

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../../.." && pwd)"
RULES="$REPO_ROOT/.security/semgrep.yml"
TMP="$(mktemp -d)"
trap 'rm -rf -- "$TMP"' EXIT

command -v semgrep >/dev/null 2>&1 || {
  echo "ERROR: semgrep is not installed. Install 1.190.0 (see .security/LOCAL-TOOLS.md)." >&2
  exit 127
}

echo "==> Validate rule file"
semgrep scan --validate --config "$RULES"

echo "==> Scan repository with project rules only"
repo_json="$TMP/repo.json"
semgrep scan --config "$RULES" --json --metrics=off --quiet "$REPO_ROOT" > "$repo_json"
node - "$repo_json" <<'NODE'
const fs = require("fs");
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const findings = data.results || [];
if (findings.length > 0) {
  console.error(`ERROR: repository has ${findings.length} project-rule finding(s):`);
  for (const f of findings) {
    console.error(`  - ${f.check_id} ${f.path}:${f.start.line}`);
  }
  process.exit(1);
}
console.log("PASS: repository has no frontend project-rule findings");
NODE

cp "$SCRIPT_DIR/fixtures/frontend-positive.ts.txt" "$TMP/frontend-positive.ts"
cp "$SCRIPT_DIR/fixtures/frontend-negative.ts.txt" "$TMP/frontend-negative.ts"

echo "==> Positive fixtures"
semgrep scan --config "$RULES" --json --metrics=off --quiet "$TMP/frontend-positive.ts" \
  > "$TMP/positive.json"
node - "$TMP/frontend-positive.ts" "$TMP/positive.json" <<'NODE'
const fs = require("fs");
const source = fs.readFileSync(process.argv[2], "utf8").split("\n");
const expected = [];
source.forEach((line, index) => {
  const m = line.match(/\/\/ expect: ([a-z0-9-]+)/);
  if (m) expected.push({ rule: m[1], line: index + 2 });
});
const actual = (JSON.parse(fs.readFileSync(process.argv[3], "utf8")).results || []).map((r) => ({
  rule: r.check_id,
  line: r.start.line,
}));
const missing = expected.filter(
  (e) =>
    !actual.some(
      (a) => a.rule.endsWith("." + e.rule) && a.line === e.line,
    ),
);
if (missing.length > 0) {
  console.error("ERROR: missing expected findings:", JSON.stringify(missing));
  process.exit(1);
}
console.log(`PASS: ${expected.length} positive fixture findings detected`);
NODE

echo "==> Negative fixtures"
semgrep scan --config "$RULES" --json --metrics=off --quiet "$TMP/frontend-negative.ts" \
  > "$TMP/negative.json"
node - "$TMP/negative.json" <<'NODE'
const fs = require("fs");
const findings = JSON.parse(fs.readFileSync(process.argv[2], "utf8")).results || [];
if (findings.length > 0) {
  console.error("ERROR: negative fixtures produced findings:", JSON.stringify(findings));
  process.exit(1);
}
console.log("PASS: negative fixtures clean");
NODE

echo "All Semgrep project-rule checks passed."
