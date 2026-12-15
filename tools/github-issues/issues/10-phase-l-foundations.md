# [L01] Repository skeleton and tooling
milestone: Phase L: Local build
labels: type: task, area: backend, area: ci-cd
state: closed

## Context
New `backend/` Django project for Python 3.12 with hash-pinned dependencies, linting, typing and tests, per Task Plan L1.

## Delivered
- `backend/` with `config/`, `apps/{common,sources,ingest,catalog,notify,stats,submissions}`, `sources/`, `tests/`, `deploy/`
- `pyproject.toml` (`requires-python = ">=3.12,<3.13"`), ruff (lint and format), mypy strict with the Django plugin, pytest-django
- `requirements.in` compiled with `pip-compile --generate-hashes` to `requirements.txt`; install verified with `--require-hashes --only-binary=:all:`
- `.env.example` committed, `.env.local` and `*.bak` gitignored, Makefile with a `gate` target
- Follow-up still open: confirm each new dependency has a wheel on the cPanel host (see the wheel-check issue)

## References
Task Plan v3.1 L1

# [L02] Settings, database connection and strict SQL mode
milestone: Phase L: Local build
labels: type: task, area: backend, area: security
state: closed

## Context
One shared bootstrap loads the env file and installs the PyMySQL shim for `manage.py`, WSGI, cron commands, pytest and mypy. Settings split into base, local and production.

## Delivered
- `config/bootstrap.py` (single place for env loading and the PyMySQL shim) imported by every entry point and by `settings/base.py`
- MySQL 8.0 `utf8mb4` connection with `init_command = SET sql_mode='STRICT_TRANS_TABLES'`; `check_setup` command proves strict mode on a live connection (verified on MySQL 8.0.46)
- Production settings: DEBUG off, secure cookies, staged HSTS, nosniff, frame deny, referrer policy; `SECURE_PROXY_SSL_HEADER` deliberately not set until Passenger's forwarded headers are confirmed
- `manage.py check --deploy` shows only three deliberate warnings (W005, W021, W008)

## References
Task Plan v3.1 L2

# [L03] Mount parity: prove /job works the same locally and under Passenger
milestone: Phase L: Local build
labels: type: task, area: backend, area: frontend, priority: high

## Context
On the server Django sees paths without `/job` (`SCRIPT_NAME=/job`). Locally the Vite proxy strips `/job` and `FORCE_SCRIPT_NAME=/job` puts it back on generated URLs. The unit tests prove URL generation and routing, and the Vite proxy key was changed to a regex because a plain `/job` also captures `/jobs`. What remains is the browser proof, which the task plan marks as the gate for writing more URLs.

## Tasks
- [x] Settings: `FORCE_SCRIPT_NAME`, relative `STATIC_URL`
- [x] Tests: generated URLs carry `/job`, the URL conf matches paths without it
- [x] Vite proxy with the regex key `^/job(/|$)` so `/jobs` stays React
- [ ] Through the Vite port open `/job/health` (JSON with `python` and `db: "ok"`)
- [ ] Open `/job/` and confirm the redirect to `/jobs`
- [ ] Open `/job/<ADMIN_PATH>/`: the admin loads, CSS comes from `/job/static/`, the login form posts under `/job/`
- [ ] Confirm `/jobs` still renders the React listing
- [ ] Note any URL that loses its `/job` prefix and fix it before more routes are added

## Acceptance criteria
- All four URLs behave as described through the Vite proxy
- The result (pass or what failed) is recorded in a comment

## References
Task Plan v3.1 L3, System Design v2.1 section 3

# [L04] Models and migrations
milestone: Phase L: Local build
labels: type: task, area: backend, area: data
state: closed

## Context
The full schema from System Design section 5, built as Django migrations with expand-then-contract discipline.

## Delivered
- Models: `Source`, `Company`, `Job`, `Posting`, `SyncRun` (catalog); `DailyStat`, `MonthlyRollup` (stats); `Notification`, `EmailOutbox` (notify); `Submission` (submissions, provisional fields); `RateLimitHit` (common)
- Listing indexes `(status, posted_at)`, `(status, track, posted_at)`, `(status, role_type, posted_at)`, `dedup_key`; unique `slug` and `(source, external_id)`; unique keys for notifications, outbox idempotency and rate-limit windows
- Hand-written migration `catalog/0002` adding FULLTEXT on `title, company_name, description`; reverse tested
- `scripts/check_migrations.py` fails on any column or table drop or rename unless `# allow-contract: <reason>` is present; wired into `make gate`
- `apps/common/upsert.py` atomic counter upsert; found and fixed a strict-mode bug (`db_default=0` is required because raw upserts skip Python defaults)
- 16 schema tests on MySQL 8.0.46, including FULLTEXT search and 8 threads times 25 increments with no lost updates

