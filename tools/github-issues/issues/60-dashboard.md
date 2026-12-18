# [DASH00] Admin dashboard epic: needs attention first, then health, audience, campaigns
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: backend, priority: medium
blocked_by: DASH01, DASH02, DASH03, DASH04, DASH05, DASH06, DASH07, DASH08, DASH09, DASH10, DASH11, DASH12, DASH13, DASH14, DASH15, DASH16, DASH17, DASH18, DASH19, DASH20, DASH21

## Context
The first page of the Django admin becomes a role-aware dashboard that answers "what needs me today?" before "how are we doing?". It serves four roles: the owner, job moderators, a campaign or partnership manager, and read-only community leadership. Interactive charts, mobile and desktop equally, instant alerts for critical items only, and a printable leadership summary. The full design is in `docs/admin-dashboard-design.md`. This epic holds the scope and order of work; the "Blocked by" list links every child and doubles as the progress tracker (the blocked label is expected until the last child closes).

## Scope
- One admin site, one login, one TOTP, with panels shown per role
- Panels in priority order: Needs attention, System health, Audience and apply click-through, Campaigns and partners, then Job quality, Revenue, Telegram and community numbers, Targets and a Security log
- A single attention engine that drives both the dashboard tiles and the instant alerts
- Interactive charts from one vendored, pinned library, with a CSP change scoped to dashboard pages only and a table fallback for every chart
- Time presets (today, 7, 30, 90 days) compared with the previous period; daily detail for 180 days, monthly totals kept for good
- Out of scope: custom date ranges, general CSV export, daily or weekly summary messages, any personal data

## Tasks
- [ ] Phase L: record the decisions (DASH01), build the framework and roles (DASH02), the chart library and CSP (DASH03), `CommandRun` (DASH04), the attention engine (DASH05) and the foundation security tests (DASH19)
- [ ] Phase 1: critical alert delivery (DASH06), the Needs attention panel (DASH07), the System health panel (DASH08), moderation and ops actions (DASH09), then the performance check (DASH20) and the mobile and accessibility pass (DASH21)
- [ ] Phase 5: history rollups (DASH11), then Audience (DASH10), Job quality (DASH12), the metrics framework (DASH13) and collectors (DASH14), Revenue (DASH15), Campaigns panel (DASH16), Targets (DASH17) and the leadership summary with its print page (DASH18)

## Acceptance criteria
- Every child issue is closed
- Each role sees exactly the panels in the role matrix and nothing else
- A critical condition shows on the dashboard and alerts once, from the same check

## References
docs/admin-dashboard-design.md, PRD v4.1 section 13, System Design v2.1 section 10

# [DASH01] Dashboard design decisions recorded
milestone: Phase L: Local build
labels: type: decision, area: dashboard, area: docs
state: closed

## Context
The design was settled through five rounds of questions before any code. The decisions are recorded here so the issues that follow can be read without the conversation.

## Delivered
- Users: owner (super admin), job moderators, campaign or partnership manager, community leadership (read-only)
- Panel priority: Needs attention, System health, Audience and apply click-through, Campaigns and partners; with Job quality, Revenue, Telegram and community numbers, Targets and Security below them
- Charts: interactive, one vendored pinned library, CSP change scoped to dashboard pages, table fallback for every chart
- Time ranges: today, 7, 30 and 90 days, each compared with the previous period (recommended, custom picker deferred)
- History: daily detail 180 days (a 90-day chart plus its comparison needs 180), monthly totals kept for good, run history 90 days
- Overdue: 48 hours for every review queue, tunable later
- Revenue: invoice register tied to agreements plus manual monthly affiliate entry (recommended)
- Outside numbers: manual monthly entry, sub-site feeds, events platform (unverified), Telegram daily member count, Substack (posts via RSS, subscribers by hand)
- Alerts: instant, critical only. Critical means: site down or deploy rolled back; backup missed or certificate under 7 days; source stale, anomaly held, or digest not posted by 09:15; dead email rows or a submission waiting over 48 hours
- Inline actions: approve or reject jobs, accept or re-run a held sync, resend dead emails, pause or extend a campaign
- Leadership view: audience trends, campaign and revenue totals, job quality and source health summary, queue sizes only
- Sharing: printable summary page (save as PDF). Devices: phone and desktop equally
- Full write-up: `docs/admin-dashboard-design.md`

## References
docs/admin-dashboard-design.md

# [DASH02] Dashboard foundation: app, panel registry, role-aware layout and responsive shell
milestone: Phase L: Local build
labels: type: feature, area: dashboard, area: backend, area: frontend, area: a11y, priority: high
blocked_by: L13A, L13C

