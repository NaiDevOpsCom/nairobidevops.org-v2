# Test engineering skill

Use when designing or implementing tests.

## Principles

- Test behaviour through public interfaces, not implementation details.
- One reason to fail per test; name tests after the behaviour they protect.
- Prefer deterministic fakes/mocks over live services; use fixed data and
  controlled time where relevant.
- Cover the failure mode as well as the success path (errors, empty states,
  validation, retries, boundaries).
- Keep tests fast by default; isolate slower E2E/contract/load suites.

## Repository conventions

### Frontend unit/component (Vitest)

- Location: `frontend/client/src/test/**/*.test.{ts,tsx}`.
- Use `frontend/client/src/test/reactHarness.tsx` (`mount`, `click`,
  `typeInto`, `chooseOption`, `cleanupMounted`) instead of adding Testing Library.
- Mock HTTP at the boundary (`fetch`/`page.route`) with contract-shaped fixtures
  from `docs/jobs-api-contract.md`.
- Do not lower `frontend/vitest.config.ts` thresholds. Jobs-board modules have
  strict per-glob floors.

### Frontend E2E (Playwright)

- Location: `frontend/client/src/test/e2e/**/*.e2e.ts` (config
  `.qa/configs/playwright.config.ts`).
- Mock the jobs API with `page.route` and fulfil contract-shaped JSON.
- Use role/name or stable accessible selectors; avoid brittle CSS chains.
- Cover critical user journeys: listing, search, filters, error/retry, pagination.

### Accessibility (Playwright + axe-core)

- Location: `frontend/client/src/test/a11y/**/*.a11y.ts`.
- Use `@axe-core/playwright` on representative routes; fail on critical/serious
  violations relevant to the baseline.
- Do not silence rules to pass; fix markup or record an approved exception.

### Backend (pytest)

- Location: `backend/tests/`.
- Contract tests assert `docs/jobs-api-contract.md` shapes, status codes and
  failure behaviour using Django's `Client`.
- Tests requiring MySQL 8 run in CI; locally use
  `backend/docker-compose.test.yml`.

## Definition of done

- New tests fail for the right reason before the fix (where practical).
- Existing suite passes; report exact commands and results.
- No secrets, real tokens or personal data in fixtures.