## References
Task Plan v3.1 L4, System Design v2.1 section 5

# [L04X] Common utilities delivered with the scaffold: MonitoredCommand, heartbeat, slugs
milestone: Phase L: Local build
labels: type: task, area: backend, area: monitoring
state: closed

## Context
Small shared pieces that every later command and model relies on.

## Delivered
- `MonitoredCommand`: heartbeat on start, success and fail, MySQL `GET_LOCK` so overlapping runs exit quietly, one JSON log line per run, non-zero exit on failure
- `heartbeat.ping`: HTTPS-only, never raises, empty URL disables it
- `check_setup` smoke command
- `make_slug`: readable title plus a random 8-character id, generated once, stable after title edits, can never equal a reserved route word
- `/job/health` returning `python`, `django`, `db`, `release`, 503 when the database check fails

## References
Task Plan v3.1 L4a and L14, System Design v2.1 sections 4 and 10

# [L04A1] Database-backed rate limiting with keyed daily hashes
milestone: Phase L: Local build
labels: type: feature, area: backend, area: security, priority: high

## Context
Passenger workers share no memory and there is no Redis, so limits live in MySQL (`RateLimitHit` and the atomic `increment` helper already exist). A plain hash of an IPv4 address can be reversed by brute force. The key is `HMAC(HMAC(master_secret, utc_date), client_ip)`, so it cannot be reversed and yesterday's hashes cannot be linked to today's.

## Tasks
- [ ] `apps/common/ratelimit.py`: derive the daily key from the master secret and the UTC date, hash the client IP
- [ ] `hit(scope, ip, limit, window)` using the atomic upsert, returning allowed or denied and the remaining budget
- [ ] Client IP resolution: `REMOTE_ADDR` today; read `CF-Connecting-IP` only when the peer address is inside Cloudflare's published ranges (the origin stays directly reachable)
- [ ] Limits as configuration: submissions 3 per hour and 10 per day per key, confirmation endpoint 10 per hour, admin login 5 failures per 15 minutes per key and per username
- [ ] Purge rows older than 24 hours (used by `purge_old`)
- [ ] A decorator or helper for views that returns 429 with `Retry-After`

## Acceptance criteria
- The hash differs per day and is not reversible from stored values (test)
- Concurrent requests from several workers never lose a count (threaded test on MySQL)
- A spoofed `CF-Connecting-IP` from a non-Cloudflare peer is ignored (test)
- No raw IP is ever stored or logged

## References
Task Plan v3.1 L4a, System Design v2.1 section 8 (Rate limiting)

# [L04A2] safe_fetch: the one hardened helper for fetching URLs we did not choose
milestone: Phase L: Local build
labels: type: feature, area: backend, area: security, priority: high

## Context
Anything that fetches a third-party URL (`check_links` now, previews or logos later) is a server-side request forgery risk. Validating a hostname once is not enough because DNS can change its answer on the second lookup (rebinding). `/job/out/<id>` only redirects and never fetches, so it does not use this helper.

## Tasks
- [ ] `apps/common/netsafe.py` with `safe_fetch(url)`; allow only `http` and `https`, ports 80 and 443
- [ ] Resolve the hostname once and reject the request if ANY returned address is non-global (loopback, private, link-local, multicast, reserved, IPv4-mapped IPv6, cloud metadata ranges)
- [ ] Connect to the pinned IP with the original `Host` header and TLS server name, so a second DNS answer cannot redirect the connection
- [ ] Follow redirects manually, at most 3 hops, repeating every check on each hop
- [ ] Hard timeouts, response size cap, no cookies or credentials, a fixed user agent that names the board
- [ ] A client that is injectable so tests never touch the network

## Acceptance criteria
- Tests cover private, loopback, IPv6, decimal and octal IP forms, redirect to a private address, and a rebinding resolver that changes its answer on the second lookup
- No code path outside this helper fetches an untrusted URL

