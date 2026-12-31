# GitHub Copilot instructions

The canonical shared instructions for this repository live in
[`AGENTS.md`](../AGENTS.md). Read and follow it before proposing changes.

QA-specific conventions and skills live in [`.qa/`](../.qa/README.md); security
policy and scanner thresholds live in
[`.security/SECURITY-POLICY.md`](../.security/SECURITY-POLICY.md). Do not
duplicate or override those files.

Quick reminders:

- Frontend checks: `npm --prefix frontend run check` and
  `npm --prefix frontend run test`.
- Backend checks: `make -C backend lint typecheck`; full gate requires MySQL 8.
- Never commit secrets, weaken security gates, suppress findings to make CI
  pass, or push/merge without explicit authorization.
- Report actual command results; if a tool or service is unavailable locally,
  say so instead of claiming the check passed.
