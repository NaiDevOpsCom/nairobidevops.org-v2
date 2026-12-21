# [L11A] Real jobs API: replace the stub, add stats, facets and source health
milestone: Phase L: Local build
labels: type: feature, area: backend, area: frontend, priority: high
blocked_by: L09

## Context
`apps/catalog/stub_api.py` serves seed data that already follows `docs/jobs-api-contract.md`. This issue replaces it with queries over the database behind the same contract, so the frontend keeps working unchanged. No listing query may load the whole table.

## Tasks
- [ ] `/job/api/jobs`: filters `q`, `track`, `role_type`, `location_type`, `eligibility`, `experience`, `posted_within`, `sort` (including `relevance` with `q`), `page`, `per_page`
- [ ] Server-side caps: `per_page` default 20 and maximum 50 (a client asking for 1000 receives 50), `page` maximum 200, `q` maximum 100 characters, each list at most 10 values; out-of-range numbers are clamped, malformed values are 400
- [ ] Eligibility default hides Restricted; `Uncategorised` is never returned; only `active` jobs
- [ ] Search: FULLTEXT on title, company and description first, `LIKE` only for terms shorter than the FULLTEXT minimum and only on title and company (no leading-wildcard `LIKE` on description). Ranking for `sort=relevance`: FULLTEXT-eligible queries rank by score descending then `posted_at` descending; short-query `LIKE` fallback has no score, so rank those matches by `posted_at` descending
- [ ] Response includes `stats` (`open_count`, `closing_this_week`, `last_synced_at`), `facets` over all visible open jobs, and `source_status` per source
- [ ] `/job/api/stats` endpoint (counts for the hero and the future analytics page)
- [ ] Map empty strings to `null` for `location_type` and `salary_period`; `apply_path` is `/job/out/<id>`, `page_path` is `/job/<slug>`
- [ ] Delete `stub_api.py` and its URL routes once the real endpoint passes the same contract tests
- [ ] Tests on MySQL: every filter, sort, cap, the 400s, and the contract shape

## Acceptance criteria
- The existing stub contract tests pass against the real endpoint
- A request for `per_page=1000` returns 50 and one query never scans the whole table
- The frontend listing works with no change

## References
Task Plan v3.1 L11, docs/jobs-api-contract.md, System Design v2.1 section 9

# [L11B] Response caching, Cache-Control headers and stale-if-error
milestone: Phase L: Local build
labels: type: feature, area: backend, priority: medium
blocked_by: L04A3, L11A

## Context
Caching absorbs the digest spike without new infrastructure and works with or without Cloudflare in front. Public content is cached; redirects, health, submissions and admin never are.

## Tasks
- [ ] Job page: file cache 10 min; `Cache-Control: public, max-age=60, s-maxage=600, stale-while-revalidate=600, stale-if-error=3600`
- [ ] `/job/api/jobs`: cache keyed by normalised query string, 60 s; `public, max-age=30, s-maxage=60, stale-while-revalidate=120`
- [ ] `/job/api/stats` and facets: 5 min; `public, max-age=60, s-maxage=300`
- [ ] `no-store` on `/job/out/*`, `/job/health*`, `/job/api/submit*` and the admin path
- [ ] On a database error serve a cached page stale instead of a 500 when a copy exists
- [ ] Version bump invalidation after a sync that changed a job, on expiry and on admin edit
- [ ] Tests: headers per route, invalidation after a sync, stale-if-error path

## Acceptance criteria
- Header table in System Design section 9 is matched exactly by tests
- No cached response ever carries `Set-Cookie`

## References
Task Plan v3.1 L11, System Design v2.1 section 9

# [L11C] Health endpoints: liveness and data freshness
milestone: Phase L: Local build
labels: type: feature, area: backend, area: monitoring, priority: medium
blocked_by: L08C

## Context
`/job/health` exists and keeps the `python` key the deploy gate greps for. Freshness is a separate endpoint so a stale source can never fail a deploy, while an outside monitor still sees it.

