# NDC Jobs Backend (Django)

Task Plan v3.1 through **L11A**: settings, mount parity, models and migrations, the role classifier
and eligibility rules, fetch budget and source configuration/Remotive and We Work Remotely
collectors (L7/L10), ingest pipeline (L08A), dedupe (L08B), sync orchestration and anomaly breaker
(L08C/L08D), expiry (L09), and the database-backed public jobs API with statistics, facets, source
health and tracked redirect (L11A). Shared utilities, health endpoints, cache and the admin
foundation are also present. Still to come: server-rendered job pages (L12),
remaining commands and notifications/submissions (L14/L16), and the frontend listing rewrite (L15).
Source of truth: System Design v2.1, Task Plan v3.1.

## What is in the scaffold

| Path | Purpose |
|---|---|
| `config/bootstrap.py` | The one shared bootstrap: loads the env file, installs the PyMySQL shim. Used by `manage.py`, WSGI, pytest and mypy |
| `config/settings/` | `base`, `local`, `production` (used for staging and production). Selected by `DJANGO_ENV` |
| `config/urls.py` | Secret-path admin first, catalog routes, slug catch-all reserved for last |
| `apps/common/` | `MonitoredCommand` (heartbeat, `GET_LOCK`, JSON log line), `heartbeat.ping`, `check_setup`, `netsafe.safe_fetch`, rate limiting, cache keys/versioning, disk usage |
| `apps/catalog/` | Models/migrations, admin and moderation, `/health` and freshness endpoints, jobs API (`api_params`, `api_queries`, `api_views`), cache invalidation signals |
| `apps/sources/` | Source configuration schema/loader, daily fetch budget, Remotive collector and normalized-job contract. We Work Remotely arrives in L10 |
| `apps/ingest/` | Pure L08A pipeline (`validate`, `normalize`, `classify`, `eligibility`, `pipeline`) and database-aware L08B `dedupe` |
| `apps/{notify,stats,submissions}/` | Models/admin shells; notification and submission workflows arrive later |
| `deploy/passenger_wsgi.py.example` | Template for the server app root (Phase D, do not deploy yet) |
| `requirements*.in / .txt` | Hash-pinned lockfiles, wheels-only install |

## Run it locally

Prerequisites: Python 3.12, MySQL 8.0.x running locally, `make` (optional).

### 1. Create the database

```sql
CREATE DATABASE ndc_jobs_local CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'ndc_jobs'@'localhost' IDENTIFIED BY 'choose-a-password';
GRANT ALL PRIVILEGES ON ndc_jobs_local.* TO 'ndc_jobs'@'localhost';
-- the test runner creates and drops test_ndc_jobs_local, so it needs this too:
GRANT ALL PRIVILEGES ON `test\_ndc\_jobs\_local`.* TO 'ndc_jobs'@'localhost';
```

### 2. Install

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install --require-hashes --only-binary=:all: -r requirements-dev.txt
# or: make install
```

### 3. Configure

```bash
cp .env.example .env.local
python3.12 -c "import secrets; print(secrets.token_urlsafe(64))"   # paste into DJANGO_SECRET_KEY
# edit .env.local: DB_PASSWORD, ADMIN_PATH
```

`.env.local` is gitignored. Keep `FORCE_SCRIPT_NAME=/job` locally.

### 4. Verify the setup

```bash
.venv/bin/python manage.py check          # no issues
.venv/bin/python manage.py migrate        # creates Django's built-in tables
.venv/bin/python manage.py check_setup    # must print: OK sql_mode=...STRICT_TRANS_TABLES... charset=utf8mb4
.venv/bin/python manage.py createsuperuser
```

If `check_setup` reports strict mode is not active, stop: L2 requires it before any migration of ours.

### 5. Start Django

```bash
.venv/bin/python manage.py runserver 127.0.0.1:8000     # or: make run
```

Django sees paths **without** `/job` (as on the server). Open `http://127.0.0.1:8000/health`.

### 6. Add the Vite proxy (mount parity, L3)

In `frontend/vite.config.ts`, inside `server`:

