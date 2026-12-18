# [LN01] Employer submissions go live end to end
milestone: Phase 4: Submissions and launch
labels: type: feature, area: backend, area: email, priority: high
blocked_by: L16C, L16D, S05, ST10

## Context
Employer submissions need working SES (out of the sandbox, DKIM and DMARC passing), the outbox, the form and the review queue, all together on production. The recovery point of 24 hours should be revisited as soon as employer data exists.

## Tasks
- [ ] Walk the whole flow in production: form, confirmation email, link within 48 hours, review queue, approval, live listing, next digest
- [ ] Verify emails land in the inbox (not spam) with `dkim=pass` and `dmarc=pass`
- [ ] Verify abuse limits (3 an hour, 10 a day) and the honeypot against a scripted attempt
- [ ] Verify the contact email is never shown publicly and is cleared 90 days after the decision
- [ ] Review the recovery point: consider a 6-hourly dump now that submissions are unique data
- [ ] Write the short employer guidance page (what happens, how long, how to get featured)

## Acceptance criteria
- A real test employer submits and sees the job live; nothing lost on a forced email failure

## References
PRD v4.1 sections 8 and 14, Task Plan v3.1 Phase 4

# [LN02] First ATS sources: Greenhouse, Lever and Ashby boards
milestone: Phase 4: Submissions and launch
labels: type: feature, area: backend, area: data, priority: medium
blocked_by: DEC-D5, L08D

## Context
Company boards on Greenhouse, Lever and Ashby expose public job feeds and add trustworthy employer-direct listings. Each hand-approved employer is one config file, and generic adapters cover all three.

## Tasks
- [ ] Generic collectors for `greenhouse`, `lever` and `ashby` kinds, with raw Pydantic models and fixtures per provider
- [ ] One YAML per approved employer from the approved list, each with robots and terms check recorded on the source row
- [ ] Employer-direct listings: eligibility from the board's location fields plus company location
- [ ] Respect rate limits and use the fetch budget; one failing board never affects another
- [ ] Schedules, heartbeats and freshness limits per source
- [ ] Hand-review the first batch of jobs

## Acceptance criteria
- Adding an employer needs only a YAML file; fixtures cover each provider's shape

## References
PRD v4.1 section 7, Task Plan v3.1 Phase 4

# [LN03] Load test and capacity check before launch
milestone: Phase 4: Submissions and launch
labels: type: task, area: testing, area: infra, priority: high
blocked_by: ST08, TG05

## Context
Launch with a live digest sends real traffic at the cold app. Re-measure with production data and the real caching headers before cutover.

## Tasks
- [ ] Repeat the digest-spike simulation on production-like data with cache cold and warm
- [ ] Record Resource Usage and compare with the 70% exit triggers
- [ ] Check p95 response under 800 ms warm and cold start under 3 s
- [ ] Decide whether to enable the Cloudflare proxy before launch (see the proxy rollout issue)
- [ ] Record results and any tuning made

## Acceptance criteria
- No limit above 70% p95 and the SLO targets met in the test

## References
System Design v2.1 sections 9 and 10, Task Plan v3.1 Phase 4

# [LN04] Production cutover and PHP fully retired
milestone: Phase 4: Submissions and launch
labels: type: task, area: infra, area: ci-cd, needs: maintainer, priority: high
blocked_by: PUB05, LN01, LN03, S15

## Context
The cutover is the moment the public site depends on Django. Everything should be proven earlier, so this issue is a short, rehearsed checklist with a rollback path.

## Tasks
- [ ] Pick a day with no DNS change and no other deploy
- [ ] Take a fresh backup and confirm it uploaded
- [ ] Deploy `main` through the workflow; verify health, `/jobs`, a job page and `/job/out/<id>`
- [ ] Verify monitors, heartbeats and the digest are all green after the first scheduled cycle
- [ ] Confirm PHP is gone (retirement issue done) and `/jobs-api/` is retired
- [ ] Announce to the community
- [ ] Keep the rollback path (previous release, runbook 3) ready for 48 hours