## Tasks
- [ ] `/job/health/freshness`: per source, hours since the last complete successful run; count of pending, failed and dead outbox rows; oldest pending outbox age
- [ ] Return 503 when any source exceeds its `freshness_limit_hours` or any outbox row is dead; otherwise 200
- [ ] Contain no secrets, ids or job data
- [ ] Add `no-store`
- [ ] Add disk and inode use to the warning set (read by `rollup_stats`)
- [ ] Tests: fresh, stale source, dead outbox row, no data yet

## Acceptance criteria
- A source past its limit turns the endpoint 503 and the external monitor alerts
- `/job/health` never depends on sync freshness

## References
Task Plan v3.1 L11, System Design v2.1 sections 4 and 10

# [L12A] Server-rendered job page with Open Graph and JobPosting JSON-LD
milestone: Phase L: Local build
labels: type: feature, area: backend, area: seo, priority: high
blocked_by: L11A

## Context
Every job has its own page at `/job/<slug>`. Telegram previews and search engines do not run JavaScript, so the page must be server-rendered with its metadata. Descriptions are plain text, escaped on render.

## Tasks
- [ ] Route `/job/<slug>` registered LAST in `config/urls.py` so reserved words (`api`, `out`, `health`, `static`, `sitemap.xml`) and the secret admin path never become slugs
- [ ] Template: title, company, eligibility and Verified badges, location, salary, plain-text description with paragraphs, tags, attribution ("via Source"), Apply button to `/job/out/<id>`
- [ ] Open Graph and Twitter card tags
- [ ] `JobPosting` JSON-LD (title, description, datePosted, validThrough, hiringOrganization, jobLocation or applicantLocationRequirements, baseSalary when disclosed)
- [ ] Escape everything on render and test with XSS payloads in every text field
- [ ] Settle the route order between the secret admin path and the slug route and add a test for it

## Acceptance criteria
- The page renders without JavaScript and validates in Google's Rich Results test
- Hostile text in any field is shown as text, never executed

## References
Task Plan v3.1 L12, PRD v4.1 section 8 (Job page)

# [L12B] Closed-job lifecycle: notice, 410 and data stripping
milestone: Phase L: Local build
labels: type: feature, area: backend, area: seo, area: privacy, priority: medium
blocked_by: L12A, L09

## Context
A closed job keeps its page with a notice for 5 days, then returns 410 Gone. Descriptions and raw payloads are stripped 30 days after expiry, and a tombstone stays 12 months. The 5-day rule must be confirmed against Google's current job-posting guidance before it ships.

## Tasks
- [ ] Confirm the 410 timing against Google's current job-posting documentation and record the result
- [ ] Closed jobs show a "this role has closed" notice and drop the JSON-LD
- [ ] After 5 days return 410
- [ ] `purge_old` strips description and raw payload 30 days after expiry, keeps a tombstone for 12 months, and sets `stripped_at`
- [ ] Remove closed pages from the sitemap
- [ ] Tests at each time boundary

## Acceptance criteria
- Day 4 shows the notice without JSON-LD, day 6 returns 410, day 31 has no description in the database

## References
Task Plan v3.1 L12, PRD v4.1 section 9

# [L12C] Tracked redirect /job/out/<id> and cookieless counters
milestone: Phase L: Local build
labels: type: feature, area: backend, area: security, area: privacy, priority: high
blocked_by: L12A

## Context
Every Apply button goes to the original posting through a validated redirect. It takes an id, never a URL, so it cannot be turned into an open redirect, and it never fetches the target. Counters are per job per day with no IP, user agent or identifiers, and they count clicks, not applications.

## Tasks
- [ ] Look up the posting by id; redirect only to a stored `http` or `https` URL; 404 otherwise and for `apply_url_status = blocked`
- [ ] Apply the affiliate parameter for sources that have one (Remotive) from configuration
- [ ] `no-store` and a plain 302
- [ ] Atomic counter upserts into `DailyStat` (`views`, `apply_clicks`); skip known bots by user agent before the write
- [ ] Increment `views` on the job page and `apply_clicks` on the redirect
- [ ] Tests: unknown id, `javascript:` URL in storage, `//evil` input, concurrent clicks, bot skipping

