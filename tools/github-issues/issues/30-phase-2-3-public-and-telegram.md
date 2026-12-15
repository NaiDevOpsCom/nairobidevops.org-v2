# [PUB01] Consent-gated Google Analytics and a rewritten privacy page
milestone: Phase 2: Public surface
labels: type: task, area: privacy, area: frontend, priority: high

## Context
`analytics.js` currently loads Google Analytics without consent on production. That must be fixed before launch. GA4 may load only after the visitor accepts, with the shortest retention and Google signals off. It will under-count because developers block it.

## Tasks
- [ ] Stop loading GA until consent is given; no GA cookies or requests before then
- [ ] Configure GA4: shortest data retention, Google signals off, IP anonymisation as available
- [ ] Rewrite the privacy page: what GA collects, the cookieless internal counters (no IP, no user agent, no identifiers), employer email handling and the 90-day deletion, who to contact
- [ ] Verify in the browser network tab that nothing loads before consent and that withdrawing consent stops it
- [ ] Remove the injected Cloudflare analytics beacon if the apex is ever proxied (the CSP blocks it anyway)

## Acceptance criteria
- A fresh visit makes no GA request; accepting starts it; declining or withdrawing stops it

## References
PRD v4.1 section 10, Task Plan v3.1 Phase 2

# [PUB02] Consent banner with equal-weight choices, withdrawable
milestone: Phase 2: Public surface
labels: type: feature, area: privacy, area: frontend, area: a11y, priority: high
blocked_by: PUB01

## Context
A consent banner that makes declining harder than accepting is a dark pattern and weakens consent under data-protection rules. The choices need equal weight and the decision must be reversible.

## Tasks
- [ ] Banner with Accept and Decline of equal size and prominence, no pre-ticked options
- [ ] Store the choice without a tracking cookie (local storage is enough) and respect it on every page
- [ ] A visible control (footer link) to change or withdraw consent
- [ ] Keyboard and screen-reader accessible; does not trap focus or block the page unnecessarily
- [ ] Component tests

## Acceptance criteria
- Accept and decline are equally easy; consent can be withdrawn at any time

## References
PRD v4.1 sections 8 and 10

# [PUB03] Apply the www decision to ALLOWED_HOSTS, certificates and redirects
milestone: Phase 2: Public surface
labels: type: task, area: backend, area: infra, priority: medium
blocked_by: DEC-D2

## Context
Decision D2 settles whether `www` serves or redirects. The result must reach the application settings, the certificate host list and the web server redirect.

## Tasks
- [ ] Set strict `ALLOWED_HOSTS` to exactly the hostnames chosen in the decision
- [ ] Ensure the origin certificate covers those hostnames
- [ ] Implement the redirect (if chosen) at the web server, with the right status code, and confirm `/job/*` paths survive it
- [ ] Canonical URLs in pages, sitemap and JSON-LD use the chosen host
- [ ] Test every hostname returns the expected result, and an unknown Host header is rejected

## Acceptance criteria
- Unknown hosts get 400; www and apex behave exactly as decided

## References
Task Plan v3.1 Phase 2, D2

# [PUB04] Previews and SEO validation: Open Graph, JSON-LD, sitemap, Search Console
milestone: Phase 2: Public surface
labels: type: task, area: seo, area: testing, priority: medium

## Context
Search and chat previews are a main acquisition path, and Telegram previews do not run JavaScript. These checks need the live staging or production site.

## Tasks
- [ ] Validate a job page in Google's Rich Results test (JobPosting valid, no errors)
- [ ] Check the Telegram preview of a `/job/<slug>?src=tg` link and the Open Graph and Twitter tags
- [ ] Submit `/job/sitemap.xml` in Google Search Console and check coverage
- [ ] Confirm `robots.txt` references the sitemap and disallows `/job/out/`
- [ ] Confirm closed jobs drop the JSON-LD and later return 410 as designed
- [ ] Check the `/jobs` listing page title and meta description

## Acceptance criteria
- Rich Results test passes and previews render title, company and eligibility

## References
PRD v4.1 section 8 (Job page), Task Plan v3.1 Phase 2

# [PUB05] Production frontend cut over from the PHP API to Django
milestone: Phase 2: Public surface
labels: type: task, area: frontend, area: backend, priority: high
blocked_by: L15A, ST10, DEC-D1

## Context
Production `/jobs` may still call the PHP API. The listing must switch to the Django API in one controlled step, with the PHP path kept (or a maintenance state shown) according to decision D1 until Django is proven live.

## Tasks
- [ ] Confirm `VITE_API_URL` and the build for production point at `/job/api`
- [ ] Deploy the frontend on a day with no DNS change
- [ ] Verify the listing, filters, pagination, search and job links against production data
- [ ] Verify the health gate in the frontend workflow still passes
- [ ] Keep a one-step way back (the previous frontend release) until the PHP API is retired

## Acceptance criteria
- Production `/jobs` is served entirely from the Django API with no console errors

## References
Task Plan v3.1 D1 and Phase 2

# [PUB06] Remotive attribution and affiliate compliance
milestone: Phase 2: Public surface
labels: type: task, area: frontend, area: backend, area: privacy, priority: medium

## Context
Remotive's terms require attribution and a link back, and the affiliate link (30% of the first payment, 90-day cookie) must be disclosed on the Apply button. Never cross-post Remotive jobs to LinkedIn or Google Jobs.

## Tasks
- [ ] "via Remotive" attribution on cards and pages and a link back to the source where the terms require it
- [ ] Disclose the affiliate link next to the Apply button (done on cards; also on the job page)
- [ ] Affiliate parameter applied only in the redirect, configured per source, never stored in job data
- [ ] Confirm Remotive's 24-hour delay and 4-fetch limit are respected
- [ ] Add a short "how we make money" statement to the About or privacy page

