# Nairobi DevOps Community

A modern, responsive web application for the Nairobi DevOps Community. Built with React, TypeScript, Vite, and Tailwind CSS, with a Django jobs backend in `backend/`.

> **Backend status:** `backend/` contains the Django jobs backend scaffold (`docs/task-plan.md` steps L1–L6): settings, `/job` mount parity, models and migrations, the role classifier, and eligibility rules. Collectors, the ingest pipeline, the real public API, and the job pages are not implemented yet (L4a and L7 onwards). The public jobs endpoints are a temporary local-only stub serving fixed seed data.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Frontend](#frontend)
- [Backend](#backend)
- [Documentation](#documentation)
- [Development Setup](#development-setup)
- [Available Commands](#available-commands)
- [Testing](#testing)
- [Code Quality](#code-quality)
- [CI/CD](#cicd)
- [Contributing](#contributing)
- [License](#license)

---

## Project Overview

This platform empowers developers, automation experts, and tech enthusiasts to learn, network, and advance DevOps practices in Kenya's technology ecosystem. It features event management, community resources, job board, and collaborative tools.

- **`frontend/`** — React + TypeScript SPA (Vite, Tailwind CSS, Radix UI, Wouter)
- **`backend/`** — Django 5.2 jobs backend on MySQL 8 (in progress; see [Backend](#backend))

---

## Frontend

- **Framework**: React 19 with TypeScript
- **Build Tool**: Vite 8
- **Styling**: Tailwind CSS 4, Radix UI primitives
- **Routing**: Wouter
- **Data Fetching**: TanStack React Query
- **Animation**: Motion (Framer Motion)
- **Appearance**: Single light appearance; the frontend does not follow the device color preference.

Key directories:

| Directory                         | Purpose                           |
| --------------------------------- | --------------------------------- |
| `frontend/client/src/`            | Application source code           |
| `frontend/client/src/components/` | Reusable UI components            |
| `frontend/client/src/pages/`      | Page-level components             |
| `frontend/client/src/data/`       | Static data (testimonials, etc.)  |
| `frontend/client/src/hooks/`      | Custom React hooks                |
| `frontend/client/src/types/`      | TypeScript type definitions       |
| `frontend/client/src/utils/`      | Utility functions                 |
| `frontend/client/public/`         | Static assets                     |
| `frontend/shared/`                | Shared config (routes, constants) |
| `frontend/scripts/`               | Build/utility scripts             |
| `frontend/security-policy.json`   | Security headers policy           |

---

## Backend

The `backend/` directory contains the Django jobs backend scaffold. See [`backend/README.md`](./backend/README.md) for the full setup, architecture, model, and quality-gate details.

- **Product reference**: [`docs/ndc-job-prd.md`](./docs/ndc-job-prd.md) and [`docs/jobs-api-contract.md`](./docs/jobs-api-contract.md) define the jobs-board product behaviour and API contract.

- **Stack**: Python 3.12, Django 5.2, MySQL 8.0 (`utf8mb4`, strict mode), PyMySQL
- **Implemented**: settings for `local`/`staging`/`production`, `/job` mount parity, models and migrations, role classifier, eligibility rules, `MonitoredCommand` utilities, `/job/health` endpoint
- **Not yet implemented**: collectors, ingest pipeline, real public jobs API, job pages (L4a, L7 onwards)
- **Temporary jobs API stub**: `apps/catalog/stub_api.py` serves fixed seed data matching [`docs/jobs-api-contract.md`](./docs/jobs-api-contract.md) so the frontend can be developed before the real API exists. It is enabled in local settings only (`JOBS_API_STUB_ENABLED=true`) and is off by default in staging and production. It will be deleted when L11 replaces it with the database-backed API.
- **Jobs board**: reads the jobs API through `VITE_API_URL`, defaulting to the same-origin `/job/api` path. Locally, the Vite dev server proxies `/job` to Django at `http://127.0.0.1:8000`. When the API is unreachable, the jobs page shows saved results or an error state with a **Retry** button.
- **Cloudinary and Luma**: these use the PHP proxies in `frontend/client/public/api/`, which are part of the frontend deploy and are independent of the Django backend.
- **CI/CD**: `.github/workflows/project-checks.yml` runs the root/frontend checks and the backend gate (with MySQL 8) on pull requests and pushes to `main` and `pre-staging`, plus `workflow_dispatch`. The backend deploy workflows (`deploy-backend-prod.yml`, `deploy-backend-staging.yml`) remain deactivated (`workflow_dispatch` only) until the backend is ready for deployment.

---

## Documentation

Most project documentation is located in the root-level [`docs/`](./docs/) directory.

| Document                                                                              | Description                                       |
| ------------------------------------------------------------------------------------- | ------------------------------------------------- |
| [Backend README](./backend/README.md)                                                 | Django backend setup, rules, models, quality gate |
| [Contributing Guide](./docs/CONTRIBUTING.md)                                          | Development workflow, branching, PR process       |
| [Security Headers](./docs/frontend/SECURITY-HEADERS.md)                               | Single-source-of-truth for HTTP security headers  |
| [Deployment Guide](./docs/frontend/DEPLOYMENT-GUIDE.md)                               | cPanel deployment (staging/production)            |
| [Deployment (CI/CD)](./docs/frontend/deployment.md)                                   | GitHub Actions, atomic releases, rollback         |
| [Sitemap Guide](./docs/frontend/SITEMAP-GUIDE.md)                                     | Sitemap & robots.txt automation                   |
| [Cloudinary Integration](./docs/frontend/cloudinary-implementation.md)                | Image proxy architecture                          |
| [Security Overview](./docs/frontend/security/README.md)                               | Security architecture index                       |
| [Security Scanning Configuration](./.security/README.md)                              | Central scanner configs and local scan commands   |
| [Security Scanning Policy](./.security/SECURITY-POLICY.md)                             | Scanner thresholds, exceptions and baseline rules |
| [Browser Security Headers](./docs/frontend/security/browser-security-headers.md)      | HTTP header details                               |
| [Content Security Policy](./docs/frontend/security/content-security-policy.md)        | CSP configuration                                 |
| [Supply Chain Security](./docs/frontend/security/dependency-supply-chain-security.md) | Dependabot & deps                                 |
| [Safe Redirection](./docs/frontend/security/safe-redirection.md)                      | Open redirect prevention                          |
| [Error Handling](./docs/frontend/security/error-handling.md)                          | Error boundaries & source maps                    |
| [Content Guide](./frontend/CONTENT_GUIDE.md)                                          | Data file conventions for frontend content        |

---

## Development Setup

### Prerequisites

- **Node.js** (`^22.22.2 || ^24.15.0 || >=26.0.0`) and **npm** for the frontend
- **Python 3.12**, **MySQL 8.0.x**, and **make** (optional) for the backend

The frontend does not require the backend to build or run. Jobs-related pages show saved results or their error state until the jobs API is available.

### Frontend Setup

```bash
cd frontend
npm ci
npm run dev
```

The frontend dev server runs at `http://localhost:5173`.

### Backend Setup

```bash
cd backend
cp .env.example .env.local          # then set DJANGO_SECRET_KEY, DB_PASSWORD, ADMIN_PATH
make install                        # creates .venv and installs hash-pinned deps
.venv/bin/python manage.py migrate
.venv/bin/python manage.py check_setup
make run                            # serves Django at http://127.0.0.1:8000
```

The Vite config proxies `/job` to `http://127.0.0.1:8000`, so the frontend can call the local Django stub API at `/job/api/jobs`. See [`backend/README.md`](./backend/README.md) for database creation, the test database grant, and more detail.

### Jobs API (optional, local)

With Django running locally, the frontend uses the default same-origin `/job/api`
base, and the Vite dev server proxies `/job` to Django. No override is needed.
Set `VITE_API_URL` in `frontend/client/.env.local` only when the API is served
from a different origin; it is used as the base, and `/jobs` is appended to it.

---

## Available Commands

### Frontend (`frontend/`)

| Command                     | Description                                          |
| --------------------------- | ---------------------------------------------------- |
| `npm run dev`               | Start Vite dev server                                |
| `npm run build`             | Production build (lint + typecheck + format + build) |
| `npm run build:staging`     | Staging build                                        |
| `npm run preview`           | Preview production build locally                     |
| `npm run lint`              | Run ESLint                                           |
| `npm run lint:fix`          | Run ESLint with auto-fix                             |
| `npm run format`            | Format all files with Prettier                       |
| `npm run format:check`      | Check formatting without modifying                   |
| `npm run typecheck`         | TypeScript type checking (`tsc --noEmit`)            |
| `npm run check`             | Run all checks (lint + typecheck + format)           |
| `npm run test`              | Run Vitest tests                                     |
| `npm run test:watch`        | Run tests in watch mode                              |
| `npm run test:coverage`     | Run tests with coverage report                       |
| `npm run test:ui`           | Run tests with Vitest UI                             |
| `npm run sitemap:generate`  | Generate `sitemap.xml`                               |
| `npm run sitemap:validate`  | Validate sitemap and robots.txt                      |
| `npm run security:generate` | Generate `.htaccess` from policy                     |

### Backend (`backend/`)

| Command            | Description                                                   |
| ------------------ | ------------------------------------------------------------- |
| `make install`     | Create `.venv` and install hash-pinned dependencies           |
| `make run`         | Start Django on `http://127.0.0.1:8000`                       |
| `make migrate`     | Apply database migrations                                     |
| `make check-setup` | Verify MySQL strict mode and utf8mb4                          |
| `make test`        | Run pytest (needs MySQL 8)                                    |
| `make lint`        | Run Ruff lint and format checks                               |
| `make typecheck`   | Run mypy                                                      |
| `make gate`        | Run all quality gates (lint, typecheck, tests, checks, audit) |
| `make compile`     | Regenerate lockfiles from `requirements*.in`                  |

---

## Testing

### Frontend

Tests use **Vitest**. Run from the `frontend/` directory:

```bash
npm run test            # Run all tests
npm run test:watch      # Watch mode
npm run test:coverage   # With coverage report
npm run test:ui         # Vitest UI dashboard
```

### Backend

Tests use **pytest** against MySQL 8. Set the `DB_*` variables and run from `backend/`:

```bash
make test               # Full suite
```

---

## Code Quality

### Frontend

- **ESLint** — configured in `frontend/eslint.config.js`
- **Prettier** — configured in `frontend/.prettierrc`
- **TypeScript** — strict mode in `frontend/tsconfig.json`

Run all checks together:

```bash
cd frontend && npm run check
```

### Backend

Run from `backend/`:

```bash
make gate
```

This runs Ruff lint and format checks, mypy (strict), pytest, Django system checks, migration drift and expand-only checks, `pip check`, `pip-audit`, and Bandit.

A production-settings deploy check needs a real secret key. Three warnings are expected and deliberate until their rollout stages: `W005` (HSTS include-subdomains), `W021` (HSTS preload), and `W008` (SSL redirect, left to Apache/Cloudflare until Passenger behavior is confirmed). See [`backend/README.md`](./backend/README.md) for details.

---

## CI/CD

The project uses GitHub Actions for checks and deployment. `.github/workflows/project-checks.yml` runs root/frontend checks and the backend gate on pull requests and pushes to `main` and `pre-staging`, and can be started manually with `workflow_dispatch`.

See the [Deployment Guide](./docs/frontend/DEPLOYMENT-GUIDE.md) and [deployment documentation](./docs/frontend/deployment.md) for frontend workflow details.

**Deployment environments:**

- **Production**: `main` branch → cPanel (nairobidevops.org)
- **Staging**: feature/bugfix branches → cPanel subdomain

**Security features:**

- Atomic symlink-based releases with zero-downtime rollback
- Shared secret store outside web root (`~/config/secrets.env.php`)
- IP-based rate limiting and origin validation
- Auto-generated security headers from `security-policy.json`

> Backend deploy workflows (`deploy-backend-prod.yml`, `deploy-backend-staging.yml`) are retained but deactivated (`workflow_dispatch` only) until the backend is ready for deployment.

---

## Contributing

We welcome contributions! Please read our **[Contributing Guide](./docs/CONTRIBUTING.md)** before starting.

### Quick Links

- [Branching Strategy](./docs/CONTRIBUTING.md#branching-strategy)
- [Commit Message Convention](./docs/CONTRIBUTING.md#commit-message-convention)
- [Submitting a Pull Request](./docs/CONTRIBUTING.md#submitting-a-pull-request)

---

## License

This project is licensed under the MIT License.