## Context
Every panel built later plugs into one framework, so the framework must be right first: who sees what, how panels are cached, how they look on a phone, and how a panel is added without touching the framework. It reuses the existing admin site, secret path, TOTP and login rate limit, so there is no second login to secure.

## Tasks
- [ ] New app `apps/dashboard/` and replace the admin index with the dashboard view
- [ ] Panel registry: a panel declares a key, title, allowed roles, `compute(range)` (returns plain data) and a template; the view composes the panels the user's role allows
- [ ] Create the groups with a data migration: Owner (superuser), Moderator, Campaign manager, Leadership; map panels to roles per the matrix in the design document
- [ ] Time range presets (today, 7, 30, 90 days) with automatic comparison to the previous period of the same length, in East Africa Time
- [ ] Cache each panel per role and range for 60 to 120 seconds; the cache key includes the role so one role's data can never be served to another
- [ ] Every panel shows an "as of" time and a refresh control; no auto-refresh by default
- [ ] Mobile-first layout: single column below tablet width, cards, tap-friendly controls, tables that collapse to lists; consistent loading, empty and error states per panel
- [ ] A separate read-only leadership summary route (`.../summary/`) behind login and TOTP, empty until DASH18
- [ ] One failing panel never breaks the page (it shows its own error state)
- [ ] Tests: role visibility matrix, cache isolation between roles, one panel raising an error

## Acceptance criteria
- A user sees only the panels their role allows, and the matrix is a test
- Adding a new panel needs one class and one template
- The page works at 360 px width

## Approach
Keep it plain Django: class-based view, templates and a small stylesheet, no front-end framework. Start with two stub panels to prove the registry, roles and caching, then let DASH07 and DASH08 replace them. Put the role-to-panel table in one place and test it directly, because it is the security boundary for everything that follows.

## References
docs/admin-dashboard-design.md sections 3 to 5

# [DASH03] Charts: vendored library, scoped CSP and table fallbacks
milestone: Phase L: Local build
labels: type: task, area: dashboard, area: frontend, area: security, area: a11y, priority: medium
blocked_by: DASH02

## Context
Interactive charts need JavaScript, and the site's strict CSP blocks it. Loosening that policy site-wide would weaken the public pages for the sake of an admin screen. The plan is one pinned library served from our own static files, and a CSP change that applies to dashboard responses only.

## Tasks
- [ ] Confirm where the CSP for `/job/*` is set (Apache headers generated by the frontend scripts, or Django) because the scoped change depends on it
- [ ] Choose the library (Chart.js is the likely pick: MIT licence, bar, line and doughnut, touch support) and check its licence and size when vendoring
- [ ] Vendor one pinned version into the app's static files with its licence and a recorded SHA-256; no CDN, no runtime download
- [ ] Add the file to `collectstatic` and serve it from `/job/static/` through Apache
- [ ] Dashboard responses only: a CSP allowing same-origin scripts and no inline code; the public job pages keep their current policy (test both)
- [ ] Pass chart data with `json_script` (data, not code) and read it from one static `dashboard.js`; no inline `<script>`
- [ ] A small chart helper: line, bar and doughnut with comparison series, consistent colours, light and dark mode
- [ ] Every chart has a table version of the same data (accessible, printable, works without JavaScript) and an `aria-label` summarising the trend
- [ ] Tests: the CSP header on a dashboard response and its absence on a public page; the page renders its tables with JavaScript disabled

## Acceptance criteria
- Charts render and respond to touch on a phone and to the mouse on desktop
- No inline script exists on any dashboard page, and the public CSP is unchanged

## Approach
Do the CSP discovery first, because it can change the plan (for example if Apache sets one header for the whole site). Write the chart helper against the table markup, so the table is always the source of truth and the chart is a progressive enhancement. Keep the vendored file out of linters and formatters, and record the update procedure in the README.

## References
docs/admin-dashboard-design.md section 5, System Design v2.1 section 8

# [DASH04] CommandRun: store the history of every cron command
milestone: Phase L: Local build
labels: type: feature, area: dashboard, area: backend, area: monitoring, priority: high
blocked_by: L04X

## Context
`MonitoredCommand` pings a dead-man check and writes one log line, but nothing in the database records that a command ran. The dashboard cannot show "last run, outcome, age" for each cron job without that history. External heartbeats still detect a cron that never ran; this table is for display and trends.

