# [L15A] Frontend: finish the move to the Django API
milestone: Phase L: Local build
labels: type: task, area: frontend, priority: high
blocked_by: L11A

## Context
The listing page, `useJobs` hook and components were rewritten against the API contract and run today on the stub endpoint. This issue closes the remaining differences and removes everything that still assumes the PHP API.

## Tasks
- [x] `useJobs` rewritten: page owned by the caller, debounced search only, newer request cancels older, real `refetch`, saved results for 10 minutes on failure, malformed jobs dropped
- [x] `jobs.tsx` split into `JobCard`, `FilterPanel`, `Pagination`, `JobCardSkeleton`, banners; the `per_page=1000` count loop removed (hero numbers come from `stats`)
- [x] Track and eligibility filters, Verified and eligibility badges, initials avatars, affiliate disclosure, degraded-source banner, `motion-safe:` on the pulse
- [x] Vite proxy for `/job` using a regex key so `/jobs` stays React
- [ ] Check every `client/.env*` file: `VITE_API_URL` must be unset or `/job/api` (an old PHP value breaks the listing silently)
- [ ] Grep for legacy PHP-era users of `africa_friendly`, `affiliate_apply_url`, `company_logo_url` and the old `?action=jobs` URL. The new backend-derived `experience_level` field approved in #521 is intentional and must not be removed
- [ ] Run `tsc --noEmit`, ESLint and Prettier on the real repository and fix anything the sandbox could not see
- [ ] Switch to the real API once L11A lands and remove the `?_stub=` test helpers from any docs
- [ ] Confirm `/jobs` renders with real data end to end

## Acceptance criteria
- `npm run check` is clean
- No reference to the PHP API remains in the frontend

## References
Task Plan v3.1 L15, docs/jobs-api-contract.md

# [L15B] Frontend tests: hook and components
milestone: Phase L: Local build
labels: type: task, area: frontend, area: testing, priority: medium

## Context
17 unit tests cover the pure logic (`buildQueryString`, response validation, the saved-results cache, formatting). The hook's race handling and the components have no tests, and those are where regressions would appear.

## Tasks
- [ ] Hook tests with a mocked `fetch`: search debounce, a newer request cancelling an older one (stale response never lands), refetch really refetches, 503 with and without a saved response, 15-second timeout
- [ ] Component tests: `JobCard` (links only for `/job/` paths, affiliate note, eligibility badge, urgency wording), `FilterPanel` toggles and counts, `Pagination` edge cases, banners
- [ ] Test the empty, loading, error and stale states of the page
- [ ] Add the test run to the frontend CI workflow
- [ ] Keep `vitest run --root client` working with the existing config (use `jsdom` where needed)

## Acceptance criteria
- A failure is never rendered as "no roles match" (tested)
- Tests run in CI and fail the build when broken

## References
System Design v2.1 section 12 (Frontend tests)

# [L15C] Accessibility and responsive audit of the listing
milestone: Phase L: Local build
labels: type: task, area: frontend, area: a11y, priority: medium

## Context
The PRD requires an accessible, responsive listing where urgency never relies on colour alone and reduced motion is respected.

## Tasks
- [ ] Keyboard-only pass: search, filters (sidebar and mobile sheet), sort, pagination, apply links
- [ ] Screen reader pass: filter labels, live regions for loading and results, banners with `role="status"`, error with `role="alert"`
- [ ] Contrast check in light and dark mode for badges and urgency text
- [ ] Verify the `motion-safe` and reduced-motion behaviour
- [ ] Mobile layouts at 360, 390 and 768 px (filter sheet, cards, pagination)
- [ ] Run an automated audit (axe or Lighthouse) and fix serious findings
- [ ] Record results in a comment

## Acceptance criteria
- No serious axe findings; all controls reachable and operable by keyboard

## References
PRD v4.1 section 8 (Listing page)

# [L16A] Reconcile the employer submission fields with PRD v3.1
milestone: Phase L: Local build
labels: type: task, area: data, status: needs-input, needs: maintainer, priority: medium

## Context
PRD v4.1 refers to "the 14 fields from PRD v3.1", but that document is not in the project. The `Submission` model carries a provisional field list. Adding fields later is expand-only, so nothing is blocked, but the form should match what employers were promised.