```ts
server: {
  proxy: {
    // Regex key mirrors Apache's ^/?job(/|$) rule: "/jobs" stays React.
    "^/job(/|$)": {
      target: "http://127.0.0.1:8000",
      changeOrigin: false,
      rewrite: (path) => path.replace(/^\/job/, ""),
    },
  },
},
```

A plain `"/job"` key would also capture `/jobs`, the React listing. See `docs/task-plan.md` L3
and `docs/system-design.md` section 3.

Then run the frontend as usual and check **through the proxy**:

| URL | Expect |
|---|---|
| `http://localhost:<vite-port>/job/health` | JSON with `python`, `db: "ok"` |
| `http://localhost:<vite-port>/job/` | redirects to `/jobs` |
| `http://localhost:<vite-port>/job/<ADMIN_PATH>/` | Django admin login, CSS loads from `/job/static/...`, form posts stay under `/job/` |

If the admin loads but its CSS or login redirect points at `/static/` or `/admin/` without `/job`, mount parity is broken. Settle that before writing any more URLs (L3 gate).

## Quality gates

```bash
make gate        # everything below, in this order
```

| Target | Runs |
|---|---|
| `make lint` | `ruff check`, `ruff format --check` |
| `make typecheck` | `mypy` (strict) |
| `make check-migrations` | `makemigrations --check --dry-run`, `scripts/check_migrations.py` |
| `make test` | `pytest` on MySQL |
| `make coverage` | The same run, plus a coverage table and `coverage.xml` for Sonar. Not part of `gate`; CI runs it instead of `make test` |
| `make check-deps` | `pip check`, `pip-audit` (exceptions in `pip-audit-ignore.txt`; policy in [`docs/quality-gates.md`](../docs/quality-gates.md)) |
| `make check` | `manage.py check` |
| `make check-deploy` | `manage.py check --deploy` with production settings (`scripts/check_deploy.py`) |
| `make check-security` | Bandit SAST with [`../.security/bandit.yaml`](../.security/bandit.yaml) (policy in [`../.security/SECURITY-POLICY.md`](../.security/SECURITY-POLICY.md)) |

CI (`.github/workflows/backend-ci.yml`) runs the non-security targets above, one step each, against
a MySQL 8.0 service. The security targets (`make check-deps` and `make check-security`) are enforced
by the `backend-pip-audit` and `bandit` jobs in `.github/workflows/security.yml` rather than by
`backend-ci.yml`. Backend CI runs for pull requests into `main`, `pre-staging` or `feat/jobpage01`,
and for pushes to `pre-staging` or `main`, when the change touches `backend/`,
`tools/github-issues/` or the workflow file. On a pull request that touches none of those, the "Backend checks" job is skipped and reports
as passed, so it is safe to make it a required check. A check that passes locally and fails there is a defect in the gate: add new checks
as a Makefile target first, then to `gate` and to the workflow. CI also runs `make test-tools`
(the `tools/github-issues` tests, which validate the plan files).

The full suite needs MySQL 8: the model and FULLTEXT tests create `test_ndc_jobs_local`.
Set the `DB_*` variables before `make test` and make sure the test user may create
that database. Only the health check stubs the DB.

Production-settings deploy check (run by `make check-deploy`, so by `make gate` and CI, via `scripts/check_deploy.py`):

```bash
DJANGO_ENV=production DJANGO_SECRET_KEY=x RATELIMIT_MASTER_SECRET=x ALLOWED_HOSTS=nairobidevops.org FORCE_SCRIPT_NAME=/job .venv/bin/python manage.py check --deploy
.venv/bin/python scripts/check_deploy.py
```

It runs Django's deploy checks with production settings and fails on anything outside the allowlist. Three warnings are expected and deliberate until they are staged in: `W005` (HSTS subdomains), `W021` (HSTS preload), `W008` (SSL redirect, off until we confirm what Passenger forwards). When `DJANGO_SECRET_KEY` is absent or blank in the environment and env file, the script generates a short runtime fallback key, so `W009` is expected only in that case; set a real key to see the true production warning set. A weak configured key fails the check. Anything else is a defect.