## Tasks
- [ ] `CommandRun` model: command, run id, started and finished times, outcome (`success`, `failed`, `skipped_locked`), duration, counts as JSON, error text; index on `(command, started_at)`
- [ ] Write the row from `MonitoredCommand` at start and update it at the end; a failure to write must never break the command or change its exit code
- [ ] Mark a run that started but never finished (the process died) as `failed` after a timeout, so it cannot look healthy
- [ ] Retention: delete rows older than 90 days in `purge_old`
- [ ] Hand-reviewed expand-only migration that passes `scripts/check_migrations.py`
- [ ] Tests on MySQL: success, failure, skipped because locked, database error while writing the row

## Acceptance criteria
- Every command run leaves exactly one row, and a command still exits correctly if the row cannot be written
- The dashboard can ask for the last outcome of any command with one indexed query

## Approach
Keep the write best-effort: wrap it in a try block that logs and carries on. Store counts as a small JSON object defined by each command (`fetched`, `accepted`, and so on), so the table needs no change when a command adds a number. The structured log line stays as it is.

## References
docs/admin-dashboard-design.md section 5, System Design v2.1 section 10 (Logs)

# [DASH05] Attention engine: one registry of checks for tiles and alerts
milestone: Phase L: Local build
labels: type: feature, area: dashboard, area: backend, area: monitoring, priority: high
blocked_by: DASH04, L08D, L14C, L08C

## Context
The dashboard's "Needs attention" tiles and the instant alerts must never disagree, so both come from one registry of checks. Each check returns zero or more attention items; the engine records them as `AlertEvent` rows, resolves them when the condition clears, and signals when a new critical item opens. The in-app engine cannot see its own outage, so site-down detection stays with the off-host monitors.

## Tasks
- [ ] `AlertEvent` model: key (unique per condition and subject), severity (`critical`, `warning`, `info`), title, detail, link to the fix, runbook reference, first seen, last seen, resolved at, times alerted
- [ ] Check registry: a function decorator, so a check is one small function returning items
- [ ] Checks for the agreed critical set: a source past its freshness limit; an anomaly held on a sync run; today's digest not posted by 09:15 EAT; dead outbox rows; an employer submission waiting over 48 hours
- [ ] Checks for warnings that only show on the dashboard: pending jobs over 48 hours, the weekly Uncategorised list, a skipped fetch budget, disk or inode use above 80%
- [ ] `check_attention` command every 10 minutes on `MonitoredCommand`: run the checks, open new items, refresh `last_seen`, resolve cleared items
- [ ] The 09:15 EAT digest check as its own scheduled run, because the 25-hour dead-man window cannot detect a late digest
- [ ] Overdue threshold (48 hours) and re-alert interval (6 hours) as settings
- [ ] Items carry the role that should see them, so the panel can filter moderators and campaign managers to their own queues
- [ ] Tests: opening, deduplicating, resolving and re-opening an item; each check against a forced failure

## Acceptance criteria
- A forced stale source shows as one open critical item, and clearing the cause resolves it
- Running the engine twice never creates a duplicate item
- A check that raises an exception is reported as its own warning and does not stop the other checks

## Approach
Make each check a pure function of the database so it is trivial to test with fixtures. Dedupe on a stable key (`source_stale:remotive`, not a timestamp). Keep delivery out of this issue: the engine only sets a flag when a critical item is new or due for a re-alert, and DASH06 sends it. Add the new commands to the schedule table and the dead-man checks list.

## References
docs/admin-dashboard-design.md sections 5 and 6, System Design v2.1 sections 10 and 11

# [DASH06] Critical alert delivery: Telegram with email fallback and the 09:15 digest check
milestone: Phase 1: First deploy to staging
labels: type: feature, area: dashboard, area: monitoring, area: notifications, priority: high
blocked_by: DASH05, S13, S11

## Context
Only critical conditions alert instantly (no daily or weekly summary messages). The four agreed classes are: site down or a deploy rolled back; backup missed or certificate under 7 days; source stale, anomaly held or digest not posted by 09:15; dead email rows or a submission waiting over 48 hours. Some come from outside the app, so this issue connects all of them to one delivery route.

## Tasks
- [ ] Deliver newly opened or re-alert-due critical `AlertEvent` rows to the alert Telegram chat, falling back to email when Telegram fails
- [ ] Message format: component, symptom, how long, a link to the fix and the runbook section; never include secrets or personal data
- [ ] Re-alert every 6 hours while a critical item stays open; send a short "resolved" message when it clears
- [ ] Never send the same alert twice because of a double run (idempotent through `times_alerted` and the unique key)
- [ ] Connect the external classes: the deploy workflow and the off-host monitors already alert through the same chat (S13); make their messages use the same format and link to the same runbooks
- [ ] `record_backup_status` called by the upload script and a `check_certificate` command, so the backup and certificate classes also exist in-app and double-check the external monitors
- [ ] A weekly `send test alert` action in the admin for the owner, to prove the route still works
- [ ] Drill each class once on staging and record the time to alert

