# NDC Community Job Board (Job Aggregator): Project Brief

Nairobi DevOps Community · 22 December 2026 (admin access hardening)

**Context:** the PRD, System Design and Task Plan are the source of truth. This brief is the short instruction set for coding work. If it conflicts with those documents, the documents win; fix the brief. The legacy PHP backend is being retired: do not write new PHP. There are no user accounts or auth for visitors. Jobs are collected from external sources, stored in our own DB, and displayed. Every job has its own page and an Apply button that goes to the ORIGINAL application URL through a tracked, validated redirect.

## Tech Stack

- Frontend: React + TypeScript + Tailwind (existing). ESLint + Prettier.
- Backend: Python 3.12 + Django 5.2 LTS (pinned `>=5.2,<5.3`), PyMySQL, httpx, lxml, Pydantic.
- Database: MySQL 8.0.44 on cPanel, utf8mb4.
- Hosting: cPanel (CloudLinux) via Setup Python App (Passenger), SSH, cron. DNS on Cloudflare (DNS only), registrar NameSilo.
- Backups: encrypted (age) to Cloudflare R2 with bucket lock and lifecycle rules.
- Application mail: Amazon SES SMTP, through an outbox table.
- Browser automation: Playwright on GitHub Actions only, never on cPanel.
- Testing/quality: pytest, ruff (lint + format), mypy; zero SonarQube warnings or code smells before any phase is marked done.

## Verified environment facts (do not re-litigate; re-verify if the host changes)

- Interpreters live under `/opt/alt/pythonXYZ/`, not on PATH. Python and venvs come from cPanel Setup Python App; venv root is `/home/nairobid/virtualenv/<app>/3.12/`.
- Django 6.x requires MySQL 8.4+. The host runs 8.0.44, so stay on Django 5.2 LTS until the host DB is upgraded. Never run an unpinned `pip install django`.
- Django uses PyMySQL through a shim (`pymysql.install_as_MySQLdb()` plus the `pymysql.version_info` override) in ONE shared module imported by `manage.py`, the Passenger entry point, and every cron script.
- No compiler assumptions: wheels only. Install with `pip install --require-hashes --only-binary=:all: -r requirements.txt`; a dependency without a wheel is rejected.
- No Chromium on the host and the server is memory-pressured. Browser work runs on GitHub Actions.
- Cron: in the cPanel form, put ONLY the command in the Command field (schedule goes in the schedule fields). Use absolute interpreter paths, e.g. `/home/nairobid/virtualenv/<app>/3.12/bin/python /home/nairobid/<app>/manage.py <command> >> /home/nairobid/logs/<name>.log 2>&1`. Wrap with `flock -n`. Bare `php`/`python` in cron resolves to the wrong binary.
- Set a real `MAILTO`, but treat heartbeats as the primary failure signal (see Operations).
- Secrets: `~/config/*.env`, mode 600, outside the web root. Never in git, never in chat.
- Passenger is **proven** on staging and production. Mount folders `~/jobsboard-mounts/<env>/` must be mode 755. The registry URI is only a label while the mount `.htaccess` serves `/job`. Django sees paths without `/job` (`SCRIPT_NAME=/job`).

## Architecture

