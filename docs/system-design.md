# NDC Jobs Platform: System Design

Nairobi DevOps Community · 22 December 2026 (admin access hardening)
Companion documents: PRD, Task Plan, Project Brief
Status: the Django backend is built locally first and deployed only after the local gate passes. The server baseline is cleaned before the first deploy.

**How to read this document.** The PRD says *what* the product does; this document says *how* it is built and operated; the Task Plan says *what to do next*. Where this document and the PRD conflict on an implementation detail, this document wins.

**Evidence labels:** **Proven** (observed in our own output, with date), **Pending** (designed, not yet observed), **Unverified** (from general knowledge, confirm against vendor documentation before relying on it).

**Diagrams:** the Mermaid blocks in this document are the source of truth. They render in GitHub and most editors. Redraw any external diagram from them if the two diverge.

---

## Table of contents

1. Purpose and principles
2. Server baseline
3. Local-first workflow
4. Architecture
5. Data and pipeline
6. Infrastructure (DNS, TLS, mail, backups)
7. Deployment
8. Security
9. Performance, capacity and caching
10. Service levels and observability
11. Fault tolerance
12. Testing and quality gates
13. Roadmap and gates
14. Decision register
15. Risks
16. Runbooks

---

## 1. Purpose and principles

The system collects jobs from external sources, stores them in our own database, and serves them through a React listing and server-rendered Django pages. It must run on cPanel shared hosting with one part-time maintainer.

Design principles:

1. **Failures announce themselves.** Every scheduled command, backup, certificate and the site itself is watched from outside the host.
2. **A bad fetch never destroys good data.** Failed, partial, skipped or anomalous runs never expire anything.
3. **No layer does another's job.** Collectors fetch, the pipeline transforms, the catalog serves.
4. **Untrusted input everywhere.** External data and public writes are validated, stored as plain text and escaped on render.
5. **Reversible deploys.** A failed health check restores the previous release automatically; schema changes are backward compatible.
6. **Host-independent.** Nothing ties the application to cPanel except Passenger registration, so moving is a restore plus a DNS change.

---

## 2. Server baseline

### Keep (proven, do not rebuild)

- Stable Passenger app roots `~/jobsboard/staging` and `~/jobsboard/production`, with their Python 3.12 virtualenvs from Setup Python App.
- Persistent mount folders `~/jobsboard-mounts/<env>/` (mode 755) with their `.htaccess` and `static/`.
- Registry entries `jobsboard/staging` (label `jobtest`) and `jobsboard/production` (label `jobprod`). Deleting the `jobprod` entry may remove its virtualenv.
- Env files `~/config/jobsboard-<env>.env` (mode 600), the two Django databases and their users, strict SQL mode (staging **Proven** 18 Nov 2026).
- Backup scripts, cron entries, R2 configuration and the age public key.
- The restore-mount step and the `/job/health` CI gate in both frontend workflows (**Proven** 14 Nov 2026).

### Delete or reset (test leftovers; the full list with commands is in the Task Plan)

- Skeleton releases under `~/jobsboard-releases/<env>/`, proof folders, `.bak` files, `-keep` copies, and the stale Python 3.9 `jobsboard-proof` registration.
- R2 test prefixes `locktest/` and `lifetest/` once their checks have passed.
- After the legacy PHP backend is tagged `php-final` and archived: the PHP databases and users, `jobs-api` links, PHP crons and workflows, and `.save` secret copies.
- Leave the `naidevops` registry entry alone (purpose unknown) and the `talks` names (work in progress on another VM).

---

## 3. Local-first workflow

### Local environment

- Python **3.12**, `requires-python = ">=3.12,<3.13"`.
- MySQL **8.0.x** locally, charset `utf8mb4`, strict mode through the same `init_command` as the server. Django 6 is blocked until the host has MySQL 8.4 or later.
- One project virtualenv. `requirements.in` holds top-level pins; `pip-compile --generate-hashes` produces `requirements.txt`; the server installs with `pip install --require-hashes --only-binary=:all: -r requirements.txt`. A package with no wheel fails the install by design (the host has no compiler). `requirements-dev.txt` holds pytest, ruff, mypy, pip-audit and pip-tools.
- Configuration by environment file (`.env.local`, gitignored; `.env.example` committed with empty values). One shared module loads it for `manage.py`, WSGI and cron commands.
- Frontend: the Vite dev server proxies `/job` to Django on port 8000 so the browser sees one origin, as on the server.
- **Mount parity:** on the server Django sees paths without the `/job` prefix (`SCRIPT_NAME=/job`). Locally, reproduce that with the proxy plus `FORCE_SCRIPT_NAME`. **Unverified:** prove it in the first local step, before writing `urls.py`.

### Local gate (must pass before the first deploy)

1. `ruff`, `ruff format --check`, `mypy`, `pytest`, `pip check`, `pip-audit` clean; `manage.py check --deploy` with production settings shows only the deliberate `W005`, `W021` and `W008` warnings (plus `W009` when a placeholder key is used), and fails on any unexpected warning.
2. Remotive and We Work Remotely pipelines run locally from saved fixtures, then once live, and produce reviewed jobs.
3. The classifier passes the golden set (about 100 hand-labelled titles) plus every regression test.
4. `/job/api/jobs`, a job page with JSON-LD, `/job/out/<id>`, `/job/health` and `/job/health/freshness` work through the Vite proxy.
5. Circuit-breaker, outbox, rate-limit, safe-fetch and cache tests pass (section 12).
6. Frontend `tsc --noEmit`, ESLint and Prettier clean.

---

## 4. Architecture

```mermaid
flowchart LR
  subgraph Users
    V[Visitors]
    T[Telegram readers]
    S[Search engines]
  end

  subgraph DNS
    REG[NameSilo registrar] --> CF[Cloudflare DNS zone]
  end

  subgraph Host["cPanel shared host (CloudLinux)"]
    AP[Apache + root .htaccess]
    FE["React build\n/jobs listing, analytics.js"]
    MNT["Mount folder\n~/jobsboard-mounts/env"]
    DJ["Django 5.2 under Passenger at /job\npages, API, /out, health, sitemap, admin"]
    CA[("Shared file cache\npages + API")]
    CR["cPanel cron\nmanage.py commands\n(MonitoredCommand heartbeat)"]
    DB[("MySQL 8.0\nincl. outbox + rate-limit tables")]
  end

  subgraph Sources
    RM[Remotive API\n3 runs/day + 1 reserved]
    WW[We Work Remotely RSS]
    ATS["Later: Greenhouse, Lever,\nAshby, Jobicy, JobsCollider"]
  end

  subgraph Services
    TG[Telegram Bot API]
    SES[Amazon SES SMTP]
    GW[Google Workspace]
    M365[Microsoft 365]
  end

  subgraph Backups
    R2[("Cloudflare R2\nndc-backup, locked")]
  end

  subgraph Watch["Off-host monitoring"]
    UP["Uptime + TLS expiry monitor\n/jobs, /job/health, /job/health/freshness"]
    HB["Dead-man switch\none check per cron command"]
    SM["GitHub Actions\nstorage + backup canary"]
  end

  GH[GitHub Actions]

  V --> CF --> AP
  T --> AP
  S --> AP
  AP --> FE
  AP --> MNT --> DJ
  DJ <--> DB
  DJ <--> CA
  CR --> DJ
  CR --> RM
  CR --> WW
  CR --> ATS
  CR --> TG
  CR -->|send_outbox| SES
  CF -.MX.-> GW
  CF -.MX ndc.-> M365
  CR -->|dump, age encrypt, rclone| R2
  R2 --> SM
  CR -->|ping| HB
  UP --> AP
  GH -->|SSH, atomic release, auto rollback| Host
  HB --> AL[Telegram + email alerts]
  UP --> AL
  SM --> AL
```

