# NDC Jobs Board: Task Plan

Nairobi DevOps Community · 22 December 2026 (admin access hardening)
Companion documents: PRD, System Design, Project Brief

**Order of work:** **S** server baseline and cleanup, then **L** local build, then **D** first deploy. S and the early L steps can run in parallel; D waits for both. Tick boxes as you go. Items marked **[Proven]** need your output pasted back before they are closed. Anything marked **Unverified** must be confirmed against vendor documentation before it is relied on.

---

## Immediate priorities (priority order)

1. **Confirm the origin certificate state now (S3).** The wildcard certificate's recorded expiry was **19 Dec 2026**, and renewal under Cloudflare DNS was never proven. Run `openssl s_client` against the origin and record the current expiry. If it lapsed or will not renew, issue the non-wildcard HTTP-validated certificate for the named hosts immediately (decision D4).
2. **Secure the accounts underneath the app:** 2FA everywhere (S1) and SSH keys (S8).
3. **Confirm D4, D7 and D8:** certificate fallback, SLO and exit-trigger thresholds, and the monitoring service.
4. **Create the off-host monitors (S5):** uptime on `/jobs` and `/job/health`, and TLS expiry on a DNS-only hostname. They need no new code.
5. Confirm R2 object `lifetest/a.txt` is gone (proof that lifecycle deletion works) and delete `locktest/e.txt` (its lock has expired).
6. Finish the DNS sign-off items in S1.

---

## Dates to keep

- **Past due, confirm outcome:** wildcard certificate expiry (19 Dec 2026).
- **23 Dec 2026:** `talks` certificates expire; add the DNS records when that VM goes live.
- **15 Nov 2027:** R2 token expires; rotate before.
- **Yearly:** rotate the deploy key and the bundle HMAC key.
- **Quarterly:** restore test from R2.

---

## S. Server baseline (do before the first deploy)

### S1. DNS sign-off

- [ ] Remove the `talks` lines and fix the `www` line in `names.txt` (plain `www.nairobidevops.org A`, not a pasted markdown link). Re-run the diff against `ns1.cloudoon.com` (use `ns2.cloudoon.net` if it times out). Expect every line OK. Any DIFF on MX, TXT or CNAME is a defect.
- [ ] Confirm `cpanel`, `cpcalendars`, `cpcontacts`, `whm`, `webdisk`, `ftp`, `autodiscover`, `autoconfig` all return the origin IP from `damian.ns.cloudflare.com`. `staging` and `webmail` are DNS only (seen 18 Nov 2026).
- [ ] Cloudflare SSL/TLS mode recorded. If anything is proxied, Full (strict).
- [ ] 2FA on Cloudflare, NameSilo, GitHub, the host (cPanel and client area) and the admin mailbox, with recovery codes stored offline. Registrar lock on at NameSilo. Recovery contacts documented.
- [ ] Check whether anyone emailed `@ndc` addresses while its MX was missing (Microsoft 365 message trace, and ask the users).
- [ ] Keep the old Truehost zone untouched until one stable week after sign-off.

### S2. Mail

- [ ] Email Routing: `nairobidevops.org` is Remote (**Proven** 18 Nov 2026). Set `ndc.nairobidevops.org` to Remote and reload to confirm it is bold. `africadevopssummit` has no mail: skip.
- [ ] Inbound tests: personal Gmail to `lawrence.juma@nairobidevops.org`; a Microsoft account to an `@ndc` address.
- [ ] Check cPanel Email Accounts: the third mailbox (besides `nairobid` and `staging-test@`) and whether `staging-test@` holds anything needed.
- [ ] **SES route (decision made, nothing built):** verify the sending identity on `nairobidevops.org`; confirm the three DKIM CNAMEs show verified in the SES console; set a custom MAIL FROM subdomain with its MX and SPF records in Cloudflare; request production access (sandbox status unknown; AWS can take a day or more); create SMTP credentials into the env files only.
- [ ] Acceptance test: send through SES to Gmail; Show original must read `dkim=pass` and `dmarc=pass`.
- [ ] Later: change the DMARC `rua` and `ruf` mailboxes; review SPF once SES is live.