## Acceptance criteria
- `/job/out/https://evil.example` is a 404
- 200 concurrent clicks produce exactly 200 counts

## References
Task Plan v3.1 L12, System Design v2.1 sections 8 and 9

# [L12D] Sitemap and robots rules
milestone: Phase L: Local build
labels: type: task, area: backend, area: seo, priority: low
blocked_by: L12A

## Context
Search engines need a sitemap of open job pages. The tracked redirect must never be crawled, or bots would inflate the counters and follow affiliate links.

## Tasks
- [ ] Django sitemap at `/job/sitemap.xml` listing only active jobs
- [ ] Reference it from `robots.txt`
- [ ] Add `Disallow: /job/out/` and keep the admin path out of any public file
- [ ] Update the existing frontend sitemap scripts if they assume a different location
- [ ] Test: closed and pending jobs are absent, URLs carry the `/job` prefix

## Acceptance criteria
- The sitemap validates and contains only open jobs

## References
Task Plan v3.1 L12 and Phase 2, System Design v2.1 URL map

# [L13A] Admin: register the models and the review queues
milestone: Phase L: Local build
labels: type: feature, area: backend, priority: high
blocked_by: L04

## Context
The maintainer's weekly work should take minutes: approve pending jobs, promote unrecognised titles, set the Verified badge. None of the new tables are registered in the admin yet.

## Tasks
- [ ] Register `Source`, `Company`, `Job`, `Posting`, `SyncRun`, `Submission`, `Notification`, `EmailOutbox`
- [ ] Pending-review queue with approve and reject actions (reject only from `pending_review`)
- [ ] Weekly `Uncategorised` list showing titles and which rule fired, with a way to promote a title (and a reminder that the fix is a classifier rule plus a regression test, not an admin override)
- [ ] Set `verified` and `featured` (with `featured_until`) from the admin
- [ ] Read-only views for raw payloads; never render description HTML
- [ ] List filters and search for the daily review work

## Acceptance criteria
- A pending job can be approved or rejected in two clicks
- No admin action edits eligibility evidence silently

## References
Task Plan v3.1 L13, PRD v4.1 section 4 (admin persona)

# [L13B] Admin: source health, anomaly review and outbox resend
milestone: Phase L: Local build
labels: type: feature, area: backend, area: monitoring, priority: medium
blocked_by: L08D, L14C

## Context
Failures must be visible without watching logs. The admin is where the maintainer inspects a held anomaly run and resends emails that permanently failed. The admin dashboard (DASH07 to DASH09) later surfaces the same items as tiles with inline actions, and calls the same service functions, so build the actions as functions here that both the admin lists and the dashboard can use.

## Tasks
- [ ] Source health page: last run, status, counts, anomaly reason, freshness against the limit, requests used today against the budget
- [ ] Anomaly review: compare counts, then re-run or accept (records `accepted_by`)
- [ ] Dead outbox rows queue with `last_error` and a resend action
- [ ] Surface the most recent failed commands
- [ ] Tests: the actions are permission-checked and idempotent

## Acceptance criteria
- A held run can be accepted from the admin and the audit field is filled
- A dead email can be resent with one action

## References
Task Plan v3.1 L13, System Design v2.1 sections 5 and 11, runbooks 4 and 6

# [L13C] Admin hardening: TOTP, login rate limit, session timeout, secret path
milestone: Phase L: Local build
labels: type: task, area: backend, area: security, priority: high
blocked_by: L13A, L04A1

## Context
A secret path is obscurity, not a control. The real controls are a strong password, a second factor, throttled login and a short session. The admin is the highest-value target on the site.