### Layers (rule: no layer does another's job)

| Layer | Path | Responsibility |
|---|---|---|
| Common | `apps/common` | `netsafe.safe_fetch`, `ratelimit`, `heartbeat`, `MonitoredCommand`, cache key helpers. No business logic |
| Collectors | `apps/sources` | Fetch and parse to raw records. Injected HTTP client. No database, no classification. Ask the fetch budget before every request |
| Pipeline | `apps/ingest` | Pydantic validation, normalize, `classify_role()`, eligibility, dedupe, store, anomaly check. No HTTP |
| Catalog | `apps/catalog` | Models, queries, API, pages, sitemap, admin, health endpoints |
| Notify | `apps/notify` | Digest and weekly builders, Telegram client, email outbox sender. Reads through catalog queries |
| Stats | `apps/stats` | Daily counters and rollups, no identifiers |
| Submissions | `apps/submissions` | Employer form, confirmation token, review queue |

Repository layout: `config/` (settings, WSGI, database shim), `apps/*`, `sources/*.yml`, `tests/`.

### URL map

| Path | Served by |
|---|---|
| `/`, `/jobs`, other SPA routes | React |
| `/api/luma/*`, `/api/imagesCloudinary.php` | Existing PHP proxies, untouched (the reason the Django API lives under `/job/api/`) |
| `/job/<slug>` | Django job page (cached) |
| `/job/out/<id>` | Django tracked redirect (never cached, never fetches the target) |
| `/job/api/jobs`, `/job/api/stats` | Django JSON (cached) |
| `/job/api/submit`, `/job/api/submit/confirm/<token>` | Django JSON (never cached, rate limited) |
| `/job/health` | Liveness and database check (JSON keeps the `python` key) |
| `/job/health/freshness` | Data freshness and outbox backlog; 200 inside SLO, 503 otherwise |
| `/job/static/*` | Apache, from the mount folder |
| `/job/sitemap.xml` | Django sitemap |
| `/job/<secret>/` | Django admin (rate limited, TOTP) |
| `/jobs-api/` | Retired |

Reserved slug words: `api`, `out`, `health`, `static`, `sitemap.xml`. Slugs end in a short id. `/job/` redirects to `/jobs`. Django is **not** mounted at `/jobs`.

### Health endpoints

- `/job/health` always includes `python`. It also returns `django`, `db` (`ok` or `error`) and `release` (current release timestamp). It returns 200, or 503 when the database check fails. The deploy gate and the uptime monitor use it. It never depends on sync freshness, so a stale source cannot fail a deploy.
- `/job/health/freshness` returns, per source, hours since the last **complete** successful run; counts of `pending`, `failed` and `dead` outbox rows; and the oldest pending outbox age. It returns 503 when any source exceeds its freshness limit or any outbox row is dead. It contains no secrets, ids or job data.

---

## 5. Data and pipeline

```mermaid
flowchart TD
  C["cron: sync_source slug\nflock + GET_LOCK + heartbeat start"] --> B{"Fetch budget\nremaining today?"}
  B -->|no| SK["Skip, log skipped_budget\nheartbeat ok, alert if skipped twice"]
  B -->|yes| F["Collector fetch\ntimeout, size cap, capped retries\neach request consumes budget"]
  F -->|source down or bad shape| X["Log failure, sync_run failed or partial\nnothing expires, other sources unaffected"]
  F --> V["Pydantic validation of raw shape"]
  V -->|malformed record| D["Drop, log, count as rejected"]
  V --> N["Normalize: plain text, http/https URLs, caps"]
  N --> CL["classify_role(title)\nblock list, patterns, Uncategorised default"]
  CL --> EL["Eligibility with stored evidence"]
  EL --> DD{"Dedupe"}
  DD -->|same source| U["Update last_seen_at; on clean run reset expiry and reopen expired job"]
  DD -->|cross-source in [now - 14d, now]| A["Attach posting to existing job"]
  DD -->|ambiguous| PR["New job in pending_review, never auto-merge"]
  DD -->|new| ST["Store job + posting"]
  ST --> AN{"Anomaly check\ncount drop, reject ratio,\nwould-expire share"}
  AN -->|anomalous| AX["sync_run.anomaly set, complete=false\nno expiry, alert, admin review"]
  AN -->|normal| SR["Write sync_run with complete flag"]
  SR --> EX["Absence-based expiry rules"]
  EX --> CK["Bump cache version"]
  CK --> API["/job/api/jobs, /job/slug, /job/out/id"]
  API --> TGD["notify_digest 06:00 UTC to Telegram"]
```

### Tables

`source`, `company`, `job`, `posting`, `sync_run`, `daily_stat`, `monthly_rollup`, `notification`, `submission`, `email_outbox`, `rate_limit_hit`.

- **`job`** is the canonical record: unique `slug`, `dedup_key`, `track`, `role_type`, `eligibility` plus stored evidence, `verified`, `status`, salary fields, timestamps, `stripped_at`.
- **`posting`** is one source listing: unique `(source_id, external_id)`, `source_url`, `apply_url`, `apply_url_status`, `payload_hash`, `raw_payload`, `first_seen_at`, `last_seen_at`, `missing_runs`, `gone_at`.
- **`source`** holds health fields, `daily_fetch_limit` (Remotive 4), `freshness_limit_hours`, the robots and terms check result, and the explicit `is_affiliate` disclosure flag (never inferred from `affiliate_url`).
- **`sync_run`**: `status` is `success`, `partial`, `failed` or `skipped_budget`. `complete` is true only if every sub-request succeeded **and** no anomaly was raised. Fields: `http_requests` (used by the fetch budget), `fetched`, `accepted`, `rejected`, `would_expire`, `anomaly` (null or `count_drop`, `reject_ratio`, `mass_expiry`), `accepted_by` (admin override).
- **`notification`** has a unique key on `(channel, kind, period_key, topic_id)` so double runs are harmless.
- **`email_outbox`**: `id`, `idempotency_key` (unique), `kind` (`submission_confirm`, `submission_decision`), `to_email`, `subject`, `body_text`, `status` (`pending`, `sent`, `failed`, `dead`), `attempts`, `next_attempt_at`, `last_error`, `created_at`, `sent_at`.
- **`rate_limit_hit`**: `(scope, key_hash, window_start)` unique, `count`. Updated with `INSERT … ON DUPLICATE KEY UPDATE count = count + 1` so concurrent workers never lose an update.
- **Indexes:** `job (status, posted_at)`, `(status, track, posted_at)`, `(status, role_type, posted_at)`, `(dedup_key)`; `sync_run (source_id, started_at)`; FULLTEXT on title, company and description through a raw-SQL migration. Short search terms (under `innodb_ft_min_token_size`, 3) fall back to `LIKE` on title and company only, with no leading wildcard on description. Every listing query is paginated.
- **Schema changes** only through Django migrations committed to git, expand-then-contract (section 7), with a database dump before `migrate` on deploy.

### Fetch budget

- Remotive allows 4 fetches a day. Rule: **3 scheduled runs a day and 1 fetch reserved** for a retry or a manual run.
- The collector calls `budget.consume(source)` before each HTTP request. The budget is the count of `sync_run.http_requests` for the source since 00:00 UTC, so it survives restarts and needs no cache.
- Scheduled runs may use only `daily_fetch_limit - 1`. A retry within a run, or `sync_source --manual`, may use the last one. At zero the run is recorded as `skipped_budget`, nothing expires, and two skips in a row raise an alert.
- Sources with no published limit get a conservative default of 24 a day.