## Changing dependencies

Edit `requirements.in` or `requirements-dev.in`, then `make compile`. A package with no wheel
fails the install by design. **Before adding any new dependency (lxml, pydantic, httpx, PyYAML), test
the install in a scratch venv on the cPanel host**, because wheel compatibility with the host's
glibc is not proven by a local install. The same check applies to `cryptography`, already included for
MySQL 8 authentication.

## Rules to keep

- Every entry point imports `config.bootstrap` first. Never add a second place that loads env or installs the shim.
- New cron commands extend `MonitoredCommand` and get an `HC_URL_<COMMAND>` entry in `.env.example`.
- Routes are written without `/job`. Generate URLs with `reverse()`, never hard-code `/job/...`.
- Job-slug route goes last in `config/urls.py`. Reserved words: `api`, `out`, `health`, `static`, `sitemap.xml`.
- Do not set `SECURE_PROXY_SSL_HEADER` until what Passenger forwards is confirmed on the host.
- Rate-limit a view with `@rate_limited("<rule>")` from `apps.common.ratelimit`; rules live in `RATE_LIMITS`. Get the client address from `ratelimit.client_ip(request)` only, and never store or log it.

## Next steps (docs/task-plan.md)

L08C `sync_source` and `SyncRun` orchestration, then L08D anomaly breaker, L09 expiry, L10 We Work
Remotely collector, L11/L12 real API and pages, and the remaining L14/L16 commands and submission
workflows. The admin foundation is already in place (TOTP and remaining queues land later).

## Rate limiting (L4a)

`apps/common/ratelimit.py` keeps counters in MySQL (`RateLimitHit`), because Passenger workers share no memory and there is no Redis.

- **Key:** `HMAC-SHA256(daily_key, client)` with `daily_key = HMAC-SHA256(RATELIMIT_MASTER_SECRET, utc_date)`. Stored values cannot be reversed to an address, and one day's values cannot be linked to the next. `RATELIMIT_MASTER_SECRET` is required in staging and production.
- **Client address:** `REMOTE_ADDR`. `CF-Connecting-IP` is read only when the peer is inside `CLOUDFLARE_IP_RANGES`. IPv6 clients are limited per /64.
- **Rules** (`RATE_LIMITS`, name -> limit and window): `submit_hour` 3 per hour, `submit_day` 10 per day, `submit_confirm` 10 per hour, `admin_login_ip` and `admin_login_user` 5 failures per 15 minutes. Windows are fixed, aligned to UTC, and must divide a day evenly.
- **Views:** `@rate_limited("submit_hour", "submit_day")` answers 429 with `Retry-After`. For limits that count failures only (admin login), call `hit()` before the attempt and `release()` after a success, so concurrent attempts cannot exceed the limit. `check()` only reads the budget; `reset()` clears a block.
- **Retention:** `purge_expired()` deletes rows older than 24 hours in batches of 500. **Nothing schedules it yet:** the `purge_old` command (L14B) will call it.
- **Not wired in yet:** no view uses the limiter until the submission API (L16B) and the admin login (L13C) land.

## Shared file cache (L4a)

Django's file-based cache, in one directory shared by every Passenger worker. Process memory would be per worker and empty after each cold start.