- Collectors fetch and emit RAW records only. A shared pipeline then runs: validate (Pydantic) -> normalize -> classify -> eligibility -> dedupe -> store -> anomaly check -> expiry. Adding a source never touches pipeline code.
- Source config: one YAML file per source (slug, kind, runner `cpanel`|`actions`, schedule, `daily_fetch_limit`, `freshness_limit_hours`, urls, response key, robots policy, attribution, field mapping). Generic kinds: `api_json`, `rss`, `greenhouse`, `lever`, `ashby`, `jsonld`, `html_selectors`, `playwright`. Custom adapter class only when a source's structure is unusual.
- cPanel cron runs HTTP adapters. GitHub Actions runs Playwright adapters and publishes `bundle.jsonl` + `manifest.json` (schema_version, run_id, key_id, per-source status/counts, SHA-256, HMAC signature). A cPanel cron job PULLS the bundle, verifies HMAC with `hmac.compare_digest` and checksum, rejects an already-imported run_id and any bundle older than 48 hours, validates every record, then feeds the same pipeline. No public write endpoint for scrapers.
- Django serves, all under `/job/`: job pages `/job/<slug>` with `JobPosting` JSON-LD, the JSON API `/job/api/*`, `/job/out/<id>`, `/job/health`, `/job/health/freshness`, `/job/sitemap.xml`, `/job/static/*` (Apache), and the admin at a secret path. React keeps `/jobs` (listing). Do not mount Django at `/jobs`. `/api/luma/*` and `/api/imagesCloudinary.php` are existing PHP proxies: leave them alone.
- Layout: `config/` (settings, wsgi, DB shim), `apps/common/` (safe_fetch, ratelimit, heartbeat, MonitoredCommand, cache helpers), `apps/sources/`, `apps/ingest/` (validate, normalize, classify, dedupe, pipeline), `apps/catalog/` (models, admin, API, views, sitemaps, health), `apps/notify/`, `apps/stats/`, `apps/submissions/`, `sources/*.yml`, `tests/`.
- Management commands, each called by cron and each extending `MonitoredCommand`: `sync_source <slug>`, `import_bundle`, `expire_jobs`, `check_links`, `send_outbox`, `notify_digest`, `notify_weekly`, `rollup_stats`, `purge_old`.

## Code Quality

- Clean, readable, maintainable code. Type hints everywhere, mypy clean. Pydantic models for (a) the normalized internal job and (b) each source's RAW response shape.
- Separate concerns: collectors (HTTP/parse only), pipeline (normalize/classify/dedupe), models/queries (DB), views/API (HTTP). Never mix HTTP calls, parsing, and ORM queries in one function.
- Inject the HTTP client so collectors are testable without the network.
- All code passes ruff, mypy, ESLint, Prettier. pytest tests are required for normalizers, classifier, dedupe, expiry logic, anomaly breaker, fetch budget, outbox backoff, rate limiting, `safe_fetch`, API client error handling, and queries. Frontend: `tsc --noEmit` clean. The production-settings deploy check (`backend/scripts/check_deploy.py`) allows only the documented deliberate warnings and fails on any unexpected warning.

## Third-Party Sources

- Each source gets its own adapter mapping its response into ONE internal schema. Fetch via scheduled cron, never per page load; serve from our DB.
- Isolate sources: one source down, timing out, or rate-limiting must never affect others.
- Respect rate limits. Remotive allows 4 fetches a day: schedule 3 runs (`0 2,10,18 * * *`) and keep 1 fetch in reserve for a retry or a manual run. Count requests in `sync_run.http_requests` and call `budget.consume()` before every request. Retry with exponential backoff, capped attempts. Never trust a `limit` parameter; count what was received.
- Log every failed fetch/parse with the source and reason. A failed, partial, skipped or anomalous fetch NEVER expires or deactivates listings.
- Check robots.txt and terms for every new source and record the result on the source row. Never bypass authentication, CAPTCHAs, or access controls. Do not enable stealth/anti-bot features in any library.
- Show attribution ("via Source") and link back where the source's terms require it.

## Deduplication

Implemented in `backend/apps/ingest/dedupe.py`; contributor detail is in `docs/backend/deduplication.md`.

1. Same source: UNIQUE (source, external_id). A repeat sighting updates `last_seen_at`; on a clean complete non-anomalous run it resets `missing_runs` to 0, clears `gone_at`, and returns an `expired` canonical job to `pending_review` (clearing `expired_at`, never auto-active). Incomplete or anomalous runs do not reset expiry state. It never creates another job or posting.
2. Cross-source: `dedup_key = sha256(normalized title | normalized company | country-or-remote)`; a match against an open (`pending_review`/`active`) job whose `created_at` is in the inclusive window `[now - 14 days, now]` attaches the new posting to the existing job, provided the job has no posting from the incoming source yet. Future-dated candidates are excluded. First-inserted job keeps its page and fields.
3. Ambiguous matches (same normalized title and company, different `country-or-remote`) create a new job in `pending_review` and are never auto-merged. Exact matches take precedence over ambiguity. Distinct `external_id` listings from one source create separate jobs.