### Status and expiry

- Status: `pending_review → active → expired → archived`; `rejected` from `pending_review`. An `expired` job returns to `pending_review` when a posting is seen again on a clean complete, non-anomalous run; `rejected` and `archived` stay closed.
- Complete-snapshot sources: a posting is gone after two consecutive complete runs that omit it. Rolling-window sources (RSS) never expire by absence, only by age (45 days) or close date. Employer listings: close date, else 60 days.
- A run with `complete = false` never changes `missing_runs` and never resets seen-posting expiry state. A failed, partial, skipped or anomalous fetch never expires anything.
- Only a clean complete non-anomalous run resets `missing_runs` to 0 and clears `gone_at` for postings seen in that run; `first_seen_at` is preserved. L08C defers this until the run outcome is known.
- Absence-based expiry is applied at the end of each sync run. `expire_jobs` (daily) handles age and close-date expiry only.

### Anomaly circuit breaker

A source can return HTTP 200 with half its list, which the `complete` flag cannot see. Every run is checked before expiry is applied. Defaults (tunable per source in YAML):

| Check | Trips when | Why |
|---|---|---|
| Count drop | Accepted count below 60% of the median of the last 5 complete runs, with at least 10 jobs in that median | Truncated or filtered response |
| Reject ratio | Rejected records exceed 20% of fetched, or the response key or field set differs from the saved shape | Schema drift at runtime (fixtures only catch it at test time) |
| Mass expiry | The run would mark more than 30% of the source's active postings gone | Catch-all before any destructive step |

When any check trips: the run is stored with `anomaly` set and `complete = false`, no `missing_runs` changes, no expiry, an alert is sent, and the source shows as degraded in the admin. A human clears it by re-running or with `sync_source <slug> --accept-anomaly <run_id>`. Acceptance records `accepted_by`, marks the run accepted (audited), and executes its pending `missing_runs` update and `would_expire` deletions exactly once; a subsequent run or a second acceptance cannot repeat those deletions, and `complete` stays false for the anomalous run itself so it is never counted as a normal complete run. Sources with fewer than 10 active postings are exempt from the count check.

### Retention

- Closed page: 5 days, then HTTP 410. Confirm against Google's current job-posting guidance before implementing.
- Description and raw payload stripped 30 days after expiry. Tombstone kept 12 months. Employer contact name and contact email are classified as personal data: never public, deleted 90 days after the decision by the automated privacy erasure flow, and both included in subject-access/export responses. `notification` and `sync_run` kept 90 days; sent `email_outbox` rows 30 days (and `to_email` cleared at the 90-day employer deadline); `rate_limit_hit` rows 24 hours. Subject-access and erasure requests are queued and processed by a monitored command with an audit log, so deletion and export are reproducible and provable.

### Classification and eligibility

- One function, `classify_role(title)`: non-tech block list first, then word-boundary positive patterns, default `Uncategorised` (hidden publicly, listed weekly for admin promotion). Fixes go in the block list plus a regression test, never in an adapter.
- Six tracks: Core, Security, Software, Data & AI, Product, QA (rules in the PRD).
- Eligibility labels: Africa-based, Open worldwide, Unclear, Restricted (hidden by default). Evidence stored. Unsure means Unclear. A separate human Verified badge.
- Dedupe: unique `(source, external_id)`; cross-source `dedup_key = sha256(normalized title | normalized company | country-or-remote)` in the inclusive window `[now - 14 days, now]` (anchored on the existing job's `created_at`) attaches the posting to an open job that has no posting from the incoming source yet; ambiguous matches (same normalized title/company, different `country-or-remote`) create a new job in `pending_review` and never auto-merge. A same-source repeat updates `last_seen_at`; only a clean complete non-anomalous run resets `missing_runs`/`gone_at` and reopens an expired job to `pending_review` (never auto-active; rejected/archived stay closed). See `docs/backend/deduplication.md`.

### Management commands and schedules (UTC)

Every command extends `MonitoredCommand`: it pings its own dead-man check on start, success and failure, takes a `GET_LOCK`, writes one structured log line with the run id, and exits non-zero on failure.

| Command | Schedule | Heartbeat window | Notes |
|---|---|---|---|
| `sync_source remotive` | `0 2,10,18 * * *` | 9 h | 3 runs, 1 fetch reserved |
| `sync_source weworkremotely` | `30 */6 * * *` | 7 h | |
| `expire_jobs` | `0 21 * * *` | 25 h | Age and close-date only |
| `send_outbox` | `*/10 * * * *` | 30 min | Email outbox with backoff |
| `notify_digest` | `0 6 * * *` | 25 h | 09:00 EAT; pre-warms cache first |
| `notify_weekly` | `0 7 * * 1` | 8 d | 10:00 EAT Monday |
| `check_links` | Weekly | 8 d | Uses `safe_fetch` only |
| `rollup_stats`, `purge_old` | Nightly | 25 h | `purge_old` also clears `rate_limit_hit` |
| `import_bundle` | Hourly, once Actions sources exist | 2 h | HMAC, SHA-256, replay check |
| `jobsboard-r2-upload.sh` | `45 22 * * *` | 25 h | Backup |

Cron lines wrap `flock -n`, use absolute interpreter paths, and put only the command in the Command field. Set a real `MAILTO`. The heartbeat is the primary failure signal; `MAILTO` is the backup.

---

## 6. Infrastructure

### DNS (Cloudflare, authoritative)

- Nameservers `damian.ns.cloudflare.com` and `delilah.ns.cloudflare.com` (**Proven** 15 Nov 2026). Registrar NameSilo.
- **Rollback:** set the NameSilo nameservers back to the three Cloudoon names (`ns1.cloudoon.com`, `ns2.cloudoon.net`, `ns3.cloudoon.org`). The old Truehost zone stays untouched until one stable week after sign-off.
- Cloudflare is the only place to edit DNS. The cPanel Zone Editor changes nothing live.
- DNSSEC deferred. Multi-provider DNS off. Cloudflare Email Security not used (it adds records automatically and could conflict with the hand-tuned SPF).
- Diff status 18 Nov 2026: all MX, TXT and CNAME lines match the old zone (**Proven**); SES DKIM CNAMEs match (**Proven**). `staging` and `webmail` are DNS only. `talks` and `staging.talks` are intentionally absent.

**Record groups**

| Group | Records |
|---|---|
| Web | Apex and `www`; `staging`; `ndc`, `africadevopssummit` and their `www`. A records to the origin; `www` is a CNAME to the apex |
| Server services | `ftp`, `webdisk`, `cpanel`, `whm`, `webmail`, `cpcontacts`, `cpcalendars`, `autoconfig`, `autodiscover` |
| Google Workspace | Apex MX to `SMTP.GOOGLE.COM`; `mail` and `business` CNAME to `ghs.googlehosted.com`; `google._domainkey` TXT; `google-site-verification` TXT |
| Microsoft 365 | `ndc` MX, SPF and `MS=` TXT; `autodiscover.ndc` CNAME; apex `ms-domain-verification` TXT |
| Amazon SES | Three `*._domainkey` CNAMEs to `*.dkim.amazonses.com` |
| Truehost mail | `smarthost._domainkey`, `default._domainkey`, SPF includes, `_dmarc` |
| Service discovery | SRV and `path=/` TXT for `_caldav(s)`, `_carddav(s)`, `_autodiscover._tcp` (low value; prune later) |
| Stale | `_acme-challenge`, `_cpanel-dcv-test-record` (delete after certificate renewal is proven) |

**Proxy policy.** Everything is DNS only for now. Mail names, `cpanel`, `whm`, `webmail`, `webdisk`, `ftp`, `autodiscover`, `autoconfig`, `staging`, MX, TXT and SRV are always DNS only (Cloudflare proxies only A, AAAA and CNAME web traffic; mail never passes through it). The proxy does not hide the origin IP, because many grey records and the SPF record point at it; treat it as a filtering and performance layer, not a shield.

**Proxy as a scalability item.** The proxy is the cheapest way to absorb the digest spike (section 9), so its prerequisites are planned work. Before proxying the apex:

- Turn off Rocket Loader, email obfuscation, Auto Minify and the web analytics beacon (the strict CSP blocks injected scripts).
- Cache rules as in section 9: cache public GETs; leave every other path uncached, so that no rule names the admin path. Never cache responses that set cookies.
- Skip rule for `/job/health*`. Do not enable Bot Fight Mode or aggressive security levels until it exists, or deploy health checks can receive a challenge page.
- Django reads `CF-Connecting-IP` only when `REMOTE_ADDR` is inside Cloudflare's published ranges (the origin stays directly reachable).
- SSL/TLS mode **Full (strict)**, never Flexible.

**Verification script** (compare the old zone with Cloudflare for a list of `name type` lines; expect DIFF only on proxied web A records; any DIFF on MX, TXT or CNAME is a defect):

```bash
while read -r n t; do
  a=$(dig @ns1.cloudoon.com +short "$n" "$t" | tr -d '" ' | sort)
  b=$(dig @damian.ns.cloudflare.com +short "$n" "$t" | tr -d '" ' | sort)
  [ "$a" = "$b" ] && echo "OK   $n $t" || { echo "DIFF $n $t"; echo "  old: $a"; echo "  new: $b"; }
done < names.txt
```

Save a baseline export of the Cloudflare zone before the old zone is retired. Run the diff before and after every DNS change. No frontend deploys on a DNS-change day.

**DNS security hardening**

| Control | Status |
|---|---|
| 2FA on Cloudflare and NameSilo; registrar lock; documented recovery contacts | **Pending** confirmation |
| DNSSEC | Deferred until the zone is stable and mail is proven. Procedure: enable in Cloudflare, add the DS record at NameSilo, check on a public validator. A wrong DS record can make validating resolvers reject the domain, and mail with it |
| CAA records | None today. Optional: restrict issuance to Let's Encrypt (plus Cloudflare's CAs if proxying) |
| Cloudflare API tokens | None in use for DNS. If automation is added, scope to the single zone with DNS edit only |

