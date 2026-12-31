# Pre-push checklist

Run before pushing a branch. Use the narrowest checks that cover the change,
then the relevant full gate. Report exact results; never claim a skipped check
passed.

## Always

- [ ] `git status --short` shows only intended changes.
- [ ] No secrets, tokens or local `.env` values staged (`git diff --cached`).
- [ ] Existing security gates, thresholds and `.security/` configs are untouched
      unless explicitly approved.

## Frontend changes

- [ ] `npm --prefix frontend run check` — ESLint, TypeScript, Prettier.
- [ ] `npm --prefix frontend run test` — Vitest unit/component tests.
- [ ] `npm --prefix frontend run test:coverage` — coverage thresholds hold.
- [ ] `npm --prefix frontend run test:e2e` — Playwright E2E (needs browsers:
      `npx --prefix frontend playwright install chromium`).
- [ ] `npm --prefix frontend run test:a11y` — axe-core accessibility checks.
- [ ] Manual keyboard + screen-reader checks: Tab through all interactive controls,
      verify visible focus rings, dialog/sheet Escape handling, and ARIA state
      (aria-pressed, aria-expanded, aria-current) on the jobs page and filters.
- [ ] `npm --prefix frontend run build:ci` — production build succeeds.

## Backend changes

- [ ] `make -C backend lint typecheck check-migrations check-sources check check-deploy`
- [ ] MySQL 8 for tests:
      `docker compose -f backend/docker-compose.test.yml up -d mysql`
      then `DB_HOST=127.0.0.1 DB_PORT=3306 DB_NAME=ndc_jobs_local DB_USER=root DB_PASSWORD=root make -C backend test`
- [ ] `make -C backend check-deps check-security` (or `.security/scripts/scan-backend.sh`).

## Security / workflow / dependency changes

- [ ] `.security/scripts/scan-frontend.sh` / `scan-backend.sh` / `scan-all.sh`
      where the pinned tools are installed (see `.security/LOCAL-TOOLS.md`).
- [ ] `actionlint` on changed workflow files (CI: `actionlint.yml`).
- [ ] No weakening of blocking checks, allowlists or thresholds.