## Database

- Django-owned schema. Tables: `source` (health, limits), `company`, `job` (canonical, unique `slug`, `dedup_key`, status), `posting` (one per source listing: external_id, source_url, apply_url, apply_url_status, payload_hash, first/last_seen_at, missing_runs), `sync_run` (status, complete, http_requests, fetched, accepted, rejected, would_expire, anomaly, accepted_by), `daily_stat`, `monthly_rollup`, `notification`, `submission`, `email_outbox`, `rate_limit_hit`.
- Job status: `pending_review`, `active`, `expired`, `archived`, `rejected`.
- Indexes on (status, posted_at), (status, track, posted_at), (status, role_type, posted_at), `dedup_key`; MySQL FULLTEXT on title/company/description via a raw-SQL migration. Paginate every listing query; never load the full table.
- Schema changes ONLY through Django migrations, committed to git, **expand-then-contract**: every migration must work with the previous release so an automatic code rollback is safe. No hand-edited tables, no duplicate indexes. Dump before `migrate`.
- Counters and rate limits use atomic upserts (`INSERT ... ON DUPLICATE KEY UPDATE x = x + 1`).
- Expiry: for a `complete_snapshot` source (for example Remotive), a posting counts as gone only after two consecutive complete, non-anomalous runs omit it. Rolling-window feeds (`complete_snapshot = false`, for example RSS) **never** expire by absence — only by age (45 days) or close date; employer listings expire by close date, else 60 days. When all postings of a job are gone it becomes `expired`. Absence-based expiry runs at the end of each sync; `expire_jobs` handles age and close dates only. Keep the page with a "closed" notice, drop the JSON-LD, return **410 after 5 days** (confirm against Google's current job-posting guidance before implementing).
- Anomaly breaker (per source, tunable): hold the run, expire nothing and alert when accepted count falls below 60% of the median of the last 5 complete runs, rejected records exceed 20% or the shape changed, or the run would expire more than 30% of active postings.
- `check_links` samples apply URLs weekly and fetches ONLY through `safe_fetch`.
- Nightly `mysqldump` kept 7 days locally; encrypted copy to R2 (see Operations).

## Security

- All external data is untrusted. Descriptions are stored as PLAIN TEXT; any HTML goes through an allowlist sanitizer. Escape on render.
- URLs must be `http`/`https`; reject others at ingest and again at render. `/job/out/<id>` takes an id, never a URL, redirects only, and never fetches the target.
- Any code that fetches a URL we did not choose uses `apps/common/netsafe.safe_fetch`: ports 80/443 only, resolve once and reject if any address is non-global, connect to the pinned IP with the original Host/SNI, follow at most 3 redirects revalidating each hop, timeouts and size cap.
- ORM or parameterized queries only; no string-built SQL.
- Validate response shape from every source before processing; never assume fields exist.
- Public write path is employer submission only: honeypot, rate limit, signed single-use token (48 hours), plain text, always `pending_review`. Store the submission first; send mail only through `email_outbox`.
- Rate-limit keys: `HMAC(HMAC(master_secret, utc_date), client_ip)` stored in `rate_limit_hit` (database, not memory), purged after 24 hours. Behind Cloudflare, read `CF-Connecting-IP` only when the peer is inside Cloudflare's ranges.
- `DEBUG=False` in staging and production, strict `ALLOWED_HOSTS`, staged HSTS, secure cookies, nosniff, frame deny, referrer policy. Admin: path from `ADMIN_PATH` (never committed or referenced in public code), strong password, TOTP enforced server-side, custom views wrapped in `admin_view`, login rate limit (5 failures per 15 minutes per key; per-username rule per PRD SEC-8), SSH clear command, alerts on logins and lockouts.
- Supply chain: hash-pinned wheels-only requirements, `pip-audit`, restricted deploy key, GitHub environment protection on production.

## Role Classification

All sources call ONE function, `classify_role(title)` in `apps/ingest/classify.py`. It checks the non-tech block list FIRST (civil/electrical/mechanical engineers, sales/account/director titles, recruiters, finance/Oracle/SAP, designers, WordPress/Shopify/React Native, AI research) before any positive match. The default for unmatched titles is `Uncategorised`, never a DevOps-adjacent type. Use word-boundary regexes, not bare substrings (the legacy PHP `'eit '` entry was a bug). If a source surfaces a misclassified title, the fix is always to add the term to the block list in `classify.py` plus a regression test, never to filter at the adapter level. `role_type` is classifier-defined string data (not a fixed enum): the frontend `RoleType` type is `string` and its filter options come from `facets.role_type`, never a hardcoded union. `Uncategorised` is an internal state for the weekly admin promotion list and is never returned in the public listing, facets or filter values. Tracks: Core, Security, Software, Data & AI, Product, QA.

## Frontend

- Keep the `/jobs` listing and design; rewrite `useJobs.ts` per Task Plan L15 (page owned by the caller, `refetch`, new URL and shape). `VITE_API_URL` becomes `/job/api`.
- Never request more rows than the API cap (default 20, max 50). Use `stats`, `facets` and `source_status` instead of fetching 1,000 rows to count.
- Loading, empty, and error states for all fetches. On 5xx or network failure show the last good response for the same query (`sessionStorage`, 10 minutes) with a "showing saved results" banner; Retry must genuinely refetch. Per-source "temporarily unavailable" banner driven by source health.
- Responsive, accessible markup; respect reduced motion. Document the frontend build steps before upload.

## Operations

- Heartbeat: every cron command pings its own dead-man check (start, success, fail) via `HC_URL_<COMMAND>` from the env file. A missing ping alerts.
- Off-host monitors: uptime on `/jobs` and `/job/health`; freshness on `/job/health/freshness` (503 when a source is past its limit or an outbox row is dead); TLS expiry on the origin (alerts at 21 and 7 days); storage and backup canary through GitHub Actions with a read-only R2 token.
- Cache: shared file cache with version bump after each sync, `Cache-Control` per content type, `stale-if-error`. `/job/out/*`, `/job/health*`, `/job/api/submit*` and admin are `no-store`. `notify_digest` pre-warms the pages it links.
- Backups: age-encrypted to R2, private key offline only, bucket lock and lifecycle set from the Cloudflare dashboard only. First restore test with real data in Phase 1, then before launch and quarterly.
- Exit triggers for the shared host: any LVE limit above 70% p95 for 3 days, 3+ host-caused 503s in 7 days, or host-caused SLO misses two months running.
- Certificate: the wildcard certificate's recorded expiry was 19 Dec 2026 and renewal under Cloudflare DNS is untested; confirm the current state. Fallback is a non-wildcard HTTP-validated certificate for named hosts (decision D4).

## Deployment

- Staging branch `pre-staging`, production branch `main`. Deploy over SSH with the restricted deploy key: upload to `releases/<env>/<timestamp>`, `pip install --require-hashes --only-binary=:all:`, dump, `migrate`, `collectstatic`, atomic `current` switch (keep 5), restart, health check five times over 60 seconds requiring the `python` key and `db: ok`. On failure the workflow relinks the previous release automatically, restarts, alerts and fails. Migrations are never reversed automatically.
- Backend and frontend workflows share concurrency group names. No frontend deploys on a DNS-change day.
- Never commit or deploy secrets. `.env.example` templates only.
- Run `pip check`, `pip-audit`, `manage.py check --deploy` and the full test suite before every deploy.

## Current status and open items

- Proven: Python 3.12 venv, Django 5.2.19 + PyMySQL against MySQL 8.0.44, cron with absolute interpreter paths, outbound HTTPS to Remotive, Passenger serving Django on staging and production, strict SQL mode on staging, R2 backup chain and scheduled run, Cloudflare nameserver delegation, SES DKIM CNAMEs.
- The Django backend is built locally first; the skeleton on the server is a proof and will be replaced by the first real release.
- Still to prove: certificate renewal under Cloudflare DNS, cPanel Resource Usage under load, idle spin-down delay, forced commands for the deploy key, SES production access.
- PHP retirement: no shadow run. Tag `php-final`, archive the dump to R2 and test the decrypt first, and answer whether production `/jobs` still calls the PHP API (D1) before removing it.