### TLS

- The origin certificate for the apex, `www`, `mail`, `cpanel`, `webmail`, `webdisk`, `cpcontacts`, `cpcalendars`, `autodiscover` and `autoconfig` is a Let's Encrypt wildcard `*.nairobidevops.org`. Its recorded expiry is **19 Dec 2026**, and it had not been reissued as of 18 Nov 2026 (**Proven**). A separate certificate covers `ndc`.
- **The renewal is untested.** cPanel validates wildcard certificates by writing DNS TXT records into its own zone, which is no longer authoritative now that DNS is on Cloudflare. A clean AutoSSL report only means the certificate was not yet due. Non-wildcard names that use HTTP validation (already working for `ndc`, `staging`, `africadevopssummit`) should still renew.
- **Test:** with the apex and `www` DNS only, run AutoSSL in cPanel SSL/TLS Status and record the exact result; then check the origin directly: `curl -vI --resolve nairobidevops.org:443:<origin-ip> https://nairobidevops.org` and `openssl s_client`. The expiry must move past the current date.
- **Fallback (proposed decision D4):** a non-wildcard certificate for the named hosts, validated over HTTP. Cloudflare Origin CA is an option only for proxied names (**Unverified**).
- The off-host monitor checks origin TLS expiry on a DNS-only name and alerts at 21 days (warning) and 7 days (critical). This catches renewal failure without anyone remembering a calendar date.
- Cloudflare Universal SSL covers only proxied names and does not renew the origin certificate.

### Mail

- **Inbound:** Google Workspace (apex), Microsoft 365 (`ndc`). Email Routing is Remote for `nairobidevops.org` (**Proven** 18 Nov 2026); `ndc` to be set to Remote; `africadevopssummit` has no mail.
- **Problem found:** server-generated mail reaches Google but lands in spam. It leaves through Truehost's smarthost with Return-Path and DKIM on `rbx111.truehost.cloud`, so SPF has no policy, DKIM has no key, and DMARC (`p=quarantine`, strict SPF alignment) fails (**Proven** from headers, 18 Nov 2026).
- **Decision: all application mail goes through Amazon SES SMTP**, from an address on `nairobidevops.org`, with the three SES DKIM CNAMEs (published and matching) and a custom MAIL FROM domain so SPF aligns. Needs SES out of the sandbox (status unknown). Acceptance test: a received message shows `dkim=pass` and `dmarc=pass`.
- Django never sends mail inline. It writes `email_outbox` rows; `send_outbox` delivers them with retries (section 11).
- Apex SPF has no Google include and ends `-all`; Google mail currently passes DMARC through DKIM only. DMARC reports go to a Truehost mailbox. Review SPF and change `rua` and `ruf` once SES is working.
- Confirm all three domains use **Remote Mail Exchanger** in cPanel Email Routing so server-generated mail to our own domains reaches Google or Microsoft.

### Backups

```mermaid
flowchart LR
  A["22:00 UTC\nmysqldump per database\ngzip -t, 7 days local"] --> B["22:45 UTC\nupload script:\nfreshness + size check"]
  B --> C["Archive config + crontab"]
  C --> D["age encrypt\n(public key only)"]
  D --> E["rclone to R2\nunique prefix per run"]
  E --> F["rclone check"]
  F --> G["Ping dead-man switch"]
  E --> H[("R2 ndc-backup\nlock + lifecycle")]
  H --> K["GitHub Actions canary:\nnewest object age + size\n(read-only token)"]
  H --> I["Laptop: verify SHA-256,\ndecrypt with offline key,\nrestore to scratch DB"]
```

**What is backed up**

| Item | Source | Notes |
|---|---|---|
| Django database dumps | `~/backups`, newest per required database | Required: `nairobid_dj_prod`, `nairobid_dj_staging`. Each must be under 26 hours old and pass `gzip -t`, or the run fails |
| Configuration archive | `config`, `bin` (scripts only), `jobsboard`, `jobsboard-mounts`, `mail` | `rclone` and `age` binaries excluded. Contains secrets, therefore encrypted |
| Crontab | `crontab -l` | |
| Manifest | SHA-256 of every encrypted file | |

Not covered: Google Workspace and Microsoft 365 mail (separate decision) and code (in git).

**Pipeline**

1. 22:00 UTC: staging and production dumps (each under `flock`). Production runs at 22:15.
2. 22:45 UTC: `jobsboard-r2-upload.sh` validates dump freshness and size, archives configuration, encrypts every file with the age **public** key, writes a manifest, uploads, then runs `rclone check`.
3. Keys are unique per run: `daily/<date>/<timestamp>/`, plus `weekly/<ISO week>/<timestamp>/` on Sundays and `monthly/<yyyy-mm>/<timestamp>/` on the 1st. Unique prefixes mean the lock never blocks a re-run. The upload never deletes anything.
4. The script fails if the new dump is smaller than 50% of the previous one (a silent empty-database dump is the classic backup failure).
5. Cron entries carry an `|| echo … >> log` suffix so skipped or failed runs leave a visible line.