- **Where:** `CACHE_DIR`. Defaults to `backend/.cache/local/` locally and `~/jobsboard-cache/<env>/` on the server, outside the web root and the release directory. Django creates it with mode 700, and `manage.py check` fails (`common.E001`) if an existing directory has any other mode.
- **Keys:** `apps/common/cachekeys.py`. `job_page_key(slug)`, `listing_key(request.GET)` and `stats_key()` return `ndc:<version>:<namespace>:<digest>`.
- **Invalidation:** `bump_version()` replaces the global version, so every earlier entry stops being found. Nothing is deleted key by key. Saving or deleting a `Job` through the ORM bumps it after the transaction commits, once per transaction (`apps/catalog/signals.py`), which covers admin edits.
- **Listing keys:** `listing_key` ignores parameter order, the order of values in a comma-separated filter, unknown parameters, empty values and the defaults for `sort`, `page` and `per_page`. It does not validate: the API must answer an invalid request with its 400 before any cache lookup, and pass clamped values as their effective value. Keep `LISTING_*` in `cachekeys.py` in step with the API's parameters.
- **Lifetimes:** `CACHE_TTL` in settings: job page 600 s, listing 60 s, stats 300 s.
- **What may be cached:** only what `cachekeys.is_cacheable(request, response)` accepts. A response that sets a cookie is never cached.
- **Disk and inodes:** one file per entry, capped by `MAX_ENTRIES` (5000). `cachekeys.cache_usage()` reports entries and bytes for `rollup_stats` (L14B).
- **Not wired in yet:** no view reads or writes the cache until response caching lands (L11B).

## Health endpoints (L11)

| Path | Read by | Answers |
|---|---|---|
| `/job/health` | Deploy gate, uptime monitor | 200, or 503 when the database check fails. Keeps the `python` key. Never looks at sync data, so a stale source cannot fail a deploy |
| `/job/health/freshness` | Outside monitor only | 200 inside the limits. 503 when any source is past its `freshness_limit_hours`, any outbox row is dead, or the database cannot be queried |

`/job/health/freshness` reports, with `Cache-Control: no-store`:

- **`sources`:** one entry per enabled, synced source with `hours_since_complete_run`, `limit_hours` and `fresh`. Only a run with `status=success`, `complete=True` and a `finished_at` counts. A source with no such run is measured from its `created_at`, so a new source gets one limit of grace. The employer source is never synced and is left out.
- **`outbox`:** counts of `pending`, `failed` and `dead` email outbox rows, and `oldest_pending_hours`.
- **`problems`:** `source_stale`, `outbox_dead`, or both. Empty when the answer is 200. On a database error the body is only `{"status": "error", "problems": ["database_error"]}`.
- **`warnings`:** `disk_above_80_percent`, `inodes_above_80_percent` (`apps/common/diskusage.py`). Warnings never change the status code. They measure the filesystem, not the account quota, so keep watching the host's quota report too.

It holds no ids, addresses, error text or job data.

## Fetching untrusted URLs (L4a)

`apps/common/netsafe.py` holds `safe_fetch(url)`, for `check_links` now and any preview or logo feature later. `/job/out/<id>` only redirects and never fetches, so it does not use it.

On every hop it:

1. allows only `http` on port 80 and `https` on port 443, and no credentials in the URL;
2. resolves the hostname once and refuses unless every address returned is public (not loopback, private, link-local, multicast, reserved, IPv4-mapped, tunnelled, NAT64 or a cloud metadata address);
3. connects to that exact address with the original `Host` header and TLS server name, so a second DNS answer is never used;
4. follows redirects itself, at most 3, repeating the checks each time;
5. applies a 5-second connect and read timeout, a 1 MiB size cap and a 15-second total deadline that covers name resolution, connecting, the TLS handshake, headers and body, however slowly a server sends; and sends no cookies and a fixed user agent.

It raises a `FetchError` subclass when it cannot fetch safely, and returns 4xx and 5xx answers for the caller to judge. It uses only the standard library, so it adds no dependency. Code that calls `safe_fetch` passes `resolver=` and `transport=` fakes in its tests. The only sockets the suite opens are in `test_netsafe.py`, which runs the real transport against a server it starts on loopback; nothing leaves the machine and no name is looked up.

## Fetch budget (L7)

`apps/sources/budget.py` keeps every source inside its daily request limit (Remotive: 4).