## Acceptance criteria
- Production serves the Django board; monitors green for 48 hours

## References
Task Plan v3.1 Phase 4, System Design v2.1 section 13

# [LN05] Second restore test and the launch readiness review
milestone: Phase 4: Submissions and launch
labels: type: task, area: testing, area: infra, needs: maintainer, priority: high
blocked_by: LN01

## Context
A restore test with real production data (including employer submissions) must pass before launch, and the whole reliability checklist should be confirmed in one place.

## Tasks
- [ ] Restore production data into the scratch database and compare row counts; record the elapsed time
- [ ] Confirm backups are locked, rotated and canary-monitored
- [ ] Confirm every cron command has a heartbeat and every monitor alerted in a drill
- [ ] Confirm the certificate renews (not just the edge certificate)
- [ ] Confirm secrets rotated where needed and nothing sensitive is in git
- [ ] Review SLO measurements and the error budget so far

## Acceptance criteria
- Restore passes within the recorded recovery time and every readiness item is ticked

## References
PRD v4.1 sections 12 and 13, System Design v2.1 section 6

# [LN06] Kenya Data Protection Act: registration and notices
milestone: Phase 4: Submissions and launch
labels: type: task, area: privacy, needs: maintainer, priority: medium

## Context
Kenya's Data Protection Act applies to employer emails and Google Analytics. Whether the community must register with the Data Protection Commissioner depends on its processing. This is a checklist, not legal advice.

## Tasks
- [ ] Check the Commissioner's current guidance on registration for the community's activities
- [ ] Register if required, and record the registration number
- [ ] Make sure the privacy page states the lawful basis, retention (employer email 90 days after decision), and how to request access or deletion
- [ ] Define who handles a data-subject request and how fast
- [ ] Review third parties that receive data: Google Analytics, Amazon SES, Cloudflare, Telegram

## Acceptance criteria
- Registration question answered with evidence; privacy page matches actual behaviour

## References
PRD v4.1 section 10, System Design v2.1 section 8 (Privacy)

# [GR01] Measure the PRD success metrics through the dashboard
milestone: Phase 5: Growth
labels: type: task, area: dashboard, area: data, priority: medium
blocked_by: DASH10, DASH12, DASH15, DASH17, LN04

## Context
This used to be a single "analytics admin page". It is now delivered by the admin dashboard (the DASH issues), so what remains here is the process: using it, and proving that every metric in PRD section 13 can actually be read from it after launch. The 30-day and 90-day targets only matter if someone looks at them.

## Tasks
- [ ] After launch, check each PRD section 13 metric against the dashboard: active listings, daily visitors, employer submissions, average listing age, affiliate revenue, classifier accuracy, false expiries, digest reliability, apply click-through
- [ ] List any metric the dashboard cannot show and decide to add it, replace it, or drop it (the board deliberately does not measure unique visitors)
- [ ] Review the targets at 30 and 90 days and record the outcome in a comment
- [ ] Set a monthly 15-minute review habit with the numbers and the actions that follow
- [ ] Update the targets in the dashboard when the plan changes

## Acceptance criteria
- Every PRD metric has a source on the dashboard or a recorded reason it has none
- The 30-day and 90-day reviews are written down

## Approach
Do not build a new page here. If a number is missing, add it to the dashboard as a panel or a metric, through the existing framework.

## References
PRD v4.1 section 13, docs/admin-dashboard-design.md

# [GR02] Moderators with approve and reject only
milestone: Phase 5: Growth
labels: type: feature, area: backend, area: security, priority: low
blocked_by: L13C

## Context
The owner is the only admin today. Moderators should be able to clear the review queue without being able to change settings or users.

## Tasks
- [ ] A Moderators group with permission only to approve and reject pending jobs and submissions
- [ ] TOTP required for moderators as well
- [ ] Audit who approved or rejected each item
- [ ] Tests for what a moderator can and cannot reach

## Acceptance criteria
- A moderator cannot open settings, users or sources

