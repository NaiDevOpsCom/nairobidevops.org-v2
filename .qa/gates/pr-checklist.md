# Pull request quality checklist

Use this alongside the repository PR template and `docs/quality-gates.md`.

## Scope

- [ ] PR targets the right branch (`pre-staging` for normal work; `main` via
      release flow only; `feat/jobpage01` is an active integration branch for
      the jobs board rewrite).
- [ ] Title follows Conventional Commits (enforced by PR title lint).
- [ ] Changes are scoped; unrelated files are untouched.

## Tests and QA

- [ ] Behaviour changes have tests at the appropriate layer (Vitest,
      Playwright E2E/a11y, pytest contract/unit).
- [ ] Failure paths and edge cases are covered.
- [ ] Coverage thresholds in `frontend/vitest.config.ts` were not lowered.
- [ ] No tests skipped without a documented reason.
- [ ] Backend contract changes update `docs/jobs-api-contract.md`, frontend
      types and `backend/tests/test_api_contract.py` together.

## Security

- [ ] No secrets or credentials in code, tests, logs or fixtures.
- [ ] Security-sensitive changes follow `.security/SECURITY-POLICY.md`.
- [ ] No security scanner job removed, weakened or made advisory.
- [ ] Dependency changes pass Dependency Review and npm/pip audit gates.

## CI evidence

- [ ] Required workflows pass: Project Checks (`main`/`pre-staging` targets),
      Backend CI (if backend changed), Security, Quality Gates (Pre-Staging),
      Hardened Build Verification. For `feat/jobpage01`, Project Checks does
      not trigger; state target-branch applicability explicitly.
- [ ] New/changed workflows pass `actionlint`.
- [ ] Any check not run locally is stated with the reason and CI workflow name.

## Operations

- [ ] Migration/deploy implications documented; rollback path is clear.
- [ ] No production/staging configuration or secrets changed without approval.