- **Rule:** scheduled requests may use `daily_fetch_limit - 1` a day. The last fetch is reserved for a retry inside a run or a manual run.
- **Where it is stored:** nowhere of its own. What is spent is the sum of `SyncRun.http_requests` for the source since 00:00 UTC, so it survives restarts.
- **Collectors:** call `budget.consume(run)` before every HTTP request, and `budget.consume(run, reserved=True)` for a retry or a manual run. Make the request only if it returns. Call it outside any transaction: it commits the count itself and raises `RuntimeError` inside one, because a rollback would erase a request that was really sent.
- **When it is spent:** `consume` raises `BudgetExhaustedError`. If the run fetched nothing, call `budget.record_skip(run)`: the run is stored as `skipped_budget`, is not complete, and so can never expire a job. It returns `True`, and logs a warning, on the second skip in a row.
- **No published limit:** 24 a day (the model default).
- **Midnight UTC:** a run may only fetch on the UTC day it started. `consume` raises `RunOutsideBudgetDayError` for a run still going after midnight; end it as partial and let the next run start a fresh count.

## Models and migrations (L4)

| App | Models |
|---|---|
| `catalog` | `Source`, `Company`, `Job`, `Posting`, `SyncRun` |
| `stats` | `DailyStat`, `MonthlyRollup` |
| `notify` | `Notification`, `EmailOutbox` |
| `submissions` | `Submission` (provisional fields, see below) |
| `common` | `RateLimitHit` |

Apply and test (needs MySQL, the test user must be able to create `test_ndc_jobs_local`):

```bash
.venv/bin/python manage.py migrate
make test          # full suite; schema and FULLTEXT tests need a real MySQL 8
make gate          # adds the migration drift check and the expand-only check
```

Rules that the tests enforce:

- **Expand-then-contract.** `scripts/check_migrations.py` fails on any column or table drop or
  rename. A deliberate contract step needs `# allow-contract: <reason>` in the migration file,
  and only after the release that stopped using the thing has been live for a deploy cycle.
- **Counters use `db_default`.** Raw `INSERT ... ON DUPLICATE KEY UPDATE` (`apps/common/upsert.py`)
  skips Python defaults, and strict mode rejects the row. Any new upsert model needs `db_default`
  on every NOT NULL column that is not in the lookup.
- **FULLTEXT is migration 0002** (raw SQL). InnoDB only searches committed rows, so tests of it
  need `django_db(transaction=True)`. Terms under 3 characters must fall back to `LIKE`.
- **Empty string means unknown** for `location_type` and `salary_period`; the API maps `""` to `null`.
- `role_type` is a plain string, not an enum, so adding a role never needs a migration.

Provisional: `Submission` fields. PRD v4.1 cites "the 14 fields from PRD v3.1", which is not in
the project. Reconcile before L16 (adding fields later is expand-only, so this is safe).

## Classifier and eligibility (L5, L6)

Both are pure functions (no database, no network) in `apps/ingest/`.

- `classify.py`: `classify_role(title)` returns `Classification(role_type, track, rule)`. Order: block
  list first, then positive rules (Security, Data & AI, Core, QA, Product, Software), default
  `Uncategorised`. `rule` records which rule fired, for audits and the weekly Uncategorised list.
- `eligibility.py`: `evaluate(EligibilityInput(...))` returns a label plus stored evidence. Only
  explicit evidence moves a job off `unclear`; conflicts and negations are `unclear`.

Fixing a wrong result: add the title to `tests/golden_titles.py` (classifier) or a case to
`tests/test_eligibility.py` FIRST, watch it fail, then change the rule. Never filter inside a source
adapter. The golden set must stay above 95% (it is 100% today); see `test_golden_accuracy_meets_the_prd_bar`.

Known limits, by design: titles only (no description), English only, `Network Engineer` and
`Systems Engineer` stay `Uncategorised` until an admin promotes them, and `Head of ...` titles are
classified by their keywords (only director, VP and chief titles are blocked).

## Deduplication (L08B)

`apps/ingest/dedupe.py` is the database-aware dedupe stage. It consumes a `ProcessedJob` from the pure L08A pipeline and stores/reuses `Company`, `Job` and `Posting` rows.