## References
PRD v4.1 section 15, System Design v2.1 section 8 (Admin)

# [GR03] More free sources: Jobicy and JobsCollider
milestone: Phase 5: Growth
labels: type: feature, area: data, area: backend, priority: low
blocked_by: L08D

## Context
Jobicy has a similar 4-fetches-a-day limit to Remotive. Both are added as generic JSON sources with a YAML file each.

## Tasks
- [ ] Check robots and terms for each and record the result on the source row
- [ ] Config, raw model and fixtures per source; attribution
- [ ] Schedules that respect each source's limit and the reserved-fetch rule
- [ ] Hand-review the first jobs; update the golden set and eligibility tests with new location styles

## Acceptance criteria
- Both sources run with heartbeats and no duplicate jobs against existing sources

## References
PRD v4.1 section 7

# [GR04] Regional sources: Fuzu, BrighterMonday and partner pages
milestone: Phase 5: Growth
labels: type: feature, area: data, priority: low
blocked_by: GR03

## Context
African boards add real local roles but may restrict automated access. They are added only after a robots and terms check recorded on the source row. LinkedIn, Wellfound, Otta, Jooble, Neuvoo and Google Jobs are excluded for good.

## Tasks
- [ ] Per source: read robots.txt and terms, record the result and the date, and stop if automated access is not permitted
- [ ] Prefer a feed or API or a partner agreement over scraping
- [ ] Never bypass authentication, CAPTCHAs or access controls, and enable no stealth features
- [ ] Config, adapter and fixtures for each permitted source
- [ ] Partner pages: agree the format with the partner first

## Acceptance criteria
- Only sources with a recorded, permitted check are enabled

## References
PRD v4.1 section 7 (Excluded for good)

# [GR05] Playwright sources on GitHub Actions with signed bundles
milestone: Phase 5: Growth
labels: type: feature, area: backend, area: security, area: ci-cd, priority: low
blocked_by: GR04, S20

## Context
Some sources need a browser. Chromium cannot run on the memory-pressured host, so Playwright runs on GitHub Actions and publishes a signed bundle that a cPanel cron job pulls. There is no public write endpoint for scrapers.

## Tasks
- [ ] Actions workflow that runs the Playwright adapters and publishes `bundle.jsonl` and `manifest.json` (schema version, run id, key id, per-source status and counts, SHA-256, HMAC signature)
- [ ] `import_bundle` command (hourly, 2-hour heartbeat): verify HMAC with `hmac.compare_digest` and the checksum, reject a repeated run id and any bundle older than 48 hours, validate every record, then feed the normal pipeline
- [ ] Accept two keys during rotation; rehearse the key rotation before the first production bundle
- [ ] Tests: bad HMAC, expired bundle, unknown key id, repeated run id

## Acceptance criteria
- A tampered or replayed bundle is rejected and logged

## References
System Design v2.1 section 8 (Supply chain), Project Brief v2.1 (architecture)

# [GR06] Cloudflare proxy rollout for the apex
milestone: Phase 5: Growth
labels: type: task, area: infra, area: security, priority: medium
blocked_by: LN04, DEC-D2

## Context
The proxy is the cheapest way to absorb the digest spike and add filtering, so its prerequisites are tracked as planned work. Everything is DNS only today. Mail names, `cpanel`, `whm`, `webmail`, MX, TXT and SRV stay DNS only permanently. The proxy does not hide the origin IP (SPF and grey records publish it), so treat it as a performance and filtering layer.

## Tasks
- [ ] Turn off Rocket Loader, email obfuscation, Auto Minify and the web analytics beacon (the CSP blocks injected scripts)
- [ ] Cache rules: cache GET on `/job/<slug>`, `/job/api/jobs`, `/job/api/stats`; bypass `/job/out/*`, `/job/health*`, `/job/api/submit*` and the admin path; never cache `Set-Cookie` responses
- [ ] A skip rule for `/job/health*` before any Bot Fight Mode or security level change, so deploy health checks never see a challenge page
- [ ] Django reads `CF-Connecting-IP` only when the peer is inside Cloudflare's published ranges
- [ ] SSL mode Full (strict); the origin certificate must renew on its own (see the certificate issue)
- [ ] Put the admin path behind Cloudflare Access
- [ ] Switch apex and `www` to proxied after a staged test, with the rollback written down

