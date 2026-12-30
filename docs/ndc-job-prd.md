# NDC Jobs Board: Product Requirements Document

Nairobi DevOps Community · 22 December 2026 (admin access hardening)
Status: approved direction; Django backend built locally first
Companion documents: System Design, Task Plan, Project Brief

**How to use this document.** This is the single product reference for the jobs board at `nairobidevops.org/jobs`. It states *what* the product does and the quality bar it must meet. *How* it is built lives in System Design; *what to do next* lives in Task Plan. If this document conflicts with System Design on an implementation detail, System Design wins; if it conflicts on product behaviour, this document wins. Anything marked **Proposed** is a recommendation that has not yet been approved or built. Constraints are listed in section 15.

Requirement IDs (`FR-`, `NFR-`, `SEC-`) are stable. Reference them in commits, tests and issues.

---

## Table of contents

1. Summary
2. Problem
3. Goals and non-goals
4. Users and user stories
5. Scope: tracks and roles
6. Location and eligibility
7. Sources and ingestion rules
8. Functional requirements
9. Data lifecycle
10. API contract (listing and stats)
11. Analytics and privacy
12. Revenue
13. Non-functional requirements and service levels
14. Security requirements
15. Constraints and architecture summary
16. Frontend baseline and gap list
17. Delivery plan and acceptance criteria
18. Success metrics
19. Risks
20. Open questions and decisions
21. Glossary
22. Document history

---

## 1. Summary

The Nairobi DevOps Community has 3,000+ members across Kenya, East Africa and the diaspora. The jobs board is a community-owned listing at `nairobidevops.org/jobs` for infrastructure, cloud, security, software, data and AI, product and QA people in Africa.

Scheduled collectors pull jobs from external sources into our own database. A shared pipeline validates, classifies, labels Africa eligibility, de-duplicates and stores them. Visitors browse a React listing and read server-rendered job pages. Every Apply button goes to the original posting through a tracked, validated redirect. Telegram receives one automated daily digest and a weekly roundup.

It is not a generic board. It exists to answer one question a mainstream board cannot: **will this role actually hire me from Africa?**

**Constraints that shape everything:** cPanel shared hosting (CloudLinux, no root), MySQL 8.0, no Redis, Celery or daemons, free-tier tooling, one maintainer with a full-time job. Maintenance effort is a first-class requirement, which is why failures must announce themselves (section 13).

---

## 2. Problem

- Members search several generic boards and scattered chat forwards, which expire in chat history and have no structure.
- Many "remote" roles silently exclude African candidates through timezone limits, payment incompatibility, background-check rules or unspoken preferences. Members find out at offer stage.
- No single place shows only open, relevant, Africa-aware roles without noise or stale listings.

**Why the community can solve it:** a day-one audience of 3,000+ members, existing Telegram, Slack and WhatsApp channels, 50+ events a year and 20+ partner organisations for the employer pipeline, and a trust signal a generic board cannot copy.

---

## 3. Goals and non-goals

### Goals

| ID | Goal |
|---|---|
| G1 | One trusted destination for relevant jobs. Freshness: Remotive within 9 hours (its limit is 4 fetches a day, 1 reserved for retries); other sources within 7 hours |
| G2 | Show only open listings. A role the source drops leaves the listing within 16 hours (two complete runs, Remotive); a role past its close date leaves within 24 hours |
| G3 | State the Africa eligibility of every role, with the evidence behind it |
| G4 | One automated daily Telegram digest and one weekly roundup |
| G5 | Employer submissions through a moderated queue that never loses a submission |
| G6 | Server-rendered job pages that search engines and Telegram previews can read |
| G7 | Passive revenue through the Remotive affiliate link; schema ready for manually invoiced featured slots |
| G8 | Almost no manual work: automated syncing, expiry, notifications and backups, with automatic alerts when any of them stops |

### Non-goals for launch

- Visitor accounts, saved jobs, application tracking or an ATS.
- Payment processing (featured slots are invoiced by hand).
- A mobile app.
- Slack, X, LinkedIn and WhatsApp automation (Telegram only at launch).
- Scraping LinkedIn, Wellfound or Otta, or any source that forbids it.
- Measuring completed applications or unique visitors.
- Multi-region hosting or automatic failover (a documented recovery procedure and exit triggers replace it).
- Salary normalisation or currency conversion (salary is displayed as given).

---

## 4. Users and user stories

### Personas

- **Job seeker, Brian (Nairobi, mid-level DevOps).** Wants one place to check, salary visible, a clear signal on which roles hire from Kenya, no stale listings.
- **Community explorer, Amina (Kampala, junior).** Arrives through the Telegram digest on a phone; needs a fast, trustworthy page even when thousands open the digest at once.
- **Employer, Priya (engineering manager).** Wants a simple form, confidence it reaches qualified people and that her submission is not lost, and a featured option later.
- **Admin, the maintainer.** Needs approvals to take minutes a week and failures to be visible without watching logs.

### User stories

| ID | As a... | I want to... | So that... | Covered by |
|---|---|---|---|---|
| US-1 | Job seeker | filter by track, role, location type and eligibility | I only see roles I can realistically get | FR-L2 to FR-L5 |
| US-2 | Job seeker | see why a role is labelled "Open worldwide" or "Africa-based" | I can trust the label | FR-J3, section 6 |
| US-3 | Job seeker | see salary, or that it is not disclosed | I can decide before clicking | FR-C4 |
| US-4 | Job seeker | know when a role closes without relying on colour | I can prioritise, including with colour-blindness | FR-C7 |
| US-5 | Job seeker | open a job page and share its link | I can send it to a friend or post it in chat | FR-J1, FR-J2 |
| US-6 | Job seeker | click Apply and land on the employer's real posting | I am not routed through a middleman | FR-A1 to FR-A3 |
| US-7 | Job seeker | still see results when the API is struggling | a hiccup does not look like "no jobs" | FR-L10 |
| US-8 | Community explorer | open a Telegram link and see a fast page | I do not bounce | NFR-P1, NFR-P2 |
| US-9 | Employer | submit a role and get a confirmation email | I know it was received | FR-S1 to FR-S4 |
| US-10 | Employer | have my contact email kept private and deleted | I trust the community with my data | FR-S6 |
| US-11 | Admin | review pending and uncategorised jobs in one queue | approvals take minutes | FR-M1, FR-M2 |
| US-12 | Admin | get alerted when a source, cron, backup or the site fails | I do not have to watch logs | NFR-R1 to NFR-R5 |