## References
Task Plan v3.1 L4a, System Design v2.1 section 8 (SSRF and redirects)

# [L04A3] Shared file cache, cache keys and version bump
milestone: Phase L: Local build
labels: type: feature, area: backend, priority: medium

## Context
The 09:00 EAT digest sends many readers to job pages within minutes, and a cold Passenger start costs 1 to 2 seconds. A file cache shared by all workers (not per-process memory) absorbs the spike. Invalidation is a version number bumped after each sync, not per-key deletion.

## Tasks
- [ ] Configure Django's file-based cache in `~/jobsboard-cache/<env>/` (outside the web root, mode 700) with a local equivalent
- [ ] `apps/common/cachekeys.py`: namespaced keys that include a global version, `bump_version()`, normalised query-string keys for the listing
- [ ] Bump the version after any sync that changed a job, on expiry, and on admin edit
- [ ] Never cache responses that set cookies
- [ ] Watch disk quota and inode use (read by `rollup_stats`)

## Acceptance criteria
- Cache hit, miss and invalidation after a bump are tested
- Two query strings that differ only in parameter order share a cache entry

## References
Task Plan v3.1 L4a and L11, System Design v2.1 section 9

# [L05] Role classifier: classify_role(title)
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data
state: closed

## Context
The single function that decides a job's role and track (PRD section 5). Pure, with no database or network.

## Delivered
- `apps/ingest/classify.py`: normalisation, block list first, positive rules in priority order (Security, Data and AI, Core, QA, Product, Software), default `Uncategorised`, each result records the rule that fired
- 19 role values across six tracks; `Uncategorised` never gets a track
- Word-boundary matching only (the old bare `'eit '` bug cannot recur)
- Golden set of 128 titles in `tests/golden_titles.py` covering every past bug (civil engineer, sales engineer, director titles, AI research, Oracle finance, Shopify, React Native, web designer) and accuracy asserted above the PRD's 95% bar (currently 100%)
- Found and fixed four rules while testing (Vue.js, automation engineer stealing QA, platform reliability mislabelled)

## References
Task Plan v3.1 L5, PRD v4.1 section 5

# [L05B] Real-world golden set: port mapRoleType and add 100 reviewed titles
milestone: Phase L: Local build
labels: type: task, area: data, area: testing, status: needs-input, needs: maintainer, priority: high

## Context
The classifier was written from the PRD rules and the task plan's regression list. The old PHP `mapRoleType()` was never available, so quirks that function encoded may be missing. The PRD also says the first 100 labelled real jobs are hand-reviewed and become the golden test set. Real titles will find rules the synthetic set cannot.

## Tasks
- [ ] Provide the PHP `mapRoleType()` source (or a list of real titles it classified, with the expected result)
- [ ] Add every title it handled specially to `tests/golden_titles.py`; fix any that fail by changing the rule, not the expectation
- [ ] After the first live Remotive and We Work Remotely syncs, export the first 100 titles with their classification
- [ ] Hand-review them, label the correct role, and add all of them to the golden set
- [ ] Review the weekly Uncategorised list and promote or block recurring titles with tests
- [ ] Re-check accuracy stays above 95%

## Acceptance criteria
- Golden set grows to include at least 100 real titles, each with a reviewed label
- Every regression is a test before it is a rule change

## References
PRD v4.1 section 5, Task Plan v3.1 L5

# [L06] Eligibility rules with stored evidence
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data
state: closed

## Context
The trust layer of the product (PRD section 6): will this role actually hire me from Africa. Every label stores the phrase that justified it.

## Delivered
- `apps/ingest/eligibility.py`: `evaluate(EligibilityInput)` returns Africa-based, Open worldwide, Unclear or Restricted plus evidence such as `"kenya" in location`
- Only explicit evidence moves a job off Unclear; conflicts, negations ("worldwide except Kenya") and ambiguous regions (EMEA, MENA, timezone ranges) resolve to Unclear
- The location field is authoritative; a description is a weaker second opinion; titles never make a job Restricted
- Negated non-African places are ignored ("anywhere excluding the US"); evidence never spans a comma
- About 70 test cases including realistic job-feed location strings; labels match the database choices
- Found and fixed five defects by probing (Papua New Guinea, "not available in Nigeria", "Not US based", comma-spanning evidence, timezone ranges)

## References
Task Plan v3.1 L6, PRD v4.1 section 6