**Retention and protection** (set only from the Cloudflare dashboard, never from the server)

| Prefix | Lock (no delete or overwrite) | Lifecycle delete after |
|---|---|---|
| `daily/` | 14 days | 35 days |
| `weekly/` | 30 days | 100 days |
| `monthly/` | 30 days | 400 days |

Locks stay shorter than lifecycle expiry. Lifecycle deletion can lag by about a day. Status: lock behaviour **Proven** on a test prefix (HTTP 409 on delete and overwrite, 15 Nov 2026); the six real rules are **Pending**.

**Keys and credentials**

| Secret | Where | Notes |
|---|---|---|
| R2 access key and secret | `~/config/jobsboard-r2.env` (mode 600) and the password manager | Object Read and Write, scoped to the `ndc-backup` bucket, expires 15 Nov 2027; rotate before then. The token can delete objects (proven), which is why the bucket lock is required |
| age public key | Same env file | Cannot decrypt |
| age private key | Operator laptop, offline copy in a password manager and a second physical copy | **Never on the server.** Loss makes every backup unreadable |

Recovery needs both the age private key and the R2 credentials. The credentials are also inside the encrypted archive, which does not help after a total server loss, so keep them separately.

**Backup canary.** A scheduled GitHub Actions job lists the newest `daily/` object with the read-only token and alerts if it is older than 26 hours or smaller than 50% of the median of the last 7. It proves the backup exists and is plausible, not that it decrypts; decryption is proven by restore tests.

**Proven 15 Nov 2026:** upload of five files with `rclone check` reporting 0 differences; download, checksum verification and decryption on the laptop; a scheduled cron run at 22:45 UTC completing with an `ok:` line.

**Restore tests.** The first full restore with real data runs as soon as staging holds real jobs, then before launch and quarterly. Record elapsed time each time and update the recovery time from measurement.

**Recovery objectives:** recovery point 24 hours (nightly dump; code in git; listings refilled by collectors; the unique data is submissions, moderation decisions, counters and secrets); recovery time 4 to 8 hours (an estimate until measured). Revisit and consider a 6-hourly dump when employer submissions go live.

**Cost assumptions** (confirm on vendor pages): Cloudflare DNS free plan; R2 free tier of 10 GB storage with free egress, expected to stay at zero (a payment method may be required); GitHub Actions and a free dead-man switch tier for monitoring.

---

## 7. Deployment

```mermaid
flowchart TD
  L["Local: build + local gate"] --> P["Push pre-staging"]
  P --> W1["Backend workflow (manual until D)"]
  W1 --> V1["Validate: ruff, mypy, pytest + MySQL 8.0,\npip check, pip-audit, check --deploy"]
  V1 --> U1["Upload to releases/env/timestamp\n(restricted deploy key)"]
  U1 --> I1["pip install --require-hashes\n--only-binary=:all:"]
  I1 --> M1["mysqldump, then migrate\n(expand-only)"]
  M1 --> S1["collectstatic into mount"]
  S1 --> PV["Record previous = readlink current"]
  PV --> SW["Atomic current switch\nln -sfn + mv -Tf, keep 5"]
  SW --> RS["touch tmp/restart.txt"]
  RS --> H{"/job/health x5 over 60 s\npython key + db ok"}
  H -->|pass| E1["Status email + cache warm"]
  H -->|fail| RB["Auto rollback:\nrelink previous, restart,\nre-check health"]
  RB --> AL["Alert Telegram + email,\nworkflow fails"]
  P --> W2["Frontend workflow"]
  W2 --> R1["Restore step: link mount as release/job\nbefore docroot switch"]
  R1 --> SW2["Docroot symlink switch"]
  SW2 --> H2["Health gate, enabled by\nSTAGING/PRODUCTION_DJANGO_ENABLED"]
```

- **Current state (manual):** the two legacy PHP backend workflows (`deploy-backend-staging.yml`, `deploy-backend-prod.yml`) are deactivated (`workflow_dispatch` only) and their `backend/**` push triggers are commented out; pushing to `backend/**` does **not** deploy. Backend CI (`project-checks.yml`) still runs `make gate` on `main` and `pre-staging`.
- **Target state (Task Plan D):** after the local gate, a Python workflow on `pre-staging` deploys staging and one on `main` deploys production when triggered on `backend/**`. They use the same concurrency group names as the frontend workflows, so a backend swap cannot race a docroot swap.
- `passenger_wsgi.py` lives in the stable app root and adds `current/` to the path, so a release swap never touches Passenger configuration.
- **Automatic rollback.** The workflow records the previous release before switching. If the health check does not pass five times in 60 seconds, it relinks the previous release, restarts, re-checks health, alerts, and fails the run. It never reverses a migration automatically.
- **Expand-then-contract migrations.** Every migration must work with both the new code and the previous release, so a code rollback is always safe. Dropping or renaming a column happens in a later release, after the release that stopped using it has been live for at least one deploy cycle. A CI check fails any migration containing a column drop or rename. The pre-migrate dump is kept; restoring it is a manual decision recorded in the runbook.
- **Deploy key (feasibility Unverified).** A dedicated SSH key for GitHub Actions, used only for deploys, stored as a GitHub environment secret per environment. In `authorized_keys` it carries `restrict` and a forced-command wrapper (`~/bin/deploy-gate.sh`) that accepts only the release upload into `~/jobsboard-releases/<env>/` and the named deploy script. Confirm the host permits forced commands before relying on it. Rotate yearly.
- **Registration quirks** (copied into the runbook): the app root takes no leading slash; the registry URI is only a label while the mount `.htaccess` serves `/job`; mount folders must be mode 755 (700 returns an Apache 404 that looks like a dead app); registration overwrites `passenger_wsgi.py` and leaves an empty virtualenv.
- **SSH access:** login is currently by password; move to key authentication and ask the host to disable password login before the first deploy.
- No frontend deploys on a DNS-change day, and none until DNS sign-off passes.
- **Shared-host constraints:** no root; CloudLinux limits (EP, PMEM, CPU, NPROC, IO); no Chromium and a memory-pressured server, so browser work runs on GitHub Actions; interpreters live under `/opt/alt/pythonXYZ/` and are not on PATH.

---

## 8. Security

### General controls

- External data is untrusted: Pydantic shape checks, size and field caps, plain-text storage, escape on render, allowlist sanitizer if HTML is ever kept. URLs are `http` or `https` only.
- ORM or parameterised SQL only. `DEBUG=False`, strict `ALLOWED_HOSTS` (decision D2: does `www` serve or redirect), generic error pages.
- The public write path is employer submission only: honeypot, rate limit, signed single-use token valid 48 hours, plain text, always reviewed.
- Secrets in mode-600 env files outside the web root; never in git, chat or logs. Old `.save` copies are deleted after the PHP backend is retired.
- Accounts: 2FA on Cloudflare, NameSilo and GitHub; registrar lock (**Pending** confirmation).
- Privacy: no IPs or user ids in analytics, GA only after consent, employer emails deleted on schedule. Kenya's Data Protection Act applies; check the Data Protection Commissioner's registration guidance (not legal advice).

### SSRF and redirects