### S3. Certificate

- [ ] Set apex and `www` to DNS only; run AutoSSL in cPanel SSL/TLS Status; paste the exact result. Then `curl -vI --resolve nairobidevops.org:443:<origin-ip> https://nairobidevops.org` and `openssl s_client` for the expiry. Record both.
- [ ] Decide the fallback (D4): a non-wildcard certificate for the named hosts with HTTP validation. If the test shows the expiry will not move, issue it immediately.
- [ ] TLS expiry monitor on a DNS-only hostname with alerts at 21 and 7 days (see S5).
- [ ] After renewal is proven: delete the `_acme-challenge` and `_cpanel-dcv-test-record` TXT records.

### S4. R2 protection and backups

- [ ] Create the six real rules from the Cloudflare dashboard: lock `daily/` 14 days, `weekly/` 30, `monthly/` 30; lifecycle delete after 35, 100 and 400 days.
- [ ] Confirm `lifetest/a.txt` is gone; then delete the `locktest/` and `lifetest/` rules and objects with `rclone delete`.
- [ ] Upload the legacy PHP archive dump `nairobid_jobs_staging-20261114-222604.sql.gz` to R2 encrypted, download it, decrypt it on the laptop, and confirm it is a valid dump. Also dump the PHP production database if it holds anything.
- [ ] Production backup cron (`15 22 * * *`, lock `backup-production.lock`, log `backup-production.log`) and an `|| echo ... >> log` suffix on both dump crons.
- [ ] Add the size sanity check to `jobsboard-r2-upload.sh`: fail if a new dump is under 50% of the previous one.
- [ ] Verify the age private key is stored offline in two places, and that the R2 credentials are stored separately from the encrypted archive.

### S5. Monitoring

- [ ] **Choose the dead-man switch service (D8).** Check the free-tier check count and alert channels before creating anything.
- [ ] Backup check: set `HC_PING_URL`, ping on start, success and fail from `jobsboard-r2-upload.sh`.
- [ ] One dead-man check per cron command with these windows: `sync_source remotive` 9 h, `sync_source weworkremotely` 7 h, `expire_jobs` 25 h, `send_outbox` 30 min, `notify_digest` 25 h, `notify_weekly` 8 d, `check_links` 8 d, `rollup_stats` and `purge_old` 25 h, `import_bundle` 2 h. Create these as the commands are built (L14); record each URL in the env files only.
- [ ] Off-host uptime monitor: `/jobs`, `/job/health`, one stable job page (once it exists), 5-minute interval, alert after 2 failures.
- [ ] Freshness monitor on `/job/health/freshness` (once built in L11).
- [ ] TLS expiry monitor: warning at 21 days, critical at 7.
- [ ] Storage monitor: scheduled GitHub Actions job, read-only R2 token, alert near 8 GB or on an unexpected drop in object count.
- [ ] Backup canary in the same job: alert if the newest `daily/` object is older than 26 h or under 50% of the median of the last 7.
- [ ] Alerts to Telegram with an email fallback; critical versus warning routing as in System Design section 10.
- [ ] Prove it: one forced failure and one forced missed run must both alert, for each class (backup, cron command, uptime, canary).

### S6. Strict SQL mode

- [ ] Staging **Proven** 18 Nov 2026 (live connection reports `STRICT_TRANS_TABLES`). Production gets it through the first real deploy, not a hand edit.

### S7. Server cleanup (test files)

Run `ls` on each path first and delete only what you recognise. Do not touch the keep list in System Design section 2.

**Django test leftovers**