## Acceptance criteria
- Each of the four classes produced an alert during a drill, with the runbook link
- A Telegram outage still delivers by email

## Approach
Reuse the Telegram client and the outbox from the notifications work rather than a new sender. Keep the alert chat separate from the public community chat. Treat the external monitors as the primary signal for "site down" and "backup missed" and the in-app records as a second opinion, so a failure of either is caught.

## References
docs/admin-dashboard-design.md section 6, Task Plan v3.1 S5, runbooks 3, 5, 6 and 7

# [DASH07] Needs attention panel
milestone: Phase 1: First deploy to staging
labels: type: feature, area: dashboard, area: frontend, area: a11y, priority: high
blocked_by: DASH02, DASH05

## Context
This is the top panel and the reason the dashboard exists. It lists what needs a person, most urgent first, and every row links to the place where it is fixed. Each role sees only its own items: moderators their review queues, the campaign manager the campaign items, the owner everything.

## Tasks
- [ ] Group by severity (critical, warning, info) with a count badge per group; critical stays pinned at the top
- [ ] Each row: what, how long it has waited, an "overdue" marker past 48 hours, and a link to the filtered admin list, the inline action, or the runbook
- [ ] Items: pending jobs, submissions, dead outbox rows, held anomalies, Uncategorised titles, stale sources, missed digest, broken promo links, agreements ending within 14 days, certificate or backup problems
- [ ] Filter by the viewer's role (moderators never see system items; the campaign manager sees only campaign items)
- [ ] A calm all-clear state when nothing needs attention
- [ ] The meaning is carried by text and icons, never by colour alone
- [ ] Works at 360 px: rows collapse to stacked cards with large tap targets
- [ ] Tests: role filtering, ordering, overdue marker at 47 and 49 hours, the all-clear state

## Acceptance criteria
- A forced failure appears here within the check interval, with a working link to its fix
- A moderator sees review queues only

## Approach
Read the `AlertEvent` rows directly, so the panel needs no logic of its own beyond grouping and role filtering. Build the row template once and reuse it in the leadership summary (counts only, no contents). The inline buttons arrive in DASH09; until then the rows link to the existing admin lists.

## References
docs/admin-dashboard-design.md section 4 (panel 1)

# [DASH08] System health panel
milestone: Phase 1: First deploy to staging
labels: type: feature, area: dashboard, area: monitoring, area: backend, priority: high
blocked_by: DASH02, DASH04, L11C

## Context
Where "Needs attention" says something is wrong, this panel says how healthy everything is, so a slow decline is visible before it becomes an alert. It reads sources, run history, the outbox and a few host numbers. It is for the owner only.

## Tasks
- [ ] Sources: last complete run, status, freshness against the limit, requests used against today's fetch budget, last anomaly
- [ ] Cron commands: last outcome and age from `CommandRun`, with a stale marker past each command's expected window
- [ ] Outbox: pending, failed and dead counts and the age of the oldest pending message
- [ ] Host: disk and inode use, database size, current release and when it was deployed
- [ ] Backups: time and size of the latest backup (recorded by `record_backup_status`) against the 26-hour and 50%-of-median rules
- [ ] Certificate: expiry date (recorded by `check_certificate`) with the 21 and 7 day thresholds
- [ ] A line chart of run duration or accepted counts per source over the selected range
- [ ] Clear "not recorded yet" states rather than blanks or false greens
- [ ] Tests: each section with healthy, stale and missing data

## Acceptance criteria
- Every number matches its source table and shows when it was last recorded
- Missing data is shown as unknown, never as healthy

## Approach
Treat unknown as a state of its own, because a green tile with no data behind it is the worst failure a health page can have. Reuse the same queries as `/job/health/freshness` through shared functions so the two cannot drift. Do not duplicate the off-host monitors; link to them for uptime.

## References
docs/admin-dashboard-design.md section 4 (panel 2), System Design v2.1 section 10

# [DASH09] Inline actions: moderation and operations from the dashboard
milestone: Phase 1: First deploy to staging
labels: type: feature, area: dashboard, area: backend, area: security, priority: medium
blocked_by: DASH07, L13B

## Context
Moderation should take minutes, so common actions work directly from the Needs attention rows instead of a trip through the admin lists. Each action changes data, so each needs the same care as any public write path: CSRF protection, a role check on the server, idempotency and a trace of who did it.