---

## 5. Scope: tracks and roles

One classifier, `classify_role(title)` in `apps/ingest/classify.py`, decides role and track. Titles only for launch. Unmatched titles become `Uncategorised`, hidden from the public listing and shown in a weekly admin list for promotion.

| Track | Included | Excluded |
|---|---|---|
| Core | DevOps, SRE, Platform, Cloud, Infrastructure, Sysadmin | Sales and account titles, recruiters |
| Security | Security Engineer, DevSecOps, Cloud Security, AppSec, pentest and red team, detection and incident response, SOC; GRC only if the title also says engineer or automation | Auditors, compliance officers, security guards, security sales |
| Software | Backend, full-stack, frontend, mobile | WordPress, Shopify, React Native gigs |
| Data & AI | ML Engineer, AI Engineer, MLOps, Data Engineer, Data Scientist, Data Analyst | Research scientist, data annotation, AI trainer |
| Product | Product Manager, Product Owner, Technical PM | Product sales, marketing |
| QA | QA engineer, SDET, test automation | Manual data-entry testing |

**Always blocked:** civil, electrical and mechanical engineers, sales, account and director titles, recruiters, finance, Oracle and SAP, designers.

### Classifier rules (normative)

| ID | Rule |
|---|---|
| FR-K1 | Block list is checked **first**, before any positive match |
| FR-K2 | Positive matches use word-boundary regexes, never bare substrings (a legacy bare `'eit '` substring entry was a bug) |
| FR-K3 | Default for unmatched titles is `Uncategorised`, never a DevOps-adjacent type (a past bug promoted every unmatched title to DevOps Engineer and let civil engineers and sales reps into the digest) |
| FR-K4 | A misclassified title is fixed by adding the term to the block list in `classify.py` plus a regression test, never by filtering inside a source adapter |
| FR-K5 | Role values are classifier-defined strings from `facets.role_type`; the frontend `RoleType` is `string`, not a fixed union, and `Uncategorised` is internal only (never a public filter value) |
| FR-K6 | The first 100 labelled jobs are hand-reviewed and become the golden test set. Target accuracy above 95% |

Regression tests are mandatory for: civil engineer, sales engineer, director titles, AI research, Oracle finance, Shopify, React Native, web designer, and the legacy bare `'eit '` substring.

---

## 6. Location and eligibility

Every job carries a UI **location type** and an **eligibility label**.

**Location type (interface):** Africa Remote, Africa Onsite, International Remote. Values: `africa_remote`, `africa_onsite`, `international_remote`.

**Eligibility (the trust layer, with stored evidence):**

| Label | Meaning | Listing | Telegram |
|---|---|---|---|
| Africa-based | Employer or office in an African country | Shown | Yes |
| Open worldwide | Says worldwide, anywhere or global, or names Africa or an African country | Shown | Yes |
| Unclear | No signal | Shown, labelled | No |
| Restricted | Names only non-African regions or countries | Hidden by default | No |

| ID | Rule |
|---|---|
| FR-E1 | The matched phrase and the field it came from are stored with the job as evidence |
| FR-E2 | When unsure, the rule returns **Unclear**, never Open worldwide |
| FR-E3 | A separate **Verified** badge is set only by the admin or by an employer declaration. It is independent of the eligibility label |
| FR-E4 | The legacy `africa_friendly` flag is derived: eligibility is Africa-based or Open worldwide. The quick "Africa-friendly" filter keeps working on that derived value |
| FR-E5 | Restricted jobs are excluded from the listing by default and can be revealed by an explicit filter choice |

---

## 7. Sources and ingestion rules

Every source gets a YAML config (kind, runner, schedule, URLs, response key, rate limit and `daily_fetch_limit`, `freshness_limit_hours`, robots check and result, terms link, attribution, field map) and an adapter that emits **raw records only**. Adding a source never touches pipeline code.

### Source roster

| Phase | Sources |
|---|---|
| Launch | Remotive (JSON API; max 4 fetches a day: 3 scheduled runs plus 1 reserved for retries or a manual run; "via Remotive"; affiliate link), We Work Remotely (RSS, rolling window), employer submissions |
| Phase 4 | Greenhouse, Lever and Ashby boards of hand-approved African and Africa-hiring employers |
| Phase 5 | Jobicy, JobsCollider; then Fuzu, BrighterMonday and partner pages only after a robots and terms check recorded on the source row |
| Excluded for good | LinkedIn Jobs, Wellfound, Otta, WhatsApp scraping, Jooble and Neuvoo, Google Jobs |

Generic source kinds: `api_json`, `rss`, `greenhouse`, `lever`, `ashby`, `jsonld`, `html_selectors`, `playwright`. A custom adapter class is allowed only when a source's structure is unusual. Playwright sources run on GitHub Actions only and reach the board through a signed bundle (section 14).

### Pipeline (normative)

`validate (Pydantic) → normalize → classify → eligibility → dedupe → store → anomaly check → expiry → cache version bump`

### Ingestion rules

| ID | Rule |
|---|---|
| FR-I1 | One failing source never affects another |
| FR-I2 | A failed, partial, skipped or **anomalous** fetch never expires or deactivates anything |
| FR-I3 | Never trust a `limit` parameter; count what was received |
| FR-I4 | A malformed record is dropped, logged and counted as rejected; it never fails the batch |
| FR-I5 | Never bypass authentication, CAPTCHAs or access controls; never enable stealth or anti-bot features in any library |
| FR-I6 | Check robots.txt and terms for every new source and record the result on the source row |
| FR-I7 | Show attribution ("via Source") and link back where the source's terms require it |
| FR-I8 | Never cross-post to LinkedIn or Google Jobs |
| FR-I9 | Remotive jobs are delayed 24 hours by design (source terms) |
| FR-I10 | Collectors call `budget.consume(source)` before every HTTP request. Scheduled runs may use `daily_fetch_limit - 1`; the last fetch is reserved. At zero the run is recorded `skipped_budget`, nothing expires, and two skips in a row alert |
| FR-I11 | Retries use exponential backoff with capped attempts |
| FR-I12 | Every failed fetch or parse is logged with the source and the reason |