- [ ] `~/virtualenv/jobsboard-production-keep` and `-keep2`.
- [ ] `~/jobsboard-production-app-keep*`.
- [ ] `~/htaccess.production.mount*.bak` and `~/htaccess.staging.bak`.
- [ ] `~/jobsboard-proof`, `~/jobsboard-stubs`, `~/jobs-py-spike`, and the `proof1` and `proof2` folders.
- [ ] `~/bin/jobsboard-backup.sh.bak`.
- [ ] `base.py.bak` inside the staging skeleton release.
- [ ] Skeleton releases in `~/jobsboard-releases/staging/` and `~/jobsboard-releases/production/` (replaced by the first real release). **Caution:** removing the target of `current` makes `/job/health` fail, and the frontend deploy health gate then fails. Either leave the skeletons until the first real deploy swaps them, or set the Actions variables `STAGING_DJANGO_ENABLED` and `PRODUCTION_DJANGO_ENABLED` to `false` first and back to `true` at deploy.
- [ ] Registry: remove the stale Python 3.9 `jobsboard-proof` entry at `staging.nairobidevops.org/job` after checking what removal deletes. Keep `jobsboard/staging`, `jobsboard/production` (`jobprod`) and `naidevops`.
- [ ] Decide whether to keep `nairobid_restoretest` for the quarterly restore test (recommended: keep, empty it).

**Legacy PHP retirement** (only after the PHP dump is in R2 and decrypted, after D1 is answered, and after confirmed production cutover to Django or an approved maintenance state — never remove legacy databases, links, crons or workflows while production still depends on them)

- [ ] Tag `php-final` in git.
- [ ] Drop the PHP databases and their users whole (`nairobid_jobs_staging`, and the PHP production database, whose exact name you should confirm in cPanel).
- [ ] Remove the PHP crons from cPanel and their logs.
- [ ] Remove `~/backend-releases`, `~/backend-staging-releases`, the `jobs-api` links in `public_html` and `public_html/staging`, and the `jobs-api` rules and bypass in the `.htaccess` template.
- [ ] Delete `~/config/backend-config.php`, `backend-config-staging.php`, `staging-secrets.env.php`, and the `.save`, `.save.1`, `.save.2` copies.
- [ ] Delete old `nairobid_jobs_staging-*` dumps by hand (the 7-day prune no longer matches them).
- [ ] GitHub: delete the two deactivated PHP workflows and the secrets `BACKEND_REMOTE_PATH` and `BACKEND_STAGING_REMOTE_PATH`.
- [ ] Verify that any `backend/` folder remaining on the host is the retired PHP application before deleting anything; **preserve the current Django `backend/`** tree in the repo (history keeps the PHP version).

### S8. Documents and access

- [ ] Set up SSH key login and confirm it works in a second session, then ask the host to disable password login. Record the answer if refused.

- [x] Commit this document set (PRD, System Design, Task Plan, Project Brief) under `docs/`.
- [ ] Create the architecture diagrams from the Mermaid blocks in System Design (the Mermaid source is authoritative).
- [ ] Create `docs/runbooks/` in the repo with the eleven runbooks listed in System Design section 16 (start with stubs; fill each as its feature lands).
- [ ] Confirm whether the host allows forced commands in `authorized_keys` (D9); if yes, create the restricted deploy key and the `~/bin/deploy-gate.sh` wrapper.
- [ ] GitHub: environment protection on `production` with the maintainer as required reviewer; pin Actions to commit SHAs.
- [ ] Generate the master secret for rate-limit keys and the first bundle HMAC key (with `key_id`) into the env files only.

**Gate:** one stable week after DNS sign-off before the Truehost zone is deleted.

---

## L. Local build (start now, in this order)