## Tasks
- [ ] Approve or reject a pending job inline (moderators and owner); rejecting asks for a reason
- [ ] Accept or re-run a held sync run (owner only), recording who accepted
- [ ] Resend a dead email (moderators and owner)
- [ ] Every action is a `POST` with CSRF, checks the permission for the user's role on the server (not just in the template), and returns the refreshed row
- [ ] An accessible confirmation step (focus managed, escape to cancel) for approve, reject, accept and resend
- [ ] Idempotent: repeating a request or a double click never double-sends an email or approves twice
- [ ] Every action is written to the admin's change history, with the actor and the time
- [ ] Failure states: expired session, permission denied, item already handled, with clear messages
- [ ] Tests: each action by an allowed and a forbidden role, repeated requests, and a request with no CSRF token

## Acceptance criteria
- A moderator can clear a queue entirely from the dashboard on a phone
- A forbidden role gets a 403 even when it crafts the request by hand

## Approach
Implement each action as a small service function that the existing admin list actions also call, so the dashboard buttons and the admin pages can never behave differently. The button is progressive: a normal form post that works without JavaScript, enhanced to update the row in place. Campaign actions are a separate issue because they depend on the campaign admin.

## References
docs/admin-dashboard-design.md sections 3 and 5 (Actions), Task Plan v3.1 L13

# [DASH10] Audience panel: views, apply click-through and the 15% target
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: frontend, area: data, priority: medium
blocked_by: DASH03, DASH11, L12C

## Context
The board exists to send people to the original application, so the number that matters most is the share of job page views that become apply clicks, against the PRD target of 15%. This panel shows it, and shows where it moves.

## Tasks
- [ ] Views, apply clicks and click-through for today, 7, 30 and 90 days, each compared with the previous period (percentage change shown)
- [ ] Interactive line chart over the selected range and a table of the same data
- [ ] Breakdown by track, role type and source, with the current target line
- [ ] Clicks arriving from the Telegram digest as one aggregate number (needs a source dimension on the counters, see the approach)
- [ ] Top jobs by apply clicks for the period, with titles only and no visitor data
- [ ] A clear note that GA under-counts and these internal counters are the reliable measure, and that clicks are exact while views depend on caching
- [ ] Tests with known counter values so a wrong query fails

## Acceptance criteria
- Every number equals the sum of the stored daily counters for the range
- The previous-period comparison is correct at month and year boundaries

## Approach
The digest source number needs the counter to know the link came from Telegram. Add a small `source` dimension to the daily counter (`direct` or `telegram`, nothing finer) in an expand-only migration, set from the `?src=tg` link parameter, with no per-visitor data stored. Build the panel from the monthly aggregates for long ranges and the daily table for short ones, so the query stays cheap.

## References
PRD v4.1 sections 10 and 13, docs/admin-dashboard-design.md section 4 (panel 3)

# [DASH11] History and rollups: 180 days daily, monthly totals for good
milestone: Phase 5: Growth
labels: type: task, area: dashboard, area: backend, area: data, area: privacy, priority: medium
blocked_by: L14B

## Context
A 90-day chart compared with the previous 90 days needs 180 days of daily data, and long-term trends need monthly totals that survive when old jobs are purged. `MonthlyRollup` is per job, so once a job's tombstone is deleted its history would disappear and long-term totals would quietly shrink. The retention rule needs to be explicit in code.

## Tasks
- [ ] Keep daily counters for 180 days (instead of folding earlier) and delete older rows in `purge_old`
- [ ] Extend `rollup_stats` to write monthly aggregates by track and by source (views, apply clicks, and for campaigns the promo clicks and impressions) that do not depend on job rows
- [ ] A one-off backfill from the existing per-job monthly rows so history does not start empty
- [ ] Keep the per-job monthly rows only as long as the job's tombstone (12 months)
- [ ] Idempotent: running a rollup twice for a month gives the same totals
- [ ] Tests at the 180-day and month boundaries, and "delete a job, the monthly aggregate stays"

## Acceptance criteria
- The long-term monthly totals are identical before and after a job is purged
- Daily rows older than 180 days are gone and none newer are

## Approach
Write the aggregate rows with an upsert keyed by month, dimension and key, so a re-run overwrites with the same number rather than adding. Do the backfill as a management command with a dry-run flag, and compare its totals against the per-job rows before enabling the purge.

## References
docs/admin-dashboard-design.md section 7, PRD v4.1 sections 9 and 10

# [DASH12] Job quality panel
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: data, area: frontend, priority: medium
blocked_by: DASH03, L08B

## Context
The trust layer is only as good as the rules behind it. These numbers tell you when the classifier or the eligibility rules are drifting, long before a reader notices a wrong label. Moderators see this panel too, because it points at the titles they review.

