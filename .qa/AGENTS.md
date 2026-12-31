# QA agent guidance

Read the root [`AGENTS.md`](../AGENTS.md) first. This file adds QA-specific
guidance and defers to [`.security/SECURITY-POLICY.md`](../.security/SECURITY-POLICY.md)
for all security rules.

## What to check before editing

1. Identify the affected layer: frontend UI/API client, backend Django app,
   contracts in `docs/jobs-api-contract.md`, or CI workflows.
2. Locate existing tests near the change; extend them rather than creating a
   parallel suite.
3. Check coverage thresholds in `frontend/vitest.config.ts` and the backend
   gate targets in `backend/Makefile`. Do not lower them.

## Testing conventions

- **Frontend unit/component:** Vitest with jsdom, tests under
  `frontend/client/src/test/`. Use the existing React harness
  `frontend/client/src/test/reactHarness.tsx`; this repo intentionally does not
  depend on Testing Library.
- **Frontend E2E:** Playwright tests use `*.e2e.ts` under
  `frontend/client/src/test/e2e/` and the config at
  `.qa/configs/playwright.config.ts`. Mock the jobs API with `page.route` so
  tests stay deterministic and never depend on a live backend.
- **Frontend accessibility:** Playwright + axe-core tests use `*.a11y.ts` under
  `frontend/client/src/test/a11y/`; use the `a11y` Playwright project.
- **Backend:** pytest under `backend/tests/`. Contract tests assert shapes and
  status codes from `docs/jobs-api-contract.md`.
- Use `.e2e.ts` / `.a11y.ts` suffixes, not `.spec.ts`, so Vitest's `**/*.spec.ts`
  include does not try to execute Playwright tests.

## Gates and evidence

- Run `npm --prefix frontend run check` and `npm --prefix frontend run test`
  after frontend changes.
- Run `npm --prefix frontend run test:e2e` / `test:a11y` only after Playwright
  browsers are installed; if they are missing, report that instead of claiming
  success.
- Run backend `make -C backend lint typecheck` locally; full `make -C backend test` requires MySQL 8
  (see `backend/docker-compose.test.yml`).
- Report exact commands and actual outcomes using the
  [verification skill](skills/verification.md).

## Security boundaries

- Never modify `.security/SECURITY-POLICY.md`, scanner configs, thresholds,
  baselines or exceptions without explicit maintainer/security approval.
- Do not suppress a finding to make a test pass; fix the root cause or document
  an approved exception per the security policy.
- Do not log credentials, tokens or environment values in tests or reports.

## Skills

Use the skills in `skills/` as task checklists:
`qa-review`, `test-engineering`, `code-review`, `architecture-review`,
`accessibility-review`, `verification`.