- `/job/out/<id>` only **redirects** to a stored, validated `apply_url`; it never fetches it. Its risk is a malicious destination, controlled by id-only lookup, the http/https allowlist at ingest and at render, and `apply_url_status` from `check_links` (links failing validation are not redirected).
- Anything that **fetches** a URL we did not choose (`check_links` today; any future link-preview or logo feature) must go through one helper, `apps/common/netsafe.safe_fetch`:
  1. Allow only `http` and `https`, ports 80 and 443.
  2. Resolve the hostname once; reject the request if **any** returned address is non-global (loopback, private, link-local, multicast, reserved, IPv4-mapped IPv6, cloud metadata ranges).
  3. Connect to the **pinned IP** with the original `Host` header and TLS server name, so a second DNS answer cannot redirect the connection (defeats DNS rebinding).
  4. Follow redirects manually, at most 3 hops, repeating steps 1 to 3 on every hop.
  5. Hard timeouts, response size cap, no cookies, no credentials, a fixed user agent that names the board.
- Tests: private, loopback, IPv6, decimal and octal IP forms, redirect-to-private, and a rebinding stub resolver that changes its answer on the second lookup.

### Rate limiting

- The store is **database-backed** (`rate_limit_hit`), because Passenger workers do not share memory and the host has no Redis.
- The key is `HMAC-SHA256(daily_key, client_ip)` where `daily_key = HMAC-SHA256(master_secret, utc_date)`. A plain hash of an IPv4 address can be reversed by brute force; a keyed hash with a daily-derived key cannot, and yesterday's hashes cannot be linked to today's.
- Client IP: `REMOTE_ADDR` today. When the apex is proxied, read `CF-Connecting-IP` only if `REMOTE_ADDR` is inside Cloudflare's published ranges.
- Starting limits: submissions 3 per hour per key and 10 per day; confirmation endpoint 10 per hour; admin login 5 failures per 15 minutes per key, with a higher threshold or growing delay per username (**Proposed**) and an SSH command to clear blocks; `/job/out/<id>` has a bot-skipping counter only, no block.

### Admin

- The admin path is read from `ADMIN_PATH` in the env file, differs per environment, and never appears in git, frontend code, `robots.txt` or alerts.
- TOTP is enforced on the server. Every custom admin view is wrapped in `admin.site.admin_view` and checks permission.
- **Same origin:** script injected into any page on `nairobidevops.org` could act with an admin's session. Keep the CSP strict, review third-party scripts, use a separate browser profile for admin work and log out afterwards. A separate admin subdomain is a later option.
- **Cloudflare Access (if the apex is proxied):** the origin stays directly reachable, so Django must validate the `Cf-Access-Jwt-Assertion` token (signature, audience, expiry) on admin paths, or those paths must accept Cloudflare addresses only.
- Secret path is obscurity, not a control. Real controls: strong password, TOTP (`django-otp`; confirm wheel availability), login rate limiting as above, 8-hour session, `SESSION_COOKIE_SECURE`, optional IP allowlist in `.htaccess`. If the apex is proxied later, put the admin path behind Cloudflare Access.
- Moderators (later) get approve and reject only, never settings or user management.

### Django deploy-security settings

`SECURE_HSTS_SECONDS` staged 300, then 1 week, then 1 year (no `preload` until the domain and all subdomains are stable); `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`, `SECURE_CONTENT_TYPE_NOSNIFF`, `X_FRAME_OPTIONS = "DENY"`, `SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"`. Set `SECURE_PROXY_SSL_HEADER` only after confirming what Passenger forwards (**Unverified**); wrong settings cause redirect loops. `manage.py check --deploy` is part of the local gate and CI (run by `backend/scripts/check_deploy.py` with production settings): allow only the deliberate `W005`, `W021` and `W008` warnings (and `W009` with a placeholder secret key), and fail on any other warning.

### Supply chain and deploy access

- Hash-pinned requirements and wheels-only install; `pip-audit` in CI; a monthly dependency update with the full gate.
- Restricted deploy key (section 7). GitHub environment protection on `production` (required reviewer: the maintainer). Actions pinned to commit SHAs.
- **Bundle signing** (for Playwright sources run on GitHub Actions): HMAC-SHA256 compared with `hmac.compare_digest`; `manifest.json` carries `schema_version`, `run_id`, `key_id`, per-source status and counts, SHA-256 and the signature. The importer accepts two keys during rotation, rejects an already-imported `run_id` and any bundle older than 48 hours, and validates every record before it enters the pipeline. A cPanel cron job **pulls** the bundle; there is no public write endpoint for scrapers. Rotate yearly and after any suspected exposure.

### Accepted risks (recorded, not fixed)

- **Origin is directly reachable.** With everything DNS only there is no WAF or DDoS layer, and the origin IP is published in SPF and other records. Accepted for launch given the traffic scale; mitigations are the rate limits, the cache and the proxy plan.
- **Shared host.** No root and no isolation from other tenants beyond CloudLinux limits.
- **Secrets inside the encrypted backup archive.** Safe while the age key is safe; recovery after total loss needs the R2 credentials stored separately.

---

## 9. Performance, capacity and caching

### Traffic shape

Data volume is small (hundreds to low thousands of jobs). The constraint is the host: Passenger cold starts of 1 to 2 seconds and CloudLinux limits. The worst moment is the **09:00 EAT digest**, when many Telegram readers open `/job/<slug>` within minutes.

### Caching

| Content | Server cache | Response headers | Invalidation |
|---|---|---|---|
| `/job/<slug>` | File cache shared by all workers, 10 min | `public, max-age=60, s-maxage=600, stale-while-revalidate=600, stale-if-error=3600` | Cache version bump after any sync that changed the job, on expiry, on admin edit |
| `/job/api/jobs` | Keyed by normalised query string, 60 s | `public, max-age=30, s-maxage=60, stale-while-revalidate=120` | Version bump after sync |
| `/job/api/stats`, facets | 5 min | `public, max-age=60, s-maxage=300` | Version bump |
| `/job/out/*`, `/job/health*`, `/job/api/submit*`, admin | None | `no-store` | n/a |

- The file cache lives in `~/jobsboard-cache/<env>/` (outside the web root, mode 700) because it is shared across workers. Watch disk quota and inode use.
- On a database error, cached pages are served stale (`stale-if-error`) instead of a 500 where a cached copy exists.
- **Digest pre-warming:** `notify_digest` first requests each job page it is about to link (local render through the cache), so the first Telegram reader hits a warm page, then posts.
- **Cloudflare cache rules when the apex is proxied** follow the table above: cache GET on `/job/<slug>`, `/job/api/jobs` and `/job/api/stats` only; every other path stays uncached.
- Hashed static files get long cache lifetimes; unhashed ones do not. Verify the headers on the live host.

### Query and write limits

- API caps are enforced **server-side**: `per_page` default 20, maximum 50 (a client asking for 1000 receives 50); `page` maximum 200; `q` maximum 100 characters; each multi-value filter maximum 10 values; unknown parameters ignored. Out-of-range values are clamped; malformed ones return 400.
- No leading-wildcard `LIKE` on `description`; FULLTEXT first, `LIKE` only for terms shorter than the FULLTEXT minimum, and only on title and company.
- Counters use atomic upserts (`INSERT … ON DUPLICATE KEY UPDATE views = views + 1`), no read-modify-write. Bots are skipped by user agent before the write.
- Long commands (`import_bundle`, `purge_old`) process in batches of at most 500 rows with short transactions.

### Capacity and exit triggers

- Measure before launch: Resource Usage readings (EP, PMEM, CPU, NPROC, IO) under a load run with the cache cold and warm.
- **Exit triggers** (decided in advance so moving is a plan, not an emergency). Start the move to a small VPS when any holds:
  - p95 usage of any LVE limit is above 70% for 3 consecutive days;
  - 3 or more LVE kills or host-caused 503s in 7 days;
  - the uptime SLO is missed two months running for host-caused reasons;
  - sync or backup runs regularly exceed their window.