## Tasks
- [ ] Provide the PRD v3.1 list of 14 submission fields (or confirm the provisional list)
- [ ] Compare with the model fields: company name and website, contact name and email, title, description, apply URL, location type and detail, salary range and currency and period, tags, close date
- [ ] Add missing fields as a new migration; mark required and optional ones
- [ ] Update the form and API contract to match

## Acceptance criteria
- The model, the API and the form share one reviewed field list

## References
PRD v4.1 section 8 (Employer submission), Task Plan v3.1 L16

# [L16B] Submission API: honeypot, rate limits, store first
milestone: Phase L: Local build
labels: type: feature, area: backend, area: security, priority: high
blocked_by: L16A, L04A1

## Context
The employer submission is the only public write path, so it is the one place hostile input can enter. A submission is stored before any email is attempted, so nothing is ever lost.

## Tasks
- [ ] `POST /job/api/submit`: validate every field, plain text only, URL schemes `http` and `https`, length caps
- [ ] Honeypot field that real users never fill
- [ ] Rate limits: 3 submissions an hour and 10 a day per visitor key
- [ ] Store the submission as `unconfirmed` before anything else, then queue the confirmation email through the outbox
- [ ] Always `pending_review`, never publish directly
- [ ] Never cached (`no-store`); CSRF handling suitable for a same-origin JSON endpoint
- [ ] Auto-flags for review: apply domain differs from email domain, URL shorteners, blocklisted words, duplicates
- [ ] Tests: honeypot, rate limits, hostile payloads, storage-before-email on a forced email failure

## Acceptance criteria
- A forced email failure still leaves the submission stored and queued
- The contact email never appears in any public response

## References
Task Plan v3.1 L16, PRD v4.1 section 8

# [L16C] Submission emails: signed confirmation token and decision mail
milestone: Phase L: Local build
labels: type: feature, area: backend, area: email, area: security, priority: high
blocked_by: L16B, L14C

## Context
Employers confirm ownership of their email through a single-use link valid 48 hours, then the admin approves, and a decision email goes out. All of it flows through the outbox.

## Tasks
- [ ] Signed single-use token valid 48 hours; `GET /job/api/submit/confirm/<token>` marks the submission `pending_review` and sets `confirmed_at`
- [ ] Confirmation email and decision emails written to `email_outbox` with idempotency keys
- [ ] Plain-text email bodies; no tracking pixels
- [ ] Approval creates the `Job` and `Posting`, then the listing and next digest pick it up
- [ ] Contact email cleared 90 days after the decision (handled by `purge_old`)
- [ ] Tests: expired token, reused token, tampered token, repeated request does not duplicate email

## Acceptance criteria
- A reused or expired link is refused with a clear message
- Approving a submission produces a live job and an outbox row

## References
Task Plan v3.1 L16, PRD v4.1 sections 8 and 9

# [L16D] Employer submission form in the frontend
milestone: Phase L: Local build
labels: type: feature, area: frontend, priority: medium
blocked_by: L16B

## Context
The employer call-to-action currently opens a `mailto:` link. The PRD wants a slide-over form with client-side validation and clear success and error states.

## Tasks
- [ ] Slide-over form with all submission fields and the honeypot (hidden from users and assistive technology)
- [ ] Client-side validation mirroring the server rules; show server errors per field
- [ ] Success state explaining the confirmation email; error and rate-limit (429) states
- [ ] Replace the `mailto:` buttons in the employer section (keep a fallback email link for failures)
- [ ] Accessible dialog behaviour: focus trap, escape to close, labelled fields
- [ ] Component tests

## Acceptance criteria
- An employer can submit, receive the email and see the job appear after approval
- Every error state is reachable and readable by keyboard and screen reader

## References
PRD v4.1 section 8, Task Plan v3.1 L16

# [LGATE] Local gate: everything green before the first deploy
milestone: Phase L: Local build
labels: type: task, area: testing, area: ci-cd, priority: high
blocked_by: L03, L11B, L11C, L12B, L12C, L13C, L14A, L14B, L15A, L16C, CI01, SEC01

## Context
Nothing is deployed until the whole local gate passes. This issue is the checklist that closes Phase L.

