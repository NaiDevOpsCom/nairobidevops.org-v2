# QA implementation and tools

Contributor-facing overview of the quality-assurance setup: what each layer does,
which tools are installed, where their configuration lives, and how to run them.
This page complements — it does not replace — `docs/quality-gates.md` (the merge
gates), `docs/CONTRIBUTING.md` (the contribution process), and
`.security/SECURITY-POLICY.md` (scanner thresholds and exceptions).

## Test layers

| Layer | Tool | What it covers | Location | Run command |
| --- | --- | --- | --- | --- |
| Unit / component | Vitest + jsdom | Frontend units and React component behaviour | `frontend/client/src/test/` | `npm --prefix frontend run test` |
| Coverage gate | Vitest `--coverage` | Enforces coverage thresholds in `frontend/vitest.config.ts` | same as unit | `npm --prefix frontend run test:coverage` |
| E2E | Playwright | Frontend end-to-end flows; jobs API mocked via `page.route` | `frontend/client/src/test/e2e/` | `npm --prefix frontend run test:e2e` |
| Accessibility | Playwright + axe-core | WCAG/a11y checks on pages and components | `frontend/client/src/test/a11y/` | `npm --prefix frontend run test:a11y` |
| Lighthouse baseline | Lighthouse CI | Production-build performance baseline (reporting only) | `.qa/configs/lighthouserc.json` | `npm --prefix frontend run lighthouse` |
| Load (staging only) | k6 | Smoke/load script for the jobs API | `.qa/configs/k6/jobs-api-load-test.js` | `k6 run .qa/configs/k6/jobs-api-load-test.js` |
| API contract | pytest + Django Client | Backend API shapes and status codes from `docs/jobs-api-contract.md` | `backend/tests/test_api_contract.py` | `make -C backend test` (needs MySQL 8) |

### Frontend (Vitest)

Tests live under `frontend/client/src/test/`. The repo uses a custom React harness
(`frontend/client/src/test/reactHarness.tsx`) and intentionally does **not**
depend on Testing Library. Playwright files use the `.e2e.ts` / `.a11y.ts`
suffixes so Vitest's `**/*.spec.ts` include does not pick them up.

### Backend (pytest)

The Django jobs service is tested under `backend/tests/`. Contract tests assert
shapes and status codes from `docs/jobs-api-contract.md`. The full backend gate
requires MySQL 8 (`backend/docker-compose.test.yml`).

### Load testing (k6)

The jobs API load script is **staging-only** — never run it against
`nairobidevops.org` without separate explicit approval. It targets
`staging.nairobidevops.org` via `K6_BASE_URL`, or `http://127.0.0.1:8000` for
local development, and refuses any host outside its allowlist.

`k6` does not provide `URL` or `URLSearchParams` as globals; the script imports
both from `https://jslib.k6.io/url/1.0.0/index.js` (pinned version).

## Installed QA tooling

### Frontend
- **Vitest** — unit/component runner and coverage
- **Playwright** — E2E (`e2e` project) and axe-core accessibility (`a11y` project)
- **ESLint** + **TypeScript** + **Prettier** — lint, types, format (run together as `npm run check`)
- **Lighthouse CI** — performance baseline

### Backend
- **pytest** — API contract and unit tests
- **ruff** — lint/format
- **mypy (strict)** — type checking
- **pip-audit** — dependency vulnerability scanning

### Security scanners (`.security/`)
- **npm audit / lockfile-lint** — frontend dependencies
- **pip-audit** — backend dependencies
- **Bandit** — Python SAST
- **Semgrep** — SAST
- **Gitleaks** — secrets
- **Trivy** — filesystem scan
- **CodeQL** — SAST (reporting-only)
- **Dependency Review** — PR dependency changes

Scanner thresholds, baselines, exceptions and suppressions live exclusively in
`.security/SECURITY-POLICY.md` and `.security/` configs. Do not copy thresholds
or exception lists into `.qa/` or `docs/`; link to `.security/SECURITY-POLICY.md`.

Some scanner tools may be missing or version-mismatched locally — see
`.security/LOCAL-TOOLS.md` and `.security/scripts/scan-all.sh --check-tools`.
If a mandatory local tool is missing, fail closed and report it; do not substitute
a partial check without maintainer approval.

## Where configuration lives

- `.qa/README.md` — QA layout, boundaries and layer table (agent-facing)
- `.qa/AGENTS.md` — QA agent guidance and conventions
- `.qa/skills/` — task-checklist skills (qa-review, test-engineering, code-review,
  architecture-review, accessibility-review, verification)
- `.qa/gates/pre-push.md` — pre-push checklist
- `.qa/gates/pr-checklist.md` — PR quality checklist
- `.qa/configs/` — Playwright, Lighthouse CI, k6, SBOM, ZAP configs
- `.qa/reports/` — gitignored local scan/test output
- `frontend/vitest.config.ts` — coverage thresholds (do not lower)
- `backend/Makefile` — backend gate targets (`lint`, `typecheck`, `gate`)
- `.github/workflows/` — CI jobs (Project Checks, Backend CI, Security, Quality Gates)

## Contributing to QA

1. **Match the existing layer.** Put unit/component tests under
   `frontend/client/src/test/`, E2E under `.../test/e2e/` (`*.e2e.ts`),
   a11y under `.../test/a11y/` (`*.a11y.ts`), backend API contract tests under
   `backend/tests/`.
2. **Extend, don't duplicate.** Locate existing tests near the change and extend
   them rather than creating a parallel suite.
3. **Never lower thresholds.** Coverage thresholds in `frontend/vitest.config.ts`
   and backend gate targets in `backend/Makefile` must not be reduced.
4. **No skipped tests without a reason.** Any check not run locally must be stated
   with the reason and the CI workflow that runs it.
5. **Security first.** Never weaken a blocking check, allowlist, threshold, or
   scanner job. Security-sensitive changes follow `.security/SECURITY-POLICY.md`;
   scanner configuration changes need explicit maintainer approval.
6. **Run local checks before pushing.** Frontend: `npm --prefix frontend run check`
   and `npm --prefix frontend run test`. Backend: `make -C backend lint typecheck`.
   Report exact commands and outcomes; never claim a skipped check passed.

## Related documents

- `docs/CONTRIBUTING.md` — contribution process, branching, commit conventions
- `docs/quality-gates.md` — merge gates and phase-done criteria
- `docs/jobs-api-contract.md` — jobs API request/response contract
- `.qa/README.md` — QA layout and boundaries
- `.security/SECURITY-POLICY.md` — scanner thresholds, exceptions, suppressions
- `.security/LOCAL-TOOLS.md` — pinned local security tools