### Anomaly protection

A source can return HTTP 200 with half its list. Every run is checked **before** expiry is applied:

| Check | Trips when |
|---|---|
| Count drop | Accepted count below 60% of the median of the last 5 complete runs (median of at least 10 jobs) |
| Reject ratio | More than 20% of fetched records rejected, or the response key or field set differs from the saved shape |
| Mass expiry | The run would mark more than 30% of the source's active postings gone |

When any check trips: the run is stored with `anomaly` set and `complete = false`, nothing expires, an alert is sent, and the source shows as degraded in the admin. A human re-runs it or accepts it with `sync_source <slug> --accept-anomaly <run_id>`, which records `accepted_by` and marks that run accepted so its `would_expire` deletions are executed exactly once under the admin's audit trail. Sources with fewer than 10 active postings are exempt from the count check.

### De-duplication

Implemented in `backend/apps/ingest/dedupe.py`; contributor detail is in `docs/backend/deduplication.md`.

1. Same source: unique `(source, external_id)`. A repeat sighting updates `last_seen_at`; on a clean complete non-anomalous run it resets `missing_runs` to 0, clears `gone_at`, and returns an `expired` canonical job to `pending_review` (clearing `expired_at`, never auto-active). It never creates another job or posting. Incomplete or anomalous runs do not reset expiry state.
2. Cross-source: `dedup_key = sha256(normalized title | normalized company | country-or-remote)`. A match against an open (`pending_review`/`active`) job whose `created_at` is in the inclusive window `[now - 14 days, now]` attaches the new posting to the existing job, provided the job has no posting from the incoming source yet. Future-dated candidates are excluded. The first-inserted job keeps its page and fields.
3. Ambiguous matches (same normalized title and company, different `country-or-remote`) create a new job in `pending_review` and are never auto-merged. Exact matches take precedence over ambiguity. Distinct `external_id` listings from one source create separate jobs.
4. Precedence: same-source → exact `dedup_key` → ambiguous → new job.

---

## 8. Functional requirements

### 8.1 Listing page (`/jobs`, React)

Keep the existing listing, filters, dark design and `useJobs` approach. Paginated, with loading, empty and error states.

| ID | Requirement |
|---|---|
| FR-L1 | **Stats** (open count, closing this week, last synced), **filter facets** and **per-source health** come from the API. No call for 1,000 rows to count things. The API enforces its own page-size cap (default 20, maximum 50) |
| FR-L2 | Filters: free-text search, track, role type, location type, eligibility (default hides Restricted), experience level, posted within, sort (newest, closing soon, relevance) |
| FR-L3 | Quick-filter pills in the hero for location type and "Africa-friendly" stay in sync with the sidebar filters |
| FR-L4 | Changing any filter or sort resets to page 1 |
| FR-L5 | Search input has a clear button; the Search button works (submits or focuses results) or is removed |
| FR-L6 | Filter panel is a sidebar on desktop and a sheet on mobile, with an active-filter count badge and "Clear all" |
| FR-L7 | A banner names any degraded source and does not block other listings |
| FR-L8 | Featured jobs are marked and ranked consistently; a featured strip label appears only when at least one featured job is on the page |
| FR-L9 | Pagination shows at most 5 page numbers around the current page with first and last, and scrolls to top on change |
| FR-L10 | **Degraded service.** When the API fails (5xx or network), show the last successful response for the same query (kept in `sessionStorage` for 10 minutes) under a "showing saved results" banner. If none, show an error state whose **Retry button genuinely refetches**. A 5xx or 503 is never shown as "no roles match" |
| FR-L11 | Empty state (no matches) offers "Clear all filters" |
| FR-L12 | Consent banner for analytics with equal visual weight on Accept and Decline, withdrawable later |
| FR-L13 | Accessible and responsive; `prefers-reduced-motion` respected (animations use `motion-safe:`) |

### 8.2 Job card

| ID | Requirement |
|---|---|
| FR-C1 | Initials avatar instead of remote company logos (the CSP blocks arbitrary image hosts) |
| FR-C2 | Title links to the job page (`page_path`); company name shown beside it |
| FR-C3 | Badges: location (detail if present, else the location type), eligibility, Verified (when set), up to 3 tech tags then "+N" |
| FR-C4 | Salary shown as given, with the correct currency symbol and period ("From", "Up to" or a range); otherwise "Salary not disclosed" |
| FR-C5 | "via Source" attribution shown where required (FR-I7) |
| FR-C6 | Apply button uses `apply_path` (the tracked redirect). Where the Remotive affiliate applies, the button discloses it (section 12) |
| FR-C7 | Urgency indicator never relies on colour alone: it always carries text (for example "Closes in 3d") and an icon or shape. Thresholds: today, 7 days or less, 14 days or less, otherwise neutral. When there is no close date, show "Posted …" |
| FR-C8 | Cards stack responsively; Apply sits at the bottom on mobile |

### 8.3 Job page (`/job/<slug>`, Django, server-rendered)

| ID | Requirement |
|---|---|
| FR-J1 | Shows title, company, badges, location, salary, plain-text description with paragraphs, tags, attribution and the Apply button |
| FR-J2 | Open Graph and Twitter tags (Telegram previews do not run JavaScript) and `JobPosting` JSON-LD |
| FR-J3 | Shows the eligibility label and its stored evidence (the matched phrase), so the label is verifiable |
| FR-J4 | Closed jobs show a "this role has closed" notice and drop the JSON-LD for 5 days, then return HTTP 410. Confirm against Google's current job-posting guidance before implementing |
| FR-J5 | Served from a shared cache so the daily digest spike does not depend on a cold application start (NFR-P2) |
| FR-J6 | Slugs end in a short id; reserved slug words: `api`, `out`, `health`, `static`, `sitemap.xml`. `/job/` redirects to `/jobs` |
| FR-J7 | `/job/sitemap.xml` lists active jobs; robots rules include `Disallow: /job/out/` |

### 8.4 Apply redirect (`/job/out/<id>`)

| ID | Requirement |
|---|---|
| FR-A1 | Takes a job id, never a URL. It only **redirects** to a stored, validated `apply_url`; it never fetches the target |
| FR-A2 | Only `http` and `https` URLs are redirected; validated at ingest and again at render. Links whose `apply_url_status` fails validation are not redirected |
| FR-A3 | Response is `no-store`. A per-job per-day apply-click counter is incremented with an atomic upsert; known bots are skipped by user agent before the write. Counters carry no IP, user agent or identifier |