## Acceptance criteria
- Health checks, redirects and counters all still behave; origin load drops on a digest spike

## References
System Design v2.1 sections 6 and 9, Infrastructure design v1.4 section 5.5

# [GR07] DNSSEC: staged enablement
milestone: Phase 5: Growth
labels: type: task, area: infra, area: security, needs: maintainer, priority: low
blocked_by: S21

## Context
DNSSEC was off at the old host, so nothing regresses by waiting. A wrong DS record can make validating resolvers reject the whole domain, and mail with it. Enable only when the zone is stable and mail is proven.

## Tasks
- [ ] Confirm the diff is clean and mail has been stable for weeks
- [ ] Enable DNSSEC in Cloudflare, then add the DS record at NameSilo
- [ ] Check validation on a public checker immediately and test mail both ways
- [ ] Write the rollback (remove the DS record first) and keep it to hand
- [ ] Leave multi-provider DNS and multi-signer DNSSEC off

## Acceptance criteria
- Public validators show a valid chain and mail still flows

## References
Infrastructure design v1.4 section 5.7

# [GR08] CAA records and SSH key-only login
milestone: Phase 5: Growth
labels: type: task, area: infra, area: security, needs: maintainer, priority: low

## Context
Two small hardening steps for after a stable period: restrict who may issue certificates and stop accepting passwords over SSH.

## Tasks
- [ ] Add CAA records restricting issuance to Let's Encrypt (and Cloudflare's CAs if proxied)
- [ ] Verify certificate renewal still works afterwards
- [ ] Move SSH to key authentication and ask the host to disable password login (a non-standard port is already in use)
- [ ] Confirm the deploy key still works under the new settings

## Acceptance criteria
- Only authorised issuers can obtain certificates; password SSH login is refused

## References
Task Plan v3.1 housekeeping

# [GR09] DMARC reporting mailbox and SPF review after SES is live
milestone: Phase 5: Growth
labels: type: task, area: email, needs: maintainer, priority: low
blocked_by: S05

## Context
DMARC aggregate and forensic reports go to a Truehost mailbox, and the apex SPF has no Google include and ends in `-all`, so Google mail passes DMARC through DKIM alone. These were left alone during the migration so differences could be attributed.

## Tasks
- [ ] Move `rua` and `ruf` to a mailbox that is actually read (or a DMARC report service)
- [ ] Review the SPF record: include Google and SES as needed while keeping it under 10 DNS lookups
- [ ] Read a week of reports and confirm all legitimate sources align
- [ ] Consider tightening DMARC policy once reports are clean

## Acceptance criteria
- Reports arrive somewhere monitored; SPF includes every legitimate sender

## References
Infrastructure design v1.4 section 5.6

# [GR10] Recurring operations: restore tests, key rotation and dependency updates
milestone: Phase 5: Growth
labels: type: chore, area: infra, area: security, needs: maintainer, priority: medium

## Context
Several controls decay if nobody revisits them. Put them on a calendar now so they do not depend on memory.

## Tasks
- [ ] Quarterly: full restore test from R2 with the offline key; record elapsed time
- [ ] Yearly: rotate the deploy key and the bundle HMAC key (and after any suspected exposure)
- [ ] Before 15 Nov 2027: rotate the R2 access token, test decrypt afterwards
- [ ] Monthly: dependency updates with the full gate and `pip-audit`
- [ ] Quarterly: review exit triggers, SLO numbers and the error budget
- [ ] Yearly: review the DMARC, SPF and certificate setup
- [ ] Create calendar entries or recurring issues for each

## Acceptance criteria
- Each item has an owner and a date in a shared calendar

## References
System Design v2.1 sections 6, 8 and 10, Task Plan v3.1 dates to keep

