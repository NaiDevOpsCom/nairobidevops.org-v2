# QA conventions and agent skills

`.qa/` holds quality-assurance conventions, agent skills, gate checklists and
non-security test configuration. It complements `.security/` and the existing CI
workflows; it does not replace them.

## Boundaries

| Area | Owner |
| --- | --- |
| Security policy, scanner thresholds, exceptions, suppressions | `.security/SECURITY-POLICY.md` and `.security/` configs |
| CI security jobs | `.github/workflows/security.yml` |
| Dependency review and license policy | `.github/dependency-review-config.yml` |
| QA conventions, skills, gate checklists, E2E/a11y/perf configs | `.qa/` |

Rules:

- Do not copy security thresholds or exception lists into `.qa/`; link to
  `.security/SECURITY-POLICY.md`.
- Do not lower coverage thresholds in `frontend/vitest.config.ts`.
- `.qa/reports/` is gitignored local output.

## Layout

```text
.qa/
├── README.md                 # this file
├── AGENTS.md                 # QA-focused agent guidance
├── skills/
│   ├── qa-review.md
│   ├── test-engineering.md
│   ├── code-review.md
│   ├── architecture-review.md
│   ├── accessibility-review.md
│   └── verification.md
├── gates/
│   ├── pre-push.md
│   └── pr-checklist.md
├── configs/
│   ├── README.md
│   ├── playwright.config.ts
│   ├── lighthouserc.json
│   ├── baseline/baseline-metrics.md
│   ├── k6/jobs-api-load-test.js
│   ├── sbom/
│   └── zap/
├── templates/
│   └── pr-quality-template.md
└── reports/                  # gitignored
```

## Test layers

| Layer | Tool | Location | Command |
| --- | --- | --- | --- |
| Unit/component | Vitest + jsdom | `frontend/client/src/test/` | `npm --prefix frontend run test` |
| E2E | Playwright | `frontend/client/src/test/e2e/` | `npm --prefix frontend run test:e2e` |
| Accessibility | Playwright + axe-core | `frontend/client/src/test/a11y/` | `npm --prefix frontend run test:a11y` |
| API contract | pytest + Django Client | `backend/tests/test_api_contract.py` | `make -C backend test` (needs MySQL 8) |
| Performance baseline | Lighthouse CI | `.qa/configs/lighthouserc.json` | `npm --prefix frontend run lighthouse` |
| Load (staging only) | k6 | `.qa/configs/k6/` | `k6 run .qa/configs/k6/jobs-api-load-test.js` |

See [AGENTS.md](AGENTS.md) for agent-specific workflow and the root
[AGENTS.md](../AGENTS.md) for shared policies.