- [ ] **L1. Repo and tooling (scaffold and tooling verified; `sources/*.yml` pending).** `backend/` with `config/`, `apps/{common,sources,ingest,catalog,notify,stats,submissions}`, `sources/`, `tests/`. `pyproject.toml` with `requires-python = ">=3.12,<3.13"`, ruff, mypy settings, pytest. `requirements.in` plus `pip-compile --generate-hashes` to `requirements.txt`; `requirements-dev.txt` with pip-tools; install check with `--require-hashes --only-binary=:all:`. `.env.example` committed, `.env.local` gitignored, `*.bak` ignored. Every dependency installs from a wheel. Already implemented: the directory layout, tooling, lockfiles and ignore rules — do not recreate. Still required to close L1: the launch `sources/*.yml` definitions (schema, loader and definitions land with their collectors in L7/L10, tracked as L07A).
- [x] **L2. Settings and database (verified).** Local MySQL 8.0 database in `utf8mb4`. One shared module loads the env file for `manage.py`, WSGI and cron commands. `OPTIONS` includes `charset` and `init_command` for strict mode. `manage.py check` clean; `SELECT @@SESSION.sql_mode` shows strict. Production settings carry the security block from System Design section 8 (staged HSTS, secure cookies, nosniff, frame deny, referrer policy); `manage.py check --deploy` shows only the deliberate `W005`, `W021`, `W008` warnings (plus `W009` with a placeholder key) and fails on anything else. Do not set `SECURE_PROXY_SSL_HEADER` until what Passenger forwards is confirmed.
- [x] **L3. Mount parity (verified in #524).** Locally Django sees paths without `/job` while generating URLs with it (Vite proxy rewrite `^/job(/|$)` plus `FORCE_SCRIPT_NAME=/job`); `/job/health`, `/job/` → `/jobs`, `/job/<ADMIN_PATH>/` with `/job/static/` assets and prefixed login POST, and `/jobs` all pass through the Vite proxy. Already implemented — do not recreate.
- [ ] **L4. Models and migrations.** `source`, `company`, `job`, `posting`, `sync_run`, `daily_stat`, `notification`, `submission`, `email_outbox`, `rate_limit_hit`; `source.daily_fetch_limit` and `freshness_limit_hours`; `sync_run` fields `http_requests`, `fetched`, `accepted`, `rejected`, `would_expire`, `anomaly`, `accepted_by`; index `sync_run (source_id, started_at)`. Indexes as in System Design section 5; FULLTEXT through a raw-SQL migration. Test the migrations on a fresh database and on a second run. Add a CI check that fails a migration containing a column drop or rename (expand-then-contract).
- [ ] **L4a. Common utilities.** `apps/common`: `ratelimit` (HMAC daily key, upsert into `rate_limit_hit`), `netsafe.safe_fetch`, `heartbeat`, `MonitoredCommand` base class, cache key and version helpers. Tests: HMAC key differs per day and is not reversible from stored hashes; concurrent increments with several workers; `safe_fetch` against private, loopback, IPv6, numeric-IP forms, redirect-to-private, and a rebinding resolver.
- [ ] **L5. `classify_role()`.** Block list first, word-boundary patterns, `Uncategorised` default. Build the golden set of about 100 titles and regression tests for every past bug: civil engineer, sales engineer, director titles, AI research, Oracle finance, Shopify, React Native, web designer, and the legacy bare `'eit '` substring.
- [ ] **L6. Eligibility rules** with stored evidence; tests for Africa-based, Open worldwide, Unclear and Restricted cases.
- [ ] **L7. Pydantic models and the Remotive collector.** Raw model for the response shape, normalized job model, injected HTTP client, retry with capped backoff, response-size cap, count what arrived rather than trusting `limit`. Fetch budget: `budget.consume()` before every request; 3 scheduled runs and 1 reserved fetch; `skipped_budget` status. Tests with saved fixtures; one live run to capture a new fixture.
- [ ] **L8. Pipeline.** Validate, normalize, classify, eligibility, dedupe (same-source unique key, cross-source `dedup_key` within 14 days, ambiguous to `pending_review`), store, write `sync_run`. A malformed record is dropped and logged, never fails the batch. Anomaly breaker (count drop below 60% of the median of the last 5 complete runs, reject ratio above 20% or changed response shape, would-expire above 30% of active postings): sets `anomaly`, `complete = false`, no expiry, alert; `--accept-anomaly <run_id>`. Tests with truncated and reshaped fixtures; small sources exempt from the count check.
- [ ] **L9. Expiry.** `complete` flag, `missing_runs`, rolling-window rules, status machine. Absence-based expiry applied at the end of each sync run; `expire_jobs` handles age and close date only. Tests: failed, partial, skipped and anomalous runs never expire anything.
- [ ] **L10. We Work Remotely collector** (RSS, `complete_snapshot: false`) with fixtures.
- [ ] **L11. API and health.** `/job/api/jobs` with `stats`, `facets` and `source_status`; `/job/api/stats`; `/job/health` keeping the `python` key and adding `db` and `release`; `/job/health/freshness`; server-side caps (`per_page` default 20, max 50; `page` max 200; `q` max 100 characters; filter lists max 10); shared file cache with version bump after sync; `Cache-Control` per the table in System Design section 9; `stale-if-error`. Tests: a request for `per_page=1000` returns 50; cache invalidates after a sync; freshness returns 503 for a stale source. `docs/jobs-api-contract.md` (v0.3) is authoritative for request and response shapes, including `stats.last_synced_at`, `source_status[].status` (`ok`, `degraded`, `down`) and `last_success_at`; do not derive the envelope from stale PRD examples.
- [ ] **L12. Pages.** Job page, Open Graph, `JobPosting` JSON-LD, closed notice, 410 rule; `/job/out/<id>` with URL validation, private-host refusal at ingest, `no-store`, and bot-skipping counters using atomic upserts; sitemap. Confirm `/out` never fetches the target.
- [ ] **L13. Admin.** Pending-review queue, `Uncategorised` weekly list, source health with anomaly review, outbox dead-row queue with resend, set verified and featured, TOTP. Admin path from `ADMIN_PATH`; TOTP enforced with `OTPAdminSite`; recovery codes; custom views wrapped in `admin_view`. Login rate limit (5 failures per 15 minutes per key; higher threshold or growing delay per username, pending approval of SEC-8) with an SSH clear command; 8-hour session; alert on each login and lockout. Tests: `/admin/` returns 404; staff without TOTP and non-staff are refused; admin responses are `no-store`; a test lockout alerts and can be cleared.
- [ ] **L14. Management commands** on `MonitoredCommand` (heartbeat start, success and fail; `GET_LOCK`; one JSON log line; non-zero exit on failure): `sync_source`, `expire_jobs`, `check_links` (via `safe_fetch` only), `rollup_stats` (also reads disk and inode use), `purge_old` (also clears `rate_limit_hit`), `notify_digest` (pre-warms the pages it links, then posts), `notify_weekly` (with a fake Telegram client), `send_outbox` (backoff 10 minutes, 30 minutes, 2 hours, 6 hours, 24 hours; dead after 6; permanent rejections go straight to dead), `import_bundle` (HMAC signature, SHA-256 and replay check on `run_id`; scheduled hourly in S5 with a 2 h dead-man check).
- [ ] **L15. Frontend rewrite** against the local API. Replace `useJobs.ts` (page owned by the caller, `refetch`, new URL and shape, `source` as a string, "last synced" derived at render). Split `jobs.tsx` into components. Remove the `per_page=1000` call; use `stats`, `facets`, `source_status`. Card title links to `page_path`; Apply uses `apply_path`. Add track and eligibility filters, source-health banner, initials avatars, `motion-safe:` on the pulse, a working Search button, remove the duplicate "Updated" text, set `VITE_API_URL` to `/job/api`. Fix the Retry button so it really refetches; keep the last good response per query in `sessionStorage` for 10 minutes and show a "showing saved results" banner on 5xx or network failure; handle 503 distinctly from empty results. The full gap list is in PRD section 16.
- [ ] **L16. Submissions.** Form, honeypot, rate limit (3 per hour and 10 per day per key), signed token, review queue, admin flags. Submission is stored first, then confirmation and decision emails are written to `email_outbox` with idempotency keys; fake SMTP backend locally, including a forced-failure recovery test. Classify `contact_name` and `contact_email` as personal data (private, never public), queue GDPR/CCPA right-to-erasure and subject-access requests, and provide monitored automated deletion (90 days after the decision) and export flows with an audit log; test both flows.
- [ ] **Local gate:** ruff, `ruff format --check`, mypy, pytest, `pip check`, `pip-audit`, `tsc --noEmit`, ESLint, Prettier all clean; `manage.py check --deploy` with production settings shows only the documented `W005`, `W021` and `W008` warnings (plus `W009` with a placeholder key) and fails on any unexpected warning; breaker, budget, outbox, rate-limit, safe-fetch and cache tests pass; 100 jobs hand-reviewed; zero SonarQube warnings.

---

## D. First deploy (after S and the local gate)

- [ ] Python workflow for `backend/**` (validate, package, upload with the restricted deploy key, `pip install --require-hashes --only-binary=:all:`, dump, `migrate`, `collectstatic`, atomic swap, restart, health check), with the same concurrency group names as the frontend workflows.
- [ ] **Automatic rollback:** record the previous release; health check five times over 60 seconds requiring the `python` key and `db: ok`; on failure relink the previous release, restart, re-check, alert, fail the run. Never reverse a migration automatically.
- [ ] **Rollback rehearsal on staging:** break health on purpose in a test release and confirm the old release returns and an alert fires.
- [ ] Remove `backend/**` from the frontend workflow triggers.
- [ ] Deploy to staging via `pre-staging`; production strict mode arrives with the first production deploy.
- [ ] Set `STAGING_DJANGO_ENABLED` and `PRODUCTION_DJANGO_ENABLED` back to `true` if they were turned off.
- [ ] Cron entries (absolute paths, `flock -n`, a real `MAILTO`): Remotive `0 2,10,18 * * *`, WWR `30 */6 * * *`, `expire_jobs` `0 21 * * *`, `send_outbox` `*/10 * * * *`, plus the others in System Design section 5. Heartbeat URLs in the env file.
- [ ] Run Remotive and WWR on staging; hand-review the first 100; one week with zero false expiries.
- [ ] **First restore test with real data** as soon as staging holds real jobs: into `nairobid_restoretest`, from R2; record elapsed time; update the 4 to 8 hour recovery time from the measurement.
- [ ] **Forced failures on staging:** truncated fixture served by a stub source (breaker trips, nothing expires), SMTP failure (outbox retries then recovers), missed cron (dead-man alert), source skipped for budget.
- [ ] **Load test and capacity:** cold and warm cache, simulated digest spike (a few hundred requests to one job page in a minute); record Resource Usage (EP, PMEM, CPU, NPROC, IO) and apply the 70% exit-trigger rule.
- [ ] Verify `Cache-Control` headers and `collectstatic` header behaviour on the live host.

---

## Later phases (summary)

- **Phase 2:** `collectstatic` header check (hashed files long-cache, unhashed not), consent-gated GA with the privacy page rewritten, `www` handling in `ALLOWED_HOSTS` (D2), sitemap and robots lines (`Disallow: /job/out/`).
- **Phase 3:** staging Telegram bot and private test group, Jobs topic thread id, digest (with pre-warm) and weekly roundup with outbox retries and `retry_after` handling.
- **Phase 4:** employer flow live with SES, first ATS sources from the approved list (D5), load test, production cutover, second restore test passed, PHP fully retired.
- **Phase 5:** analytics admin page, moderators, Jobicy and JobsCollider, Playwright bundles if needed (HMAC key rotation procedure rehearsed first).
- **Proxy rollout (optional, when traffic warrants):** prerequisites in System Design sections 6 and 9: Rocket Loader, email obfuscation, Auto Minify and the beacon off; cache rules for listed public paths only; Access token validation at the origin if Access is used; `CF-Connecting-IP` handling in Django; Full (strict).
- **Housekeeping:** staging secret key rotation; staging Telegram test group and bot; DNSSEC and CAA records after a stable period; quarterly restore test; yearly key rotations; decide whether Google Workspace and Microsoft 365 mail need their own backup.

---

## Open decisions

| # | Question | Blocks |
|---|---|---|
| D1 | Is production `/jobs` publicly linked and calling the PHP API? If so, keep the PHP API until Django is live, or show a maintenance state | PHP removal |
| D2 | Does `www.nairobidevops.org` serve or redirect? | `ALLOWED_HOSTS`, certificate names |
| D3 | SES sandbox status and the sending address | Employer submissions |
| D4 | Certificate fallback (proposed: non-wildcard HTTP-validated certificate for named hosts) | Certificate renewal |
| D5 | The approved ATS employer list | Phase 4 sources |
| D6 | Keep `nairobid_restoretest`? | Quarterly restore test |
| D7 | Approve the SLO targets and exit-trigger thresholds | Monitoring configuration |
| D8 | Which free uptime and dead-man service, after checking limits | S5 |
| D9 | Does the host allow forced commands in `authorized_keys`? | Restricted deploy key |