## Tasks
- [ ] TOTP with `django-otp` (confirm a wheel is available on the host first)
- [ ] Login rate limit: 5 failures per 15 minutes per key AND per username, using the database-backed limiter
- [ ] Session timeout 8 hours; secure, HTTP-only cookies
- [ ] Optional IP allowlist in `.htaccess`; Cloudflare Access when the apex is proxied later
- [ ] Moderators (later) get approve and reject only, never settings or user management
- [ ] Tests: admin without TOTP is refused, lockout after repeated failures per username, session expiry

## Acceptance criteria
- An account without a second factor cannot reach any admin page
- Brute forcing one username from many addresses is throttled

## References
Task Plan v3.1 L13, System Design v2.1 section 8 (Admin)

# [L14A] check_links: weekly apply-URL sampling through safe_fetch
milestone: Phase L: Local build
labels: type: feature, area: backend, area: security, priority: low
blocked_by: L04A2, L08C

## Context
Apply links rot and can be hijacked. A weekly sample verifies they still resolve. It fetches URLs we did not choose, so it goes only through `safe_fetch`.

## Tasks
- [ ] `check_links` on `MonitoredCommand`, weekly, sampling a bounded number of active postings
- [ ] Fetch only through `safe_fetch`; refuse private and loopback targets
- [ ] Update `apply_url_status` (`ok`, `broken`, `blocked`); blocked and broken links stop being redirected and raise a count for the admin
- [ ] Respect the sources' terms and rate limits; never bypass authentication or CAPTCHAs
- [ ] Tests with a stubbed resolver covering private-address links

## Acceptance criteria
- A link that resolves to a private address is marked blocked and never redirected

## References
Task Plan v3.1 L14, System Design v2.1 section 8

# [L14B] rollup_stats and purge_old maintenance commands
milestone: Phase L: Local build
labels: type: feature, area: backend, area: privacy, priority: medium
blocked_by: L04A1, L12C

## Context
Counters roll up monthly, and several kinds of data have retention deadlines that must be enforced by a command, not by memory.

## Tasks
- [ ] `rollup_stats` (nightly): fold `DailyStat` into `MonthlyRollup`; also read disk and inode use for the freshness warning set
- [ ] `purge_old` (nightly), in batches of at most 500 rows with short transactions: strip description and raw payload 30 days after expiry; delete `notification` and `sync_run` rows after 90 days; delete sent `email_outbox` rows after 30 days; clear `to_email` and employer emails 90 days after the decision; delete `rate_limit_hit` rows older than 24 hours; delete tombstones after 12 months
- [ ] Both on `MonitoredCommand` with 25-hour heartbeat windows
- [ ] Tests at each retention boundary

## Acceptance criteria
- Each retention rule from PRD section 9 has a test that fails if the rule is removed

## References
Task Plan v3.1 L14, PRD v4.1 sections 9 and 10, System Design v2.1 section 5 (Retention)

# [L14C] send_outbox: retrying email delivery through SES
milestone: Phase L: Local build
labels: type: feature, area: backend, area: email, priority: high
blocked_by: L04

## Context
Django never sends mail inline. A transient SMTP error must never lose an employer submission, so every application email is a row in `email_outbox` and a command delivers it with backoff.

## Tasks
- [ ] `send_outbox` every 10 minutes on `MonitoredCommand` (30-minute heartbeat window)
- [ ] Select `pending` and `failed` rows with `next_attempt_at <= now`, lock each row, send via SMTP behind an interface so tests use a fake
- [ ] Backoff 10 minutes, 30 minutes, 2 hours, 6 hours, 24 hours; dead after 6 attempts, raising a critical alert
- [ ] Permanent rejections (invalid address) go straight to `dead`
- [ ] `idempotency_key` (for example `submission_confirm:<id>`) prevents duplicates when a request is retried
- [ ] Tests: forced SMTP failure then recovery, dead after 6, permanent rejection, concurrent senders

## Acceptance criteria
- A forced SMTP outage followed by recovery delivers every queued message exactly once
- A dead row alerts and appears in the admin queue

## References
Task Plan v3.1 L14 and L16, System Design v2.1 section 11 (Email outbox delivery)