- Rule order: same-source → exact `dedup_key` within `[now - 14 days, now]` → ambiguous → new job.
- Same-source repeat: updates `last_seen_at`; only on a clean complete non-anomalous run resets `missing_runs`, clears `gone_at` and returns an `expired` job to `pending_review` (never auto-active; rejected/archived stay closed). No new job or posting.
- Cross-source exact match: attaches a new posting to the earliest open (`pending_review`/`active`) job created in the inclusive window ending at `now`, provided the job has no posting from the incoming source yet. Future-dated candidates are excluded; the first-inserted job keeps its page and fields.
- Ambiguous match (same normalized title/company, different `country-or-remote`): creates a new `pending_review` job and never auto-merges. Candidate rows are locked with `select_for_update()`.
- `record_job(processed, source, now=..., raw_payload=..., reset_expiry_state=...)` returns `DedupeResult(action, job, posting, created_job, created_posting, ambiguous_with)`. L08C passes `reset_expiry_state=False` while a run outcome is unknown, then calls `finalize_seen_postings()` only after a clean complete non-anomalous run. `record_job()` owns one short transaction and retries once on the expected `IntegrityError` or MySQL deadlock race.
- Cache: `Job.save()` bumps on create/reopen; `EXACT_MATCH` needs an explicit bump when `created_posting` is true; same-source posting-only updates do not need one.
- No migration is needed: the posting unique constraint, `dedup_key` index and `pending_review` status already exist.
- L08C owns `SyncRun`, `sync_source`, source health and cache orchestration; L09 owns source-specific expiry (`missing_runs` for complete-snapshot sources only). Call `record_job()` per processed record.

Full rules, field mapping and test matrix: [`docs/backend/deduplication.md`](../docs/backend/deduplication.md).

## Experience level

`Job.experience_level` is derived from the title by the pure function
`apps.ingest.classify.classify_experience(title)`; it is title-only (no years data) and returns
`junior`, `senior`, `lead`, or `unspecified` (never `mid`). Ingest stores it on the job and the
jobs API filters it with `?experience=...`.

## Admin (L13)

The admin lives at `/job/<ADMIN_PATH>/`. Create a user with
`.venv/bin/python manage.py createsuperuser`.

| Entry | What it is for |
|---|---|
| **Pending review** | The queue, oldest first. **Approve** and **Reject** on each row are one click; both are also bulk actions. A job leaves the queue when decided |
| **Uncategorised titles** | Open jobs no classifier rule recognised, from the last 7 days by default, with the rule that fired. Pick a role in the row and Save to promote one job; the track follows the role |
| **Jobs** | Everything, with filters and search. Set Verified, Featured and its end date, and the close date on a job's own page. Verified and Featured are also bulk actions |
| **Email outbox** | Filter by status `dead`, then "Queue dead emails again" once the cause is fixed |
| Sources | Source settings (enabled, limits, attribution); a source can be added here. Health and last success are recorded by sync runs |
| Companies, Postings, Sync runs, Notifications, Submissions | Read-only records |

Rules the admin enforces:

- **Status changes only through `apps/catalog/moderation.py`.** `status` is read-only in every
  form. Approve and reject work only from `pending_review`, lock the row, and are written to
  the admin history. A decision on a job also updates its employer submission.
- **Eligibility and its evidence are read-only.** They are written by the ingest rules. The
  human signal is the separate Verified badge, which never changes the label.
- **Promoting is not the fix.** It changes one job. The lasting fix is a rule in
  `apps/ingest/classify.py` plus the title in `tests/golden_titles.py`; the list says so on
  every visit and after every promotion. An Uncategorised job cannot be approved.
- **Feed text is never rendered.** Descriptions, raw payloads, errors and feed URLs are shown
  escaped, as text.
- **Personal data stays off list pages.** Recipient and contact details appear only on a
  record's own page.
- **Pipeline records are not added or deleted by hand.** Jobs, companies, postings, runs,
  notifications, emails and submissions come from code. Only a source can be added. Reject
  a job or disable a source instead of deleting it.
- **Changing data needs the change permission.** Staff with view permission alone can
  browse the lists; every action and row button is refused for them.
- **History is kept on the job.** Decisions and promotions made from either queue are in
  the job's History, which the queues link to.