## Tasks
- [ ] Share of open jobs by eligibility label, with the Unclear share highlighted (too high means the rules are too cautious)
- [ ] Uncategorised rate and the weekly list of unrecognised titles with the rule that fired
- [ ] Top repeated Uncategorised titles, as candidates for a new rule (each links to the documented way of fixing it: a rule plus a golden test)
- [ ] Duplicates: cross-source attachments versus ambiguous matches held for review
- [ ] Rejected records per source and their reasons, with a trend
- [ ] Jobs that expired and then reappeared (a sign of false expiry)
- [ ] Classifier accuracy on the golden set from the last test run, shown as a stored number
- [ ] Charts over the selected range plus tables, with tests against known fixtures

## Acceptance criteria
- Each figure can be reproduced by a documented query
- A forced false expiry appears in the reappeared count

## Approach
Store the reason on each rejected record and the matched rule on each classification (already recorded) so these panels are queries, not new tracking. Keep titles as the only job content shown, never descriptions.

## References
PRD v4.1 sections 5, 6 and 13, docs/admin-dashboard-design.md section 4 (panel 5)

# [DASH13] Metrics framework: MetricDefinition, MetricSnapshot and manual entry
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: backend, area: data, priority: medium
blocked_by: DASH02

## Context
Several numbers come from outside the app: Telegram members, community members, events, sub-site activity and the Substack newsletter. Some will be collected automatically and some typed in monthly. One generic structure means a new source never needs a new table or a new chart.

## Tasks
- [ ] `MetricDefinition`: key, label, unit, how it arrives (`manual` or `collector`), expected cadence, group (Telegram, community, newsletter), visibility by role
- [ ] `MetricSnapshot`: definition, date, value, source (`manual` or the collector name), note, entered by; unique per definition and date
- [ ] Admin form for monthly manual entry that lists the metrics due this month and flags the ones missing
- [ ] A "missing entry" item in the Needs attention panel when a manual metric is a week overdue
- [ ] A reusable chart and panel component for any metric group
- [ ] Seed the definitions: Telegram members, community members, events held, newsletter subscribers, newsletter posts, plus placeholders for sub-site numbers
- [ ] Expand-only migrations and tests: duplicate date, edit history, missing entry reminder

## Acceptance criteria
- A new metric needs one definition row and appears on the dashboard with no code change
- Manual entries are attributed and editable with a trace

## Approach
Store values as decimals with a unit label, not per-metric columns. Keep the entry form short, because manual data entry only survives if it takes a minute.

## References
docs/admin-dashboard-design.md sections 4 and 5

# [DASH14] Collectors for Telegram, newsletter, events and sub-site numbers
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: backend, area: notifications, status: needs-input, needs: maintainer, priority: low
blocked_by: DASH13, TG01

## Context
Where a number can be collected automatically it should be, so the dashboard stays current without anyone remembering. What each source can provide needs checking, and some of it is unverified.

## Tasks
- [ ] Telegram: a daily `collect_telegram_stats` that stores the channel's member count through the Bot API; the digest posting history already lives in `Notification`. Per-post reach is not available through the Bot API, so do not promise it
- [ ] Newsletter (Substack): read post count and the date of the last post from the publication's public RSS feed. Subscribers stay a manual monthly entry unless an official source is found (verify first, avoid unofficial endpoints)
- [ ] Events platform: check whether the backend can read events or counts from it (the same question as the sub-site feeds issue); if not, events are a manual monthly entry
- [ ] Sub-site numbers: add an optional `metrics` block to the promo feed format, or a small separate metrics feed, once the sites can publish it
- [ ] Each collector on `MonitoredCommand` with a heartbeat window and a failure that never overwrites a good value
- [ ] Record what each source can and cannot provide in the design document
- [ ] Tests from fixtures with no network

## Acceptance criteria
- Each automatic metric updates on schedule and shows its last update time
- A failing collector leaves the previous value in place and raises a warning

## Approach
Do Telegram first, because the bot token and the chat already exist for the digest. Treat every other source as manual until its automatic route is verified, and only automate what is worth the upkeep after a month of real use.

## References
docs/admin-dashboard-design.md section 10, CAMP12

# [DASH15] Revenue panel: agreements, invoices and manual affiliate entry
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: backend, area: data, priority: medium
blocked_by: DASH13, CAMP02

## Context
Money arrives in three ways: partner fees, featured listings invoiced by hand, and the Remotive affiliate, which is paid outside the system and so cannot be seen by the application. The panel brings them together without pretending to know what it cannot.