### 8.5 Employer submission

| ID | Requirement |
|---|---|
| FR-S1 | Slide-over form with the 14 fields in section 8.5.1, plain text only, client-side validation, success and error states |
| FR-S2 | Flow: form → email confirmation link (valid 48 hours, signed, single use) → review queue → admin approval → live listing and next digest |
| FR-S3 | **No lost submissions.** A submission is stored before any email is attempted. Confirmation and decision emails go through the `email_outbox` with retries; a permanently failing email appears in the admin queue for manual resend |
| FR-S4 | Abuse limits: 3 submissions an hour and 10 a day per visitor key; honeypot field; always lands in `pending_review` |
| FR-S5 | Admin auto-flags: apply domain differs from email domain, URL shorteners, blocklisted words, duplicates |
| FR-S6 | The contact name and contact email are private (never shown publicly), are classified as personal data, and are deleted 90 days after the decision through the automated privacy deletion flow; both are included in subject-access/export responses |

#### 8.5.1 Submission fields (Proposed)

Confirm this list before building the form (open question O-10).

| # | Field | Type | Required |
|---|---|---|---|
| 1 | Company name | text | yes |
| 2 | Company website | URL | yes |
| 3 | Contact name | text | yes (private; 90-day deletion) |
| 4 | Contact email | email | yes (private; 90-day deletion) |
| 5 | Job title | text | yes |
| 6 | Track / role type | select | yes |
| 7 | Location type | select | yes |
| 8 | Location detail | text | no |
| 9 | Hires from Africa? (eligibility declaration) | select | yes |
| 10 | Salary min, max, currency, period | numbers and selects | no |
| 11 | Description | plain text | yes |
| 12 | Tech tags | list | no |
| 13 | Apply URL | URL | yes |
| 14 | Close date | date | no (default 60 days) |

### 8.6 Telegram