## Acceptance criteria
- Every Remotive job shows attribution and a disclosure on the card and page

## References
PRD v4.1 sections 7 and 11

# [PUB07] Verify counters are cookieless and correct
milestone: Phase 2: Public surface
labels: type: task, area: privacy, area: testing, priority: medium
blocked_by: L12C

## Context
The internal counters are the board's only reliable measure because GA under-counts. They must record views and apply clicks without any identifier.

## Tasks
- [ ] Inspect the database: `DailyStat` holds only job, date and counts
- [ ] Confirm no cookie is set by job pages or the redirect
- [ ] Confirm bot user agents are skipped and a real browser click is counted exactly once
- [ ] Compare counters with GA over a week and note the expected gap
- [ ] Confirm the Telegram link source (`?src=tg`) is not stored per user

## Acceptance criteria
- Counters match a manual click test and no identifier is stored anywhere

## References
PRD v4.1 section 10, System Design v2.1 section 8

# [TG01] Telegram client and notification bookkeeping behind an interface
milestone: Phase 3: Telegram
labels: type: feature, area: notifications, area: backend, priority: high
blocked_by: L08C

## Context
Telegram is the only notification channel at launch. The client sits behind an interface so tests use a fake, and the `Notification` table's unique key `(channel, kind, period_key, topic_id)` makes double runs harmless.

## Tasks
- [ ] Client for the Bot API (sendMessage with topic support, HTML or MarkdownV2 escaping done correctly)
- [ ] Honour Telegram's `retry_after` on rate limits
- [ ] Record each attempt in `Notification` (status, attempts, `last_error`, `external_message_id`)
- [ ] An environment with no chat id sends nothing
- [ ] Fake client and unit tests for success, rate limit and failure
- [ ] Never log the bot token

## Acceptance criteria
- Running a notification command twice in the same period posts once

## References
Task Plan v3.1 Phase 3, System Design v2.1 section 5

# [TG02] notify_digest: the daily Telegram digest at 09:00 EAT
milestone: Phase 3: Telegram
labels: type: feature, area: notifications, area: backend, priority: high
blocked_by: TG01, L11A

## Context
The digest is the board's main distribution channel. It posts up to about 10 new jobs grouped by track, Core first, and only jobs that are Africa-based or Open worldwide. Nothing is sent when there is nothing new.

## Tasks
- [ ] Command `notify_digest` at `0 6 * * *` (09:00 EAT) on `MonitoredCommand`, 25-hour heartbeat window
- [ ] Select active jobs not yet announced, eligibility Africa-based or Open worldwide, grouped by track with Core first, at most about 10
- [ ] Links are `/job/<slug>?src=tg`
- [ ] Pre-warm each job page into the cache before posting so the first readers hit a warm page
- [ ] Post to the Jobs topic; send nothing when there are no new jobs
- [ ] A failed post is retried by the next run without affecting other commands
- [ ] Tests with the fake client: grouping, limits, empty day, failure then retry

## Acceptance criteria
- The digest is posted by 09:15 EAT on 99% of days with new jobs
- Unclear and Restricted jobs never appear

## References
PRD v4.1 section 8 (Telegram), System Design v2.1 section 9

# [TG03] notify_weekly: Monday roundup
milestone: Phase 3: Telegram
labels: type: feature, area: notifications, area: backend, priority: medium
blocked_by: TG02

## Context
A weekly summary on Monday at 10:00 EAT recaps the week's best new roles and gives the community a reason to open the board.

## Tasks
- [ ] Command `notify_weekly` at `0 7 * * 1` with an 8-day heartbeat window
- [ ] Roundup content: new roles this week, closing soon, a link to the listing
- [ ] Reuse the digest selection rules (eligibility, grouping)
- [ ] Include the weekly admin list of Uncategorised titles in an admin-only message or email (not the public channel)
- [ ] Tests: content, empty week, duplicate run

## Acceptance criteria
- One roundup per week, none when there is nothing to report

## References
PRD v4.1 section 8 (Telegram)

# [TG04] Staging bot, private test group and Jobs topic id
milestone: Phase 3: Telegram
labels: type: task, area: notifications, needs: maintainer, priority: medium
blocked_by: TG01

## Context
Staging must never post to the public community. It uses its own bot and a private test group.

## Tasks
- [ ] Create the staging bot with BotFather and a private test group; add the bot with the needed permissions
- [ ] Find the chat id and the Jobs topic thread id
- [ ] Store the token and ids only in the staging env file
- [ ] Post a test digest and weekly roundup and check formatting, links and the preview
- [ ] Confirm an environment with no chat id sends nothing

## Acceptance criteria
- A staging digest posts to the test group and nowhere else

## References
Task Plan v3.1 Phase 3

# [TG05] Production bot, Jobs topic and failure behaviour
milestone: Phase 3: Telegram
labels: type: task, area: notifications, area: monitoring, needs: maintainer, priority: medium
blocked_by: TG02, TG03, TG04, ST10

## Context
Going live means a public post under the community's name. Failures must be visible and must not repeat.

## Tasks
- [ ] Create the production bot, add it to the community group and the Jobs topic
- [ ] Store the token and ids in the production env file only
- [ ] Dry-run the first digest to the test group, then enable production
- [ ] Confirm the failure path: a failed post is retried by the next run, honours `retry_after`, and alerts when the dead-man check goes silent
- [ ] Add the digest heartbeat and the 09:15 EAT SLO check

## Acceptance criteria
- Production digest posts on schedule and a forced failure alerts

## References
PRD v4.1 sections 8 and 12 (digest SLO)