## Tasks
- [ ] `RevenueEntry`: month, source (`affiliate`, `featured`, `other`), amount, currency, note, entered by; for manual entry
- [ ] Partner fees and invoice status read automatically from `Agreement`
- [ ] Totals by month and by currency, with invoiced, paid and outstanding separated
- [ ] No currency conversion unless the owner enters a rate; show each currency on its own
- [ ] Affiliate: show monthly apply clicks to Remotive beside the entered income, as context
- [ ] A reminder in Needs attention when the monthly affiliate entry is missing
- [ ] Role visibility: owner sees everything, the campaign manager sees agreement fees and invoices only, leadership sees totals
- [ ] Tests: totals, currencies kept separate, role visibility

## Acceptance criteria
- Revenue totals equal the sum of entries and agreement amounts, per currency
- The campaign manager cannot see affiliate income

## Approach
Keep it deliberately plain: a table of entries and a bar chart per month. Conversion and forecasting can wait until there is enough income to justify them.

## References
PRD v4.1 sections 11 and 13, docs/admin-dashboard-design.md section 4 (panel 6)

# [DASH16] Campaigns panel with the guardrail chart and campaign actions
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: campaigns, area: backend, priority: medium
blocked_by: DASH07, DASH09, CAMP03, CAMP05, CAMP06

## Context
The campaign manager's home. It shows how each agreement is performing, what is about to end, and, most importantly for the board, whether the cards are hurting apply click-through.

## Tasks
- [ ] Active agreements with clicks (exact), views (approximate and labelled as such) and click-through
- [ ] Renewals due within 14 days and agreements that ended recently
- [ ] The guardrail chart: apply click-through with and without cards, per track, with the sample size and the agreed rollback threshold marked
- [ ] Inline actions for the campaign manager and owner: pause, resume and extend an agreement, each with confirmation, idempotency and an audit trace
- [ ] Link to each agreement's partner report
- [ ] The global kill switch shown clearly with its current state
- [ ] Tests: totals match the counters, actions permitted only for the right roles

## Acceptance criteria
- A pause hides the cards at once and is visible on the panel
- The guardrail chart marks small samples as inconclusive

## Approach
Reuse the action pattern from DASH09 and the report queries from CAMP07, so numbers on this panel and in a partner report can never differ.

## References
CAMP03, CAMP05, CAMP06, CAMP07, docs/admin-dashboard-design.md section 4 (panel 4)

# [DASH17] Targets: PRD success metrics as editable progress bars
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: backend, priority: low
blocked_by: DASH10

## Context
PRD section 13 sets 30-day and 90-day goals: listings, daily visitors, employer submissions, listing age, affiliate revenue, classifier accuracy and click-through. Goals that live only in a document are forgotten; shown beside the live numbers they steer the work.

## Tasks
- [ ] `DashboardTarget`: key, label, value, unit, horizon (30 or 90 days, ongoing), editable by the owner with the change recorded
- [ ] Seed from the PRD: 30+ then 80+ active listings, 50+ then 150+ daily visitors, 2+ then 10+ submissions, average listing age under 45 days, $50+ monthly affiliate revenue at 90 days, classifier accuracy above 95%, zero false expiries, apply click-through 15%
- [ ] A progress bar per target with the current value, the target and the trend, and a "how this is measured" note
- [ ] Mark a target as met only from recorded data, never by hand
- [ ] Tests: progress maths, edit history, a target with missing data shows unknown

## Acceptance criteria
- Every PRD metric has a target and a source for its current value
- Editing a target is recorded with who and when

## Approach
Read each current value from the panels' own queries through shared functions. Where a metric has no data source yet (for example daily unique visitors, which the board deliberately does not measure), show it as not measured rather than inventing a proxy.

## References
PRD v4.1 section 13, docs/admin-dashboard-design.md section 4 (panel 8)

# [DASH18] Leadership summary and the printable page
milestone: Phase 5: Growth
labels: type: feature, area: dashboard, area: frontend, area: privacy, area: a11y, priority: medium
blocked_by: DASH08, DASH10, DASH12, DASH15, DASH17

## Context
Community leadership gets a read-only page that tells the story without any operational detail: audience trends, campaign and revenue totals, job quality and source health in one line each, and queue sizes with no item contents. It can be printed or saved as a PDF to share in meetings.

## Tasks
- [ ] A separate summary route behind login and TOTP, for the Leadership role (and the owner)
- [ ] Audience trends, campaign and revenue totals, job quality summary and a source health summary (healthy, degraded, down counts), and queue sizes only
- [ ] Never show item contents, partner contact details, technical detail, secrets or any action control
- [ ] Targets as progress bars
- [ ] A print stylesheet: clean page, static charts and the tables, the date range and "as of" time stamped on it, no navigation
- [ ] Browser "Print, Save as PDF" is the sharing route; verify page breaks and that colour is not required to read it
- [ ] Mobile and desktop layouts, and tests that the page contains no field that leadership should not see