# [GR11] Host exit plan: migrate to a small VPS if the triggers fire
milestone: Phase 5: Growth
labels: type: task, area: infra, priority: low

## Context
The exit triggers are defined in advance so moving is a plan, not an emergency: any LVE limit above 70% p95 for 3 days, 3 or more host-caused 503s in 7 days, host-caused SLO misses two months running, or sync and backup runs regularly exceeding their window. The application is host-independent (env files, MySQL, cron, Passenger or gunicorn).

## Tasks
- [ ] Write the migration plan: new host, restore per runbook 8, redeploy from git, restore env files, repoint A records (no nameserver change), re-register the app, re-issue certificates, verify mail routing
- [ ] Choose a provider shortlist and rough monthly cost
- [ ] Rehearse the restore on a throwaway VPS once
- [ ] Record the decision rule so a trigger leads to action

## Acceptance criteria
- A tested plan exists and could be executed in the recorded recovery time

## References
System Design v2.1 section 9 (Exit triggers), runbook 10

# [MO01] Featured listings with manual invoicing
milestone: Phase 6: Monetisation
labels: type: feature, area: backend, area: frontend, priority: low
blocked_by: LN04

## Context
The schema already has `is_featured` and `featured_until`. Featured slots are invoiced by hand until traffic justifies payment integration.

## Tasks
- [ ] Admin action to feature a job until a date and an automatic un-feature when it passes
- [ ] Featured styling on the card and priority placement, clearly labelled
- [ ] A "learn about featuring" page with prices and what is included
- [ ] An invoice record kept outside the application (a simple register)
- [ ] Tests for expiry of featuring

## Acceptance criteria
- A featured job shows labelled prominence and returns to normal on its end date

## References
PRD v4.1 section 11

# [MO02] Payment integration for featured slots
milestone: Phase 6: Monetisation
labels: type: feature, area: backend, area: security, priority: low
blocked_by: MO01

## Context
Payment processing is a non-goal at launch and is added only after sustained traffic. M-Pesa and card payments in Kenya need a provider decision and card data must never touch the application.

## Tasks
- [ ] Choose a provider supporting M-Pesa and cards; use hosted checkout so no card data reaches the server
- [ ] Webhook with signature verification and idempotency
- [ ] Tie payments to a featured slot and receipts to the employer's email
- [ ] Refund and failure handling
- [ ] Review tax and data-protection obligations

## Acceptance criteria
- A paid slot becomes featured automatically; webhooks are verified and idempotent

## References
PRD v4.1 sections 3 and 14 (Phase 6)

# [MO03] Employer portal
milestone: Phase 6: Monetisation
labels: type: feature, area: backend, area: frontend, priority: low
blocked_by: MO02

## Context
Employers currently interact by email. A portal lets them manage listings, see views and clicks, and buy featuring. It introduces accounts, which the launch product deliberately avoids.

## Tasks
- [ ] Decide authentication (email link or passwordless) and the data-protection impact
- [ ] Employer dashboard: their jobs, status, views and apply clicks
- [ ] Edit and close their own listings; renew or feature
- [ ] Separate permissions from the staff admin
- [ ] Rate limits and abuse protection

## Acceptance criteria
- An employer can only see and change their own listings

## References
PRD v4.1 section 14 (Phase 6)

# [MO04] Employer affiliate on the call-to-action
milestone: Phase 6: Monetisation
labels: type: task, area: frontend, priority: low
blocked_by: LN04

## Context
The Remote.com employer affiliate can sit beside the "Post a Job" call-to-action as a secondary revenue source. It must be disclosed and must not push employers away from the free submission.

## Tasks
- [ ] Confirm the affiliate terms and that the placement is allowed
- [ ] Add a clearly labelled affiliate link in the employer section
- [ ] Track clicks with the cookieless counters, not a third-party tracker
- [ ] Review revenue after 90 days and decide whether to keep it

## Acceptance criteria
- Disclosure is visible and the free submission path remains the primary action

## References
PRD v4.1 section 11