- Exit path: the application is host-independent (env files, MySQL, cron, Passenger or gunicorn). With DNS on Cloudflare, cutover is a restore on the new host plus an A-record change, no nameserver change (runbook 10).

---

## 10. Service levels and observability

### Service levels (targets, measured by the off-host monitor)

| SLO | Target | Measured by |
|---|---|---|
| `/jobs` and `/job/health` availability | 99.0% per month (about 7 hours of allowed downtime) | External uptime monitor, 5-minute checks |
| API response time | p95 under 800 ms warm; cold start under 3 s | Uptime monitor timings; server log sample |
| Data freshness | Newest complete run per source: Remotive within 9 h, others within 7 h | `/job/health/freshness` |
| Closed roles removed | Within 16 h of the source dropping them (two complete runs) for Remotive; within 24 h of the close date | Admin audit query |
| Daily digest | Posted by 09:15 EAT on 99% of days with new jobs | `notification` table, heartbeat |
| Outbox delivery | 95% sent within 15 minutes; none pending beyond 24 h | `/job/health/freshness` |
| Backups | A new encrypted set every 24 hours; restore test passes quarterly | Canary, dead-man switch, restore log |

The monthly error budget for the availability SLO is the 7 hours above. If it is spent, no risky changes (DNS, large deploys) until the next month.

### Heartbeats

- One dead-man check per command (section 5 table). `MonitoredCommand` pings `/start`, success and `/fail`; a missing ping inside the window alerts. This is the only reliable detector for a cron that never ran. The URL for each command is in the env file (`HC_URL_<COMMAND>`); an empty value disables pinging in local and test environments.
- About 11 checks are needed. Confirm the chosen service's free tier allows that many (**Unverified**); otherwise combine low-frequency commands under one check with a start and fail signal in the message.

### Off-host monitors

| Monitor | Target | Alert when |
|---|---|---|
| Uptime | `/jobs`, `/job/health`, one stable job page | 2 consecutive failures (10 minutes) |
| Freshness | `/job/health/freshness` | Any 503 for 2 consecutive checks |
| TLS expiry | Origin on a DNS-only hostname | Under 21 days (warning), 7 days (critical) |
| Storage and backup canary | R2 via GitHub Actions, read-only token | Over 8 GB of the 10 GB free tier, object count drops, newest backup older than 26 h or implausibly small |

A free uptime service also keeps Passenger warm. Choose the service as decision D8 (free-tier limits **Unverified**).

### Alert routing

- **Critical** (page now via Telegram): site down, certificate under 7 days, backup missed, outbox dead rows, deploy rollback.
- **Warning** (Telegram, no pager): source anomaly, skipped budget, freshness near limit, certificate under 21 days, disk or inode above 80%, each admin login, and any admin lockout (time, username and keyed hash only; no raw IP or admin path).
- Email fallback for both when Telegram is unreachable. Alert text names the component, the symptom and the runbook section.
- Prove each class with one forced failure and one forced missed run: backup, cron command, uptime, canary.

### Logs

- One JSON line per command run and per sync: `run_id`, `command`, `source`, counts, duration, outcome, `anomaly`. Logs rotate (a rotating file handler or a weekly `find -mtime +30 -delete` cron, since logrotate is unavailable); never log secrets, emails or raw IPs.
- `rollup_stats` reads disk and inode use and includes them in the warning set, since quota exhaustion on shared hosting looks like random failures.

### Frontend degradation

The listing renders something useful when the API returns 5xx or is unreachable: the last successful response for the same query (kept in `sessionStorage` for 10 minutes) with a visible "showing saved results" banner, otherwise the error state with Retry. A degraded-source banner still names the source. Retry must trigger a real refetch.

---

## 11. Fault tolerance

| Failure | Effect | Containment and recovery |
|---|---|---|
| One source down, slow or rate-limited | That source's data ages | Timeouts, capped backoff, other sources unaffected, nothing expires, freshness alert after the limit |
| Source returns 200 with truncated or reshaped data | Risk of mass false expiry | Anomaly breaker: run held, no expiry, alert, admin accept or re-run |
| Fetch budget exhausted | Run skipped | `skipped_budget`, no expiry, alert on repeat; one fetch is always reserved |
| Cron never runs | Silent staleness | Dead-man switch per command, freshness endpoint |
| Overlapping runs | Duplicate work or double posts | `flock -n` plus `GET_LOCK`; unique notification key |
| Deploy breaks the app | Outage | Automatic rollback to the previous release; expand-only migrations make that safe |
| Migration fails midway | Partial schema | Pre-migrate dump; small, transactional migrations where MySQL allows; manual restore runbook |
| Employer-confirmation email fails | Lost submission | `email_outbox` with retry; the submission is stored first |
| Telegram post fails or is rate limited | Missed digest | Outbox retry honouring `retry_after`; heartbeat shows the run |
| Database unreachable | API errors | Stale-if-error cache for public pages; frontend saved-results banner; `/job/health` 503 alerts |
| Host LVE kill or 503 | Outage | Cache absorbs reads; exit triggers define when to leave the host |
| Backup silently empty or missing | Unrecoverable data | Size check, canary, dead-man switch, lock and lifecycle, quarterly restore |
| Certificate expires | Browser warnings for all visitors | TLS-expiry monitor at 21 and 7 days, fallback decided in advance |
| Lost age key or R2 credentials | Backups unreadable | Two offline copies, credentials stored separately, test decrypt after rotation |
| Whole host lost | Full outage | Restore on a new host, repoint A records; recovery time measured at the first restore test |

### Email outbox delivery

`send_outbox` selects `pending` or `failed` rows with `next_attempt_at <= now`, locks each row, sends through SES SMTP, and on failure increments `attempts` and sets `next_attempt_at` by backoff (10 minutes, 30 minutes, 2 hours, 6 hours, 24 hours). After 6 attempts the row becomes `dead`, triggers a critical alert, and appears in the admin queue for a manual resend. `idempotency_key` (for example `submission_confirm:<submission_id>`) prevents duplicate rows when a request is retried. Permanent SMTP rejections (invalid address) go straight to `dead` without retries.

---

## 12. Testing and quality gates

- **Unit:** normalizers per source; classifier against a golden set plus a regression test for every past bug; eligibility; dedupe; expiry state machine; digest builder; query filters; API error handling; fetch budget arithmetic; anomaly thresholds; outbox backoff schedule; HMAC key derivation.
- **Contract:** saved real responses per source as fixtures, so a changed feed shape fails a test. Include truncated and reshaped fixtures to prove the breaker trips.
- **Integration:** MySQL 8.0 for FULLTEXT, migrations and upserts; Telegram and SMTP behind interfaces with fakes; concurrent counter and rate-limit increments with several workers; cache invalidation after a sync.
- **Security:** XSS payloads in every text field; `javascript:` URLs; `safe_fetch` against private, loopback, IPv6, numeric-IP forms, redirect-to-private and a rebinding resolver; open-redirect attempts; rate limits including the per-username delay and the clear command; `/admin/` returns 404; staff without TOTP and non-staff are refused on every admin view; admin without TOTP; bundles with bad HMAC, expired age, unknown `key_id` or a repeated run id; `manage.py check --deploy`.
- **Resilience:** forced source failure, forced anomaly, forced SMTP failure with recovery, API 503 with the frontend saved-results path, deploy rollback rehearsal on staging (break health on purpose and confirm the old release returns).
- **Frontend:** `tsc --noEmit`, ESLint, Prettier, tests for filters, pagination, retry that really refetches, empty, error and stale-while-error states.
- **Gates:** ruff, mypy, ESLint, Prettier clean; zero SonarQube warnings before a phase closes.