## Acceptance criteria
- A leadership user can open the page and print a clean one-to-two page PDF
- An automated test fails if contact details, queue contents or an action control appear on it

## Approach
Compose it from the same panel data functions with a summary mode that returns only the aggregate fields, so there is no second copy of the queries. Make the fields allowed on this page an explicit allow-list in code and test against it.

## References
docs/admin-dashboard-design.md sections 3 and 4

# [DASH19] Dashboard security and privacy tests: roles, CSP, actions and caching
milestone: Phase L: Local build
labels: type: task, area: dashboard, area: security, area: testing, area: privacy, priority: high
blocked_by: DASH02, DASH03

## Context
The dashboard concentrates sensitive information and adds state-changing buttons, so its access rules need tests that fail when a control is removed. These cover the framework; each panel issue adds its own cases to the same suite.

## Tasks
- [ ] Role matrix: every panel and every route against each of the four roles, including an anonymous user and a user without TOTP
- [ ] Leadership can never reach contact details, queue contents, raw payloads or an action endpoint, even by crafting the URL
- [ ] CSP: dashboard responses carry the scoped policy, public pages keep theirs, and no page has inline script
- [ ] CSRF: every action refuses a request without a valid token
- [ ] Caching: a response cached for one role is never served to another role or user
- [ ] Aggregates only: nothing on any panel contains an IP, a user agent or a visitor identifier
- [ ] Print page contains only allow-listed fields
- [ ] Audit: each action leaves a change-history entry with the actor
- [ ] Add each new panel's cases as the panels land

## Acceptance criteria
- Each bullet maps to a named test, and removing a control makes a test fail (spot check three)

## Approach
Generate the role matrix tests from the panel registry and the role table, so a new panel automatically gets a test that it is invisible to the roles that should not see it.

## References
docs/admin-dashboard-design.md sections 3, 5 and 6, System Design v2.1 section 12

# [DASH20] Dashboard performance budget on the shared host
milestone: Phase 1: First deploy to staging
labels: type: task, area: dashboard, area: infra, area: testing, priority: medium
blocked_by: DASH07, DASH08

## Context
The host is memory-pressured, and the dashboard runs aggregate queries that nobody waits on at the 09:00 digest spike but that could still hurt if written carelessly or opened by several people at once. Measure it before the heavier panels arrive.

## Tasks
- [ ] Query count and time for each panel, with indexes checked using `EXPLAIN` on MySQL
- [ ] Page response time with a warm and a cold cache, on staging with real data volumes
- [ ] cPanel Resource Usage readings while several people load the dashboard (CPU, memory, processes, IO)
- [ ] Decide whether heavy panels need precomputing with a short cron job, and add it if so
- [ ] Set a budget (for example under one second warm on the staging host) and add a test that fails on a query-count regression
- [ ] Confirm the dashboard never competes with the sync and notification commands for the shared lock

## Acceptance criteria
- Recorded numbers for each panel and a written budget that the tests enforce
- The dashboard stays under the exit-trigger thresholds when four users load it together

## Approach
Count queries in tests with Django's query assertion tools, so a new panel that adds an N+1 pattern fails immediately. Prefer one grouped query per panel over many small ones.

## References
System Design v2.1 section 9 (capacity and exit triggers)

# [DASH21] Mobile, accessibility and print QA pass
milestone: Phase 1: First deploy to staging
labels: type: task, area: dashboard, area: a11y, area: frontend, area: testing, priority: medium
blocked_by: DASH07, DASH08

## Context
The dashboard has to work equally well on a phone and a desktop, and on a phone it will often be opened in a hurry when something is wrong. This is the check that the first panels actually deliver that, before more are added on top.

## Tasks
- [ ] Test at 360, 390, 768 and 1280 px in light and dark mode
- [ ] Keyboard-only and screen-reader pass: panels, filters, confirmation dialogs, charts with their table fallbacks, live regions for refreshed rows
- [ ] Touch targets at least 44 px, no hover-only controls, charts usable by touch (tooltips on tap)
- [ ] Contrast of severity colours, with meaning also carried by text and icons
- [ ] Charts with JavaScript disabled fall back to tables
- [ ] Print preview of the summary shell
- [ ] Run an automated audit (axe or Lighthouse) and fix serious findings; record results in a comment
- [ ] Repeat the pass whenever a new panel lands

## Acceptance criteria
- No serious audit findings, and the Needs attention flow can be completed on a phone with one hand

## Approach
Test the real flows rather than screenshots: open the dashboard on a phone with a forced failure, find the item, take the action. Anything that takes more than a few taps is a design bug.

## References
docs/admin-dashboard-design.md sections 1 and 5