| ID | Requirement |
|---|---|
| FR-T1 | Daily digest at 09:00 EAT (06:00 UTC) into the Jobs topic: up to about 10 jobs grouped by track, Core first, **only Africa-based and Open worldwide** |
| FR-T2 | Weekly roundup on Monday at 10:00 EAT |
| FR-T3 | Links are `/job/<slug>?src=tg`. Nothing is sent when there is nothing new |
| FR-T4 | The job pages in the digest are warmed in the cache just before posting |
| FR-T5 | A failed post is retried by the next run (honouring Telegram's `retry_after`) without affecting others. Double runs are harmless (unique notification key) |
| FR-T6 | Staging uses its own bot and a private test group; an environment with no chat id sends nothing |

### 8.7 Admin and moderation

| ID | Requirement |
|---|---|
| FR-M1 | Pending-review queue (ambiguous dedupes, employer submissions) with approve and reject |
| FR-M2 | Weekly `Uncategorised` list for promotion into a track |
| FR-M3 | Source health view with anomaly review (accept or re-run) |
| FR-M4 | Outbox dead-row queue with manual resend |
| FR-M5 | Set Verified and Featured (`featured_until`) |
| FR-M6 | Admin lives at a secret path with TOTP and login rate limiting (section 14). Moderators come later with approve and reject only |

---

## 9. Data lifecycle

### Status machine

`pending_review → active → expired → archived`; `rejected` is reachable only from `pending_review`. An `expired` job returns to `pending_review` when one of its postings is seen again on a clean complete, non-anomalous run; `rejected` and `archived` stay closed.

### Expiry rules

| Source type | A posting is gone when… |
|---|---|
| Complete-snapshot source (for example Remotive) | Two consecutive **complete, non-anomalous** runs omit it |
| Rolling-window source (for example RSS) | Never by absence; only by age (45 days) or close date |
| Employer listing | Close date, else 60 days |

- A run with `complete = false` never changes `missing_runs` and never resets seen-posting expiry state.
- Only a clean complete non-anomalous run resets `missing_runs` to 0 and clears `gone_at` for postings seen in that run; `first_seen_at` is preserved. L08C defers this until run completeness/anomaly status is known and does not reset on partial, failed, skipped or anomalous runs.
- When all postings of a job are gone, the job becomes `expired`.
- Absence-based expiry is applied at the end of each sync. The daily `expire_jobs` handles age and close-date expiry only.

### Retention

| Item | Rule |
|---|---|
| Closed job page | Notice for 5 days, then HTTP 410 |
| Description and raw payload | Stripped 30 days after expiry |
| Tombstone (id, slug, title, company, dates) | Kept 12 months |
| Employer contact name and contact email (personal data) | Never public; deleted 90 days after the decision by the automated privacy erasure flow; both included in subject-access/export responses |
| Sent `email_outbox` rows | 30 days (`to_email` cleared at the 90-day employer deadline) |
| `notification` and `sync_run` | 90 days |
| `rate_limit_hit` | 24 hours |
| Counters | Rolled up monthly |

Schema changes go only through Django migrations committed to git, **expand-then-contract**, with a database dump before `migrate`.

---

## 10. API contract (listing and stats)

**Proposed.** The shapes below are the target for `/job/api/*`. Finalise at Task Plan step L11 and keep `useJobs.ts` in lockstep. All endpoints are read-only except submissions.

### Endpoints

| Path | Method | Cache | Purpose |
|---|---|---|---|
| `/job/api/jobs` | GET | 60 s server cache; `public, max-age=30, s-maxage=60, stale-while-revalidate=120` | Paginated listing plus `stats`, `facets`, `source_status` |
| `/job/api/stats` | GET | 5 min | Stats and facets only |
| `/job/api/submit` | POST | `no-store`, rate limited | Employer submission |
| `/job/api/submit/confirm/<token>` | GET or POST | `no-store`, rate limited | Email confirmation |
| `/job/health` | GET | `no-store` | Liveness and DB check; JSON always includes the `python` key, plus `django`, `db`, `release` |
| `/job/health/freshness` | GET | `no-store` | 200 inside SLO, 503 when a source is stale or an outbox row is dead |

### Query parameters for `/job/api/jobs` (server-enforced caps)

| Param | Rule |
|---|---|
| `q` | Free text, max 100 characters |
| `track`, `role_type`, `location_type`, `eligibility` | Multi-value, max 10 values each |
| `africa_friendly` | Boolean, derived from eligibility |
| `experience`, `posted_within` | Single value |
| `sort` | `newest` (default), `closing_soon`, `relevance` (salary sort is optional and not in the launch set) |
| `page` | 1 to 200 |
| `per_page` | Default 20, **maximum 50** (a request for 1000 returns 50) |

Out-of-range values are clamped, not errors; malformed values return 400. Unknown parameters are ignored. `q` searches title, company and description using FULLTEXT (`job_search_ft`; tags are not indexed). Terms shorter than the FULLTEXT minimum (3 characters) fall back to `LIKE` on title and company only, with no leading wildcard on description; the fallback orders by `posted_at` descending. For `sort=relevance`, order by FULLTEXT score descending, then `posted_at` descending; without `q`, `relevance` falls back to `newest`.

### Job object (listing item)

```json
{
  "id": 1234,
  "slug": "senior-sre-acme-k3f9a",
  "title": "Senior SRE",
  "company": "Acme",
  "track": "core",
  "role_type": "SRE",
  "experience_level": "senior",
  "location_type": "africa_remote",
  "location_detail": "Kenya",
  "eligibility": "africa_based",
  "eligibility_evidence": "Nairobi (location)",
  "verified": false,
  "is_affiliate": true,
  "is_featured": false,
  "salary_min": 4000,
  "salary_max": 6000,
  "salary_currency": "USD",
  "salary_period": "monthly",
  "tags": ["kubernetes", "terraform", "aws"],
  "posted_at": "2026-12-18T09:00:00Z",
  "closes_at": null,
  "days_remaining": null,
  "source": "Remotive",
  "page_path": "/job/senior-sre-acme-k3f9a",
  "apply_path": "/job/out/1234"
}
```

`is_affiliate` drives the "Affiliate link" disclosure beside Apply; `eligibility_evidence` is a string or null (the phrase and field are kept separately in the database per FR-E1).

### Envelope

```json
{
  "jobs": [ /* job objects */ ],
  "total": 87,
  "page": 1,
  "per_page": 20,
  "total_pages": 5,
  "stats": { "open_count": 87, "closing_this_week": 6, "last_synced_at": "2026-12-20T10:02:11Z" },
  "facets": { "track": {"core": 31}, "role_type": {"SRE": 12}, "location_type": {"africa_remote": 22}, "eligibility": {"open_worldwide": 40} },
  "source_status": [ { "slug": "remotive", "name": "Remotive", "status": "ok", "last_success_at": "2026-12-20T10:02:11Z" } ]
}
```

Notes: field names follow `docs/jobs-api-contract.md` v0.3. `source` is a plain string (not an object), never a slug; "last synced" is derived at render time from `stats.last_synced_at`; `source_status[].status` is `ok`, `degraded` or `down` and drives the per-source banner. Salary period values must be reconciled with the frontend: `annual` shows "yr", `monthly` shows "mo", and a null `salary_period` renders no period suffix.

---

## 11. Analytics and privacy

| ID | Requirement |
|---|---|
| NFR-A1 | GA4 loads **only after consent**, with shortest retention and Google signals off. It will under-count because developers block it |
| NFR-A2 | Cookieless internal counters per job per day: views and apply clicks, no IP, no user agent, no identifiers. They count clicks, not completed applications |
| NFR-A3 | Rate limiting uses a keyed hash that changes daily and is deleted after 24 hours; it cannot be reversed to an address or linked across days |
| NFR-A4 | **Fix before launch:** `analytics.js` currently loads GA without consent on production |
| NFR-A5 | Kenya's Data Protection Act applies to employer emails and GA. Check the Data Protection Commissioner's registration guidance (this is not legal advice). Rewrite the privacy page to match |

---

## 12. Revenue

- **Now:** Remotive affiliate (30% of the first payment, 90-day cookie, no approval). Disclose it on the Apply button. Early-traffic estimate is about $113 a month from 100 visitors a day, scaling with traffic.
- **Later:** manually invoiced featured slots with `featured_until`; Remote.com employer affiliate on the employer call-to-action. Payment integration only after sustained traffic.
- The existing employer call-to-action section ("Post a Job", "Learn about featuring") on `/jobs` stays; "Post a Job" opens the submission form, "Learn about featuring" links to the featuring explainer (to be written).

---

## 13. Non-functional requirements and service levels

### Service levels (measured from outside the host)

| Measure | Target |
|---|---|
| Availability of `/jobs` and `/job/health` | 99.0% per month (about 7 hours of allowed downtime) |
| Response time | p95 under 800 ms with a warm cache; cold start under 3 s |
| Data freshness | Remotive newest complete run within 9 h; other sources within 7 h |
| Closed roles removed | Within 16 h of the source dropping them (Remotive); within 24 h of a close date |
| Daily digest | Posted by 09:15 EAT on 99% of days that have new jobs |
| Email outbox | 95% sent within 15 minutes; none pending beyond 24 h |
| Backups | A new encrypted set every 24 hours; restore test passes quarterly |

If the monthly downtime budget is spent, risky changes (DNS, large deploys) wait until the next month.

### Performance and capacity

| ID | Requirement |
|---|---|
| NFR-P1 | Cached public pages (job page 10 minutes) and API responses (listing 60 seconds); paginated queries with server-side caps |
| NFR-P2 | The 09:00 EAT digest spike is absorbed by the shared file cache, pre-warming and, later, the Cloudflare edge cache. Load test: a few hundred requests to one job page in a minute |
| NFR-P3 | Counters use atomic upserts (`INSERT … ON DUPLICATE KEY UPDATE x = x + 1`) |
| NFR-P4 | Long commands process in batches of at most 500 rows with short transactions |
| NFR-P5 | **Host exit triggers:** start moving to a small VPS if any LVE limit is above 70% p95 for 3 days, 3+ host-caused 503s occur in 7 days, the uptime SLO is missed for host reasons two months running, or sync or backup runs regularly exceed their window |

### Reliability and recoverability

| ID | Requirement |
|---|---|
| NFR-R1 | Every scheduled command has its own dead-man check (start, success, fail) that alerts when it stops running |
| NFR-R2 | The site, data freshness and certificate expiry are watched from outside the host (uptime, `/job/health/freshness`, TLS expiry alerts at 21 and 7 days) |
| NFR-R3 | A failed health check after a release **automatically restores the previous release**; migrations are backward compatible so that is always safe and are never reversed automatically |
| NFR-R4 | Nightly encrypted (age) off-server backups to R2, locked against deletion, checked by an independent canary; restore tested with real data in Phase 1, before launch and quarterly |
| NFR-R5 | Recovery point 24 hours; recovery time 4 to 8 hours (to be replaced by the measured value) |
| NFR-R6 | No single source can break the board; failures are logged with source and reason and shown in admin |
| NFR-R7 | A single JSON log line per command run, no secrets, emails or raw IPs; logs rotate |

### Quality

| ID | Requirement |
|---|---|
| NFR-Q1 | ruff, `ruff format --check`, mypy, pytest, `pip check`, `pip-audit`, `manage.py check --deploy` clean |
| NFR-Q2 | ESLint, Prettier and `tsc --noEmit` clean |
| NFR-Q3 | Zero SonarQube warnings or code smells before any phase is marked done |
| NFR-Q4 | Required tests: normalizers, classifier (golden set plus regressions), eligibility, dedupe, expiry state machine, anomaly breaker, fetch budget, outbox backoff, rate limiting, `safe_fetch`, API client error handling, queries, filters, pagination, retry that really refetches, empty, error and stale-while-error states |

---

## 14. Security requirements

| ID | Requirement |
|---|---|
| SEC-1 | All external data is untrusted. Pydantic shape checks for every source's raw response; size and field caps; descriptions stored as **plain text**; any HTML goes through an allowlist sanitizer; escape on render |
| SEC-2 | URLs must be `http` or `https`; reject others at ingest and again at render |
| SEC-3 | ORM or parameterised queries only; no string-built SQL |
| SEC-4 | Any code that fetches a URL we did not choose (today `check_links`) uses `apps/common/netsafe.safe_fetch`: ports 80 and 443 only; resolve once and reject if **any** address is non-global; connect to the pinned IP with the original Host and SNI; follow at most 3 redirects, revalidating each hop; timeouts and size cap |
| SEC-5 | Public write path is employer submission only: honeypot, rate limit, signed single-use token (48 hours), plain text, always `pending_review` |
| SEC-6 | Rate-limit key is `HMAC(HMAC(master_secret, utc_date), client_ip)` stored in the database (`rate_limit_hit`), purged after 24 hours. Behind Cloudflare, read `CF-Connecting-IP` only when the peer is inside Cloudflare's published ranges |
| SEC-7 | `DEBUG=False` in staging and production; strict `ALLOWED_HOSTS`; staged HSTS (300 s, then 1 week, then 1 year, no preload until stable); secure cookies; nosniff; frame deny; strict-origin-when-cross-origin referrer policy. `SECURE_PROXY_SSL_HEADER` only after confirming what Passenger forwards |
| SEC-8 | Admin: secret path read from `ADMIN_PATH` and never committed (obscurity, not a control), strong password, TOTP enforced on the server, custom admin views wrapped in `admin_view`, login rate limit of 5 failures per 15 minutes per key (**Proposed:** a higher threshold or growing delay per username so others cannot lock the admin out, plus an SSH command to clear blocks), 8-hour session, IP restriction only on a stable address. Admin logins and lockouts raise alerts |
| SEC-9 | Secrets in `~/config/*.env`, mode 600, outside the web root; never in git, chat or logs |
| SEC-10 | Supply chain: hash-pinned wheels-only requirements (`pip install --require-hashes --only-binary=:all:`), `pip-audit`, restricted deploy key, GitHub environment protection on production, Actions pinned to commit SHAs |
| SEC-11 | Playwright bundles from GitHub Actions: HMAC-SHA256 compared with `hmac.compare_digest`, SHA-256 checksum, `key_id` for rotation, reject a repeated `run_id` and any bundle older than 48 hours. No public write endpoint for scrapers |
| SEC-12 | Accounts: 2FA on Cloudflare, NameSilo, GitHub, the host and the admin mailbox; registrar lock on |

**Accepted risks:** the origin is directly reachable (no WAF or DDoS layer while everything is DNS only); shared-host tenancy; secrets exist inside the encrypted backup archive (so keep the R2 credentials and age key separately).

---

## 15. Constraints and architecture summary

### Stack

- Frontend: React + TypeScript + Tailwind, ESLint, Prettier.
- Backend: Python 3.12, Django 5.2 LTS (pinned `>=5.2,<5.3`), PyMySQL, httpx, lxml, Pydantic. **Do not write new PHP.**
- Database: MySQL 8.0.44, utf8mb4, strict SQL mode. Django 6 is blocked until the host has MySQL 8.4+.
- Hosting: cPanel (CloudLinux), Setup Python App (Passenger), SSH, cron. DNS on Cloudflare (DNS only), registrar NameSilo.
- Backups: age-encrypted to Cloudflare R2 with bucket lock and lifecycle rules.
- Application mail: Amazon SES SMTP through the outbox table.
- Browser automation: Playwright on GitHub Actions only, never on cPanel.

### URL map

| Path | Served by |
|---|---|
| `/`, `/jobs`, other SPA routes | React |
| `/api/luma/*`, `/api/imagesCloudinary.php` | Existing PHP proxies, **leave alone** |
| `/job/<slug>` | Django job page (cached) |
| `/job/out/<id>` | Django tracked redirect (never cached) |
| `/job/api/*` | Django JSON |
| `/job/health`, `/job/health/freshness` | Django health |
| `/job/static/*` | Apache, from the mount folder |
| `/job/sitemap.xml` | Django sitemap |
| `/job/<secret>/` | Django admin |

Do not mount Django at `/jobs`. On the server Django sees paths without `/job` (`SCRIPT_NAME=/job`).

### Layers (no layer does another's job)

`apps/common` (safe_fetch, ratelimit, heartbeat, MonitoredCommand, cache helpers) · `apps/sources` (collectors: HTTP and parse only) · `apps/ingest` (validate, normalize, classify, dedupe, pipeline) · `apps/catalog` (models, queries, API, pages, sitemap, admin, health) · `apps/notify` (digest, weekly, Telegram client, outbox sender) · `apps/stats` (counters, rollups) · `apps/submissions` (form, token, review queue).

### Scheduled commands (UTC)

| Command | Schedule | Heartbeat window |
|---|---|---|
| `sync_source remotive` | `0 2,10,18 * * *` | 9 h |
| `sync_source weworkremotely` | `30 */6 * * *` | 7 h |
| `expire_jobs` | `0 21 * * *` | 25 h |
| `send_outbox` | `*/10 * * * *` | 30 min |
| `notify_digest` | `0 6 * * *` | 25 h |
| `notify_weekly` | `0 7 * * 1` | 8 d |
| `check_links` | weekly | 8 d |
| `rollup_stats`, `purge_old` | nightly | 25 h |
| `import_bundle` | hourly (once Actions sources exist) | 2 h |
| Backup upload | `45 22 * * *` | 25 h |

Cron lines wrap `flock -n`, use absolute interpreter paths and put only the command in the Command field. Every command extends `MonitoredCommand` (heartbeat, `GET_LOCK`, one JSON log line, non-zero exit on failure).

---

## 16. Frontend baseline and gap list

The existing `jobs.tsx` is the starting point. It keeps its layout and dark design. This table records what the rewrite (Task Plan L15) must change. Verified against the current file.

| # | Current behaviour in `jobs.tsx` | Required change | Req |
|---|---|---|---|
| 1 | A second `fetch` requests `per_page=1000` to count "closing this week" | Remove it; use `stats.closing_this_week` from the API | FR-L1 |
| 2 | Retry button calls `patchFilters({ page: 1 })` and `setFilters(prev => ({...prev, page: 1}))`, which does nothing when already on page 1 | Retry calls `refetch()` from `useJobs` | FR-L10 |
| 3 | No fallback when the API fails; error replaces the whole list | Saved-results fallback in `sessionStorage` (10 minutes) plus banner; 503 handled distinctly from empty | FR-L10 |
| 4 | Hero shows "Updated {lastSync}" twice (once as fallback text, once as its own item) | Show closing-this-week (or open count) and one "Updated" item | FR-L1 |
| 5 | Search button has no handler | Make it work or remove it | FR-L5 |
| 6 | Company logos load from remote URLs with a briefcase fallback | Initials avatar; no remote images (CSP) | FR-C1 |
| 7 | Card title is plain text; Apply uses `affiliate_apply_url ?? apply_url` | Title links to `page_path`; Apply uses `apply_path` (tracked redirect) | FR-C2, FR-C6 |
| 8 | Urgency uses colour plus an emoji ("🔴 Closes in …", "⚠") | Text plus a shape or icon that does not depend on colour; consistent wording | FR-C7 |
| 9 | "Closing today" pulse uses `animate-pulse` unconditionally | Use `motion-safe:animate-pulse` | FR-L13 |
| 10 | Only role type, location type and Africa-friendly filters | Add track, eligibility (default hides Restricted), experience level, posted-within; keep Africa-friendly as derived | FR-L2 |
| 11 | Africa-friendly shown as a boolean badge | Eligibility badge (four labels) plus separate Verified badge | FR-C3, FR-E3 |
| 12 | `job.source` accessed as a value while the Job type may be an object | `source` is a string; render "via {source}" | section 10 |
| 13 | "Last synced" comes from the hook as a string | Derive from `stats.last_synced_at` at render time | section 10 |
| 14 | Salary always shows a dollar-sign icon even for non-USD | Currency-neutral icon (or none); symbol comes from the currency map | FR-C4 |
| 15 | No per-source health UI | Banner driven by `source_status` | FR-L7 |
| 16 | Page owns the filter state but `useJobs` owns paging via `setPage` | Page owned by the caller; hook is a pure fetcher with `refetch` | section 10 |
| 17 | `VITE_API_URL` defaults to `http://localhost:8000` | Set to `/job/api`; Vite dev server proxies `/job` | section 15 |
| 18 | The single large component file | Split into components (`JobCard`, `FilterPanel`, `Pagination`, `Hero`, banners) | NFR-Q3 |
| 19 | `statisticsData` fallback strings for members and events | Keep, but confirm the numbers stay accurate (3,000+ members across docs vs "4,000+" fallback) | open question O-9 |
| 20 | Employer CTA buttons have no handlers | "Post a Job" opens the submission form; "Learn about featuring" links to the explainer | section 12 |
| 21 | Sheet and sidebar both render the same `FilterPanel` | Keep; add focus management and an accessible label for the active-count badge | FR-L6, FR-L13 |

Keep unchanged: the `Seo` component use, `Navbar` and `Footer`, the filter sheet on mobile, the pagination component logic (5 numbers around current), the currency symbol map, and the `formatPostedAt` helper.

---

## 17. Delivery plan and acceptance criteria

Detailed tasks, gates and the cleanup list are in Task Plan. The phases and their exit criteria:

| Phase | Scope | Acceptance (exit gate) |
|---|---|---|
| **S** Server baseline | DNS sign-off, certificate test and fallback, cleanup, R2 rules, monitoring (heartbeats, uptime, TLS), SES route | Task Plan section S complete; alerts proven with forced failures |
| **L** Local build | Repo, models, classifier, eligibility, collectors, pipeline with breaker and budget, API with caps and cache, pages, outbox, rate limiting, admin, frontend rewrite | **Local gate:** ruff, format check, mypy, pytest, `pip check`, `pip-audit`, `check --deploy`, `tsc`, ESLint, Prettier clean; breaker, budget, outbox, rate-limit, safe-fetch and cache tests pass; 100 jobs hand-reviewed; zero SonarQube warnings |
| **1** First deploy to staging | Backend workflow with automatic rollback, Remotive and WWR on staging | Rollback rehearsal passes; 100 jobs reviewed; **one week with zero false expiries**; first restore test with real data; forced-failure drill produced alerts |
| **2** Public surface | API with stats, facets and source health; job pages and JSON-LD; sitemap; counters; consent-gated GA; saved-results fallback | Cache headers verified on the live host; Lighthouse and rich-result checks pass on a sample job page |
| **3** Telegram | Digest with pre-warm, weekly roundup | Staging digest posts to the test group; retry and `retry_after` handled; no double posts |
| **4** Submissions and launch | Employer flow with outbox, first ATS sources, load test, production cutover, PHP retired | SES `dkim=pass` and `dmarc=pass`; forced SMTP failure recovers; load test within limits; second restore test passed; D1 answered |
| **5** Growth | Analytics admin page, moderators, Jobicy, JobsCollider, optional Playwright bundles, optional proxy | Per-feature acceptance written when scoped |
| **6** Monetisation | Featured slots and payments, employer portal | Per-feature acceptance written when scoped |

### Release acceptance checklist (production cutover)

- [ ] All Phase 1 to 4 gates met.
- [ ] Availability and freshness monitors green for 7 days on staging.
- [ ] Origin certificate valid beyond the next renewal window and monitored at 21 and 7 days.
- [ ] Consent banner live; GA does not load before consent.
- [ ] Digest has posted on staging for 7 consecutive days with no duplicates.
- [ ] Backup canary green; latest restore test recorded with elapsed time.
- [ ] D1 answered and the PHP API handled accordingly.

---

## 18. Success metrics

| Horizon | Targets |
|---|---|
| 30 days after launch | 30+ active listings, 50+ daily unique visitors on the listing, 2+ employer submissions, average listing age under 45 days, Telegram live |
| 90 days | 80+ active listings, 150+ daily visitors, 10+ employer submissions, $50+ a month affiliate revenue |
| Quality | Classifier accuracy above 95% on the golden set; zero false expiries in the first month; no missed daily digest |
| Reliability | Availability and freshness SLOs met in each of the first 3 months; zero lost submissions; every induced failure in the staging drill produced an alert |
| Later | Featured revenue $200+ a month; apply click-through 15% of page views |

Visitor numbers are indicative: GA under-counts, and internal counters measure views and clicks, not unique visitors.

---

## 19. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Origin certificate (wildcard) not renewing under Cloudflare DNS. Its stated expiry was **19 Dec 2026**; the outcome is not recorded in the current documents | Browser warnings for all visitors | **Confirm the current expiry immediately** (`openssl s_client`), fall back to a non-wildcard HTTP-validated certificate (D4), keep the TLS-expiry monitor |
| Silent sync, cron or backup failure | Stale or lost data | Heartbeat per command, freshness endpoint, backup canary |
| Source returns a truncated but valid response | False mass expiry | Anomaly breaker; nothing expires on anomaly |
| Remotive 4-a-day limit leaves no retry room | Stale Remotive data | 3 scheduled runs plus 1 reserved fetch |
| Digest traffic spike on a cold Passenger app | Slow or failed pages at 09:00 | Shared cache, pre-warm, uptime pings, optional proxy |
| Shared-host limits (EP, PMEM, CPU, NPROC, IO) | 503s | Load test, readings, exit triggers |
| Lost age key or R2 credentials | Backups unreadable | Two offline copies, credentials stored separately, test decrypt after rotation |
| Misclassified titles reach the digest | Trust loss | Block list first, golden set, regression test per bug, `Uncategorised` hidden |
| Wrong eligibility label | Members apply to roles that exclude them | Evidence stored and shown, Unclear on doubt, Verified badge separate |
| Origin directly reachable, no WAF | Abuse or DDoS | Rate limits, cache; proxy plan (accepted risk) |
| Free-tier monitoring limits unverified | Fewer checks than planned | Check limits before choosing (D8); combine low-frequency checks |
| One maintainer | Slow recovery | Runbooks, alerts that name the runbook, low-maintenance design |

---

## 20. Open questions and decisions

| # | Question | Blocks |
|---|---|---|
| D1 | Is production `/jobs` publicly linked and calling the PHP API? If so, keep the PHP API until Django is live, or ship a maintenance state | PHP removal |
| D2 | Does `www.nairobidevops.org` serve the site or redirect to the apex? | `ALLOWED_HOSTS`, certificate names |
| D3 | SES sandbox status and the sending address | Employer submissions |
| D4 | Certificate fallback (proposed: non-wildcard HTTP-validated certificate for named hosts) | Certificate renewal |
| D5 | The approved ATS employer list | Phase 4 sources |
| D6 | Keep `nairobid_restoretest` for the quarterly restore test? | Restore tests |
| D7 | Approve the SLO targets and host exit-trigger thresholds | Monitoring configuration |
| D8 | Which free uptime and dead-man service, after checking limits | Monitoring |
| D9 | Does the host allow forced commands in `authorized_keys`? | Restricted deploy key |
| O-1 | Salary display when only one bound is known (frontend shows "From" or "Up to"; confirm) | Card design |
| O-2 | Moderators: owner only now; later approve and reject only. When? | Phase 5 |
| O-9 | Community size to show in the employer CTA: 3,000+ (docs) versus the 4,000+ fallback in `jobs.tsx` | Employer CTA copy |
| O-10 | Confirm the 14 submission fields (section 8.5.1) | Submission form |
| O-11 | Confirm the 410-after-5-days rule against Google's current job-posting guidance | Job page |

---

## 21. Glossary

- **Track:** one of six groupings (Core, Security, Software, Data & AI, Product, QA) assigned by `classify_role()`.
- **Role type:** the specific title family within a track, a classifier-defined string (frontend `RoleType = string`); `Uncategorised` is internal and never public.
- **Eligibility:** a four-label judgement of whether a role hires from Africa, with stored evidence.
- **Verified:** a human-set badge, independent of eligibility.
- **Posting:** one listing from one source. A **job** is the canonical record and can have several postings.
- **Complete run:** a sync in which every sub-request succeeded and no anomaly was raised.
- **Anomaly breaker:** the check that holds a suspicious run so nothing expires.
- **Outbox:** the database table through which all application email is sent, with retries.
- **Dead-man switch:** an external check that alerts when an expected ping does not arrive.
- **Mount folder:** `~/jobsboard-mounts/<env>/`, the persistent folder through which Apache serves `/job`.
- **Local gate:** the set of checks that must pass before the first deploy.

---

## 22. Document history

| Version | Date | Notes |
|---|---|---|
| 1.0 | 20 December 2026 | First release of the PRD as a standalone reference, with requirement IDs, user stories, API contract proposal, frontend gap list, acceptance criteria and risks. Items marked Proposed need approval |
| 1.1 | 22 December 2026 | Admin access hardening: SEC-8 and SEC-12 |