---

## 13. Roadmap and gates

| Phase | Scope | Gate |
|---|---|---|
| **S** Server baseline | 2FA on all accounts, SSH keys, DNS sign-off, certificate test and fallback, cleanup of test files, R2 rules, monitoring (heartbeats, uptime, TLS), SES route, production strict mode via the repo | Task Plan section S complete |
| **L** Local build | Repo skeleton, models, classifier, collectors, pipeline with breaker and budget, API with caps and cache, pages, outbox, rate limiting, safe fetch | Local gate (section 3) |
| **1** First deploy to staging | Deploy through the workflow with rollback proven; run Remotive and WWR on staging; hand-review 100 jobs | Zero false expiries over a week; first real restore test |
| **2** Public surface | API with stats, facets and source health; job pages and JSON-LD; sitemap; `/out` counters; rewritten listing; cache headers verified | Headers verified on the live host |
| **3** Telegram | Daily digest with pre-warm; weekly roundup; staging bot and test group | A week of staging digests with no duplicates |
| **4** Submissions and launch | Employer flow with outbox; first ATS sources; hardening; load test and Resource Usage readings; production cutover | Second restore test passed |
| **5** Growth | Analytics admin page, moderators, more sources, optional Actions bundles, proxy rollout if traffic warrants | Per-feature |

---

## 14. Decision register

| Decision | Why | Trade-off |
|---|---|---|
| Django 5.2 LTS on the existing host, built locally first | Local iteration is faster and safer than editing releases on the host; Django 6 needs MySQL 8.4+ | One more setup step; stuck on 5.2 until the host DB upgrades |
| Legacy PHP retired without a shadow run | No data migrates; the comparison has little value | No side-by-side check |
| All application mail through SES via an outbox | The host smarthost signs and returns on its own domain, so DMARC fails; a transient SMTP error must not lose a submission | Needs sandbox exit, MAIL FROM setup, one more table and cron |
| Cloudflare DNS, proxy off by default | Avoids CSP, certificate and origin-IP side effects while the zone settles | No DDoS filtering until proxied |
| Client-side age encryption; R2 lock plus lifecycle | A server-side deleter is a failure mode and the token can delete | Key custody becomes critical; locks cannot be undone early |
| `safe_fetch` with pinned IP and per-hop validation | Validating the hostname once does not stop DNS rebinding | One helper for all outbound fetches |
| Keyed, daily-rotating HMAC for rate limits, stored in MySQL | Plain IP hashes are reversible; there is no Redis and workers do not share memory | One small table and a purge |
| Shared file cache plus `Cache-Control` | Absorbs the digest spike without new infrastructure; works with or without Cloudflare | Needs version-bump invalidation and disk quota watching |
| Remotive: 3 scheduled runs, 1 reserved fetch | A schedule using all 4 leaves no retry | Freshness target is 9 h (acceptable: its jobs are delayed 24 h by design) |
| Anomaly breaker holds suspicious runs | HTTP 200 with half a list defeats the `complete` flag | An occasional manual accept |
| Automatic rollback plus expand-then-contract migrations | A failed health check should restore service without a human at the keyboard | Two-step schema changes |
| Heartbeat on every cron command | `MAILTO` is not a reliable signal | More checks to configure |
| Early restore test (Phase 1) | Recovery time is an estimate until measured | Costs a few hours earlier |
| Published host exit triggers | A decision made calmly beats one made during an outage | Needs usage readings to be useful |
| Proxy treated as a scalability item | Edge cache is the cheapest spike protection | Needs the proxy prerequisites done first |
| Telegram only at launch | Slack, X, LinkedIn and WhatsApp add approval and upkeep | Fewer channels |

Standing design choices: same-domain `/job/` mount; cron plus database outbox; rule-based eligibility with stored evidence; cookieless counters; titles-only relevance; 12-month tombstones; `complete_snapshot` flag per source; initials avatars instead of remote logos; separate Django databases per environment; mount folders mode 755.

### Open decisions

- **D1:** Is production `/jobs` publicly linked and calling the PHP API? If yes, keep the PHP API until Django is live, or ship a maintenance state.
- **D2:** Does `www.nairobidevops.org` serve the site or redirect to the apex? Sets `ALLOWED_HOSTS` and the certificate names.
- **D3:** SES sandbox status and sending address.
- **D4:** Certificate fallback. Proposed: non-wildcard HTTP-validated certificate for named hosts.
- **D7:** Approve the SLO targets and exit-trigger thresholds in sections 9 and 10.
- **D8:** Which free uptime and dead-man service (check limits first).
- **D9:** Does the host allow forced commands in `authorized_keys`?

---

## 15. Risks

- Origin certificate expiry if wildcard renewal fails (recorded expiry 19 Dec 2026; confirm the current state; monitor alerts at 21 and 7 days).
- Backups unreadable if the age private key is lost; the R2 credentials are also inside the encrypted archive, so keep them separately.
- Silent backup or sync failure without the heartbeats (designed for every command; unbuilt until Phase S).
- Shared-host limits (EP, PMEM, CPU, NPROC): readings under load pending; exit triggers defined.
- Digest traffic spike on a cold Passenger app (cache, pre-warm and optional proxy planned).
- Free-tier limits of monitoring services are unverified.
- A frontend deploy removing the mount: mitigated by the restore step and the health gate.
- Origin directly reachable with no WAF (accepted, section 8).

---

## 16. Runbooks

Each is short, lives in `docs/runbooks/` in the repo, and is linked from alert messages.

1. **DNS rollback:** NameSilo nameservers back to the three Cloudoon names; the old zone resumes; propagation can take hours.
2. **Certificate renewal failure:** switch apex and `www` to DNS only, run AutoSSL, read the error, check expiry with `curl --resolve`; if wildcard cannot renew, issue the non-wildcard certificate for named hosts.
3. **Failed deploy:** confirm the automatic rollback happened (`readlink current`, `/job/health`); read the workflow log; if the migration ran, confirm the old release works with the new schema; restore the pre-migrate dump only as a last resort.
4. **Source anomaly:** open the run in admin, compare counts with the fixture and the source site, re-run or accept with `--accept-anomaly`; if the shape changed, add a fixture and fix the model.
5. **Cron missed alert:** check `crontab -l`, the command log, lock files (`flock`, `GET_LOCK`) and the heartbeat service; run by hand.
6. **Outbox dead rows:** read `last_error`, fix the cause (SES status, sandbox, address), resend from the admin queue.
7. **Backup failure:** read `~/logs/r2-upload.log`, check dump freshness and size, re-run by hand, verify with `rclone ls` and `rclone check`.
8. **Restore from R2:** load credentials from the password manager, choose a timestamped prefix, `rclone copy` it to a working directory, `sha256sum -c MANIFEST-*.sha256`, decrypt with `age -d -i <key> <file>.age` using the offline key, restore into a scratch database and compare row counts, then into the target, then restore configuration files. Record elapsed time.
9. **Passenger registration quirks:** the list in section 7, plus the known-good app root, mount-folder permissions and `.htaccess` for each environment.
10. **Total host loss or planned move:** new host, restore per runbook 8, redeploy from git, restore env files, repoint A records in Cloudflare, re-register the app, re-issue certificates, verify mail routing.
11. **Admin lockout or suspected compromise:** for a lockout, clear the block over SSH. For a suspected compromise, rotate the admin password, TOTP secret, recovery codes, `ADMIN_PATH`, Django secret key, HMAC keys, SES credentials, R2 token, host and mailbox passwords, SSH keys and the deploy key; invalidate sessions; review `sync_run` and admin history.
