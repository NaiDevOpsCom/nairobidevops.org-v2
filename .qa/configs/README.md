# QA test and analysis configuration

| Path | Purpose | Command |
| --- | --- | --- |
| `playwright.config.ts` | Playwright config for E2E (`e2e` project) and axe-core (`a11y` project) | `npm --prefix frontend run test:e2e` / `test:a11y` |
| `lighthouserc.json` | Lighthouse CI reporting-only config for `/` and `/jobs` | `npm --prefix frontend run lighthouse` |
| `baseline/baseline-metrics.md` | Reproducible production build baseline | see file |
| `k6/jobs-api-load-test.js` | Staging-only k6 smoke/load script for the jobs API | `k6 run .qa/configs/k6/jobs-api-load-test.js` |
| `sbom/generate-frontend-sbom.sh` | CycloneDX SBOM for frontend dependencies | see script |
| `sbom/generate-backend-sbom.sh` | CycloneDX SBOM for backend dependencies | see script |
| `zap/README.md` | DAST evaluation and guardrails (no active scan by default) | manual/scheduled only |

> Note: Lighthouse CI config (`lighthouserc.json`), baseline docs, k6 scripts,
> SBOM scripts, and ZAP docs are referenced here as planned assets. Add them
> when P4-A3/P5-A1/P5-A2 approvals are granted; until then they do not exist.
Outputs go to `.qa/reports/` (gitignored). See `../README.md` for layer
boundaries and `../gates/` for checklists.
