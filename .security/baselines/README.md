# Security scan baselines

This directory is reserved for reviewed baseline snapshots used when a **new
blocking rule** or scanner is introduced. Baseline files are not blanket
suppressions and must not hide new findings.

## Current state

There are no active baseline files in this directory. Existing accepted
suppressions are documented in
[`../SECURITY-POLICY.md`](../SECURITY-POLICY.md) under "Accepted risks and
allowlist review"; the current accepted Semgrep in-source suppression is in
`backend/apps/common/heartbeat.py` and is also listed there with its review
date. Trivy and Gitleaks have no active baseline exceptions.

## Rules for adding a baseline

1. **Only before a new blocking check.** Collect the scanner's existing
   findings on the target branch, triage each one, and fix what can be fixed
   before enabling the gate.
2. **Record every remaining pre-existing finding.** Store a small, readable
   file (for example `.security/baselines/<scanner>-<date>.json` or `.md`)
   containing the rule ID, stable fingerprint/hash or exact file/line, a
   short impact assessment, the owner (GitHub login or maintainer role), the
   justification, compensating controls, and a review/expiry date no later
   than 90 days out.
3. **Never store secrets or sensitive data.** Redact secret values; store only
   the rule ID and location/fingerprint needed to match a finding.
4. **New findings always fail.** Baseline matching must be exact (fingerprint
   or path/line/rule); never use a glob or rule-wide ignore. Findings outside
   the snapshot, or whose code changed, must block.
5. **Review and expiry.** Expired entries fail review and must be fixed or
   renewed with fresh justification. Remove baseline entries as soon as the
   underlying issue is fixed.
6. **Prefer scanner-native narrow exceptions when possible.** If a scanner
   supports a single-line inline suppression with a reason or an ID-specific
   ignore file (for example `.security/trivyignore` or
   `backend/pip-audit-ignore.txt`), use that instead of a baseline file.

## Validation

When a baseline is introduced, update the workflow/script that consumes it so
the gate fails closed if the baseline is missing, malformed or cannot be
matched, and record the change in `../SECURITY-POLICY.md`.