## Tasks
- [ ] `ruff`, `ruff format --check`, `mypy`, `pytest`, `pip check`, `pip-audit` all clean
- [ ] `manage.py check --deploy` clean with production settings (only the three deliberate warnings, documented)
- [ ] Remotive and We Work Remotely pipelines run locally from saved fixtures, then once live, and produce reviewed jobs
- [ ] Classifier passes the golden set plus every regression test
- [ ] `/job/api/jobs`, a job page with JSON-LD, `/job/out/<id>`, `/job/health` and `/job/health/freshness` work through the Vite proxy
- [ ] Circuit-breaker, outbox, rate-limit, safe-fetch and cache tests pass
- [ ] Frontend `tsc --noEmit`, ESLint, Prettier and tests clean
- [ ] Zero SonarQube warnings
- [ ] Update the status in the brief and the roadmap

## Acceptance criteria
- Every box ticked, with command output linked in a comment

## References
Task Plan v3.1 local gate, System Design v2.1 section 3 (Local gate)

# [CI01] Backend CI workflow: lint, types, tests on MySQL, audit
milestone: Phase L: Local build
labels: type: task, area: ci-cd, area: backend, priority: high

## Context
The checks that run on a developer machine must also run on every pull request, against a real MySQL 8.0 service, because FULLTEXT, upserts and strict mode cannot be tested on SQLite. Backend triggers must not collide with the frontend workflows.

## Tasks
- [ ] Workflow on `backend/**` for pull requests and for `pre-staging` and `main`
- [ ] MySQL 8.0 service container with `utf8mb4`; install with `--require-hashes --only-binary=:all:`
- [ ] Steps: `ruff check`, `ruff format --check`, `mypy`, `makemigrations --check --dry-run`, `scripts/check_migrations.py`, `pytest`, `pip check`, `pip-audit`, `manage.py check --deploy`
- [ ] Use the same concurrency group names as the frontend workflows so a backend swap cannot race a docroot swap
- [ ] Pin actions to commit SHAs; least-privilege `permissions`
- [ ] Add the issue-tool tests (`tools/github-issues`) so the plan files stay valid
- [ ] Remove `backend/**` from the frontend workflow triggers

## Acceptance criteria
- A pull request that breaks any check is blocked
- CI runs the same commands as `make gate`

## References
Task Plan v3.1 D and local gate, Project Brief v2.1 (deployment)

# [SEC01] Security test suite
milestone: Phase L: Local build
labels: type: task, area: security, area: testing, priority: high
blocked_by: L12A, L12C, L13C, L04A2

## Context
Security rules are only real if a test fails when they are broken. System Design section 12 lists the cases that must exist.

## Tasks
- [ ] XSS payloads in every stored text field are rendered as text on pages, API and admin
- [ ] `javascript:` and other non-http(s) URLs rejected at ingest and again at render
- [ ] Open-redirect attempts against `/job/out/<id>` fail
- [ ] `safe_fetch` against private, loopback, IPv6, numeric-IP forms, redirect-to-private and a rebinding resolver
- [ ] Rate limits including per-username admin lockout
- [ ] Admin without TOTP is refused
- [ ] Bundles (later): bad HMAC, expired bundle, unknown `key_id`, repeated run id
- [ ] `manage.py check --deploy` in CI
- [ ] SQL injection attempts through every filter parameter return 400 or an empty result, never an error

## Acceptance criteria
- Each bullet maps to at least one named test
- Removing a control makes a test fail (spot check three)

## References
System Design v2.1 sections 8 and 12

# [Q01] Quality gates: SonarQube, Codacy and dependency updates
milestone: Phase L: Local build
labels: type: chore, area: ci-cd, priority: medium

## Context
The project rule is zero SonarQube warnings and code smells before any phase is marked done. The repository already has Sonar and Codacy configuration for the frontend, and dependencies need a regular update path with the full gate.

## Tasks
- [ ] Add the Python sources and coverage report path to `sonar-project.properties`
- [ ] Generate coverage in CI and upload it to Sonar
- [ ] Triage the first Sonar and Codacy findings and fix or justify each
- [ ] Add Dependabot (or a monthly manual update) for pip and npm that runs the full gate
- [ ] Decide the policy for `pip-audit` findings with no available fix
- [ ] Document how to mark a phase done (all gates green, zero warnings)

## Acceptance criteria
- Sonar reports zero open warnings on the backend

## References
Project Brief v2.1 (testing and quality), System Design v2.1 section 12
