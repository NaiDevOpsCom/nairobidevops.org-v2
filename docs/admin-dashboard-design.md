# Admin dashboard design v1.0

Nairobi DevOps Community · December 2026
Companions: `docs/ndc-job-prd.md`, `docs/system-design.md`, `docs/task-plan.md`, `tools/github-issues` (issues `DASH00` to `DASH21`)
Status: design agreed through five rounds of questions. Nothing built yet.

---

## 1. Purpose and principles

The dashboard is the first page of the existing Django admin. It answers "what needs me today?" before "how are we doing?". The maintainer has a full-time job, so a dashboard that shows many charts will go unread, while one that shows a few red tiles will be opened.

- **Action first, analytics second.** Needs attention, then health, then trends.
- **Every red tile links to its fix**: the filtered admin list, an inline action, or the runbook section.
- **Aggregates only.** It reads the cookieless counters and run tables. It never shows an IP, a user agent or a visitor identifier.
- **One source of truth for problems.** The same checks drive the dashboard tiles and the instant alerts, so they can never disagree.
- **Cheap on a shared host.** Every number comes from a small or indexed table and is cached for one to two minutes, or precomputed.
- **Not a replacement for outside monitoring.** If the app is down so is its dashboard, so the off-host monitors stay the truth for uptime.
- **Mobile and desktop equally.** Every panel works on a 360 px phone.

## 2. Decisions

| Topic | Decision |
|---|---|
| Users | Owner (super admin), job moderators, campaign or partnership manager, community leadership (read-only) |
| Panel priority | 1 Needs attention, 2 System health, 3 Audience and apply click-through, 4 Campaigns and partners |
| Extra things tracked | Job quality, revenue, Telegram channel, community numbers (including the Substack newsletter) |
| Charts | Interactive, using one vendored, pinned JavaScript library served from our own static files, with a CSP change scoped to dashboard pages only. Every chart has a data table fallback |
| Time ranges | Presets: today, 7, 30 and 90 days, each compared with the previous period of the same length. No custom picker at first |
| History | Daily detail for 180 days, then monthly totals kept for good. Run history (sync runs, notifications) stays 90 days |
| Overdue | A pending item shows as overdue after 48 hours (one setting, tunable per queue later) |
| Revenue | Invoice register tied to agreements (automatic totals), plus a manual monthly entry for affiliate income |
| Outside numbers | Manual monthly entry, sub-site feeds, the events platform (unverified), the Telegram bot's daily member count, Substack (posts from RSS, subscribers by hand) |
| Instant alerts | Critical only (section 6). No daily or weekly summary messages |
| Inline actions | Approve or reject jobs, accept or re-run a held sync, resend dead emails, pause or extend a campaign |
| Leadership view | Audience trends, campaign and revenue totals, job quality and source health summary, queue sizes only |
| Sharing | A printable summary page (save as PDF). No general CSV export (campaign reports keep their own CSV) |
| Devices | Phone and desktop equally |

## 3. Roles and what each sees

| Panel or page | Owner | Moderator | Campaign manager | Leadership |
|---|---|---|---|---|
| Needs attention | all items | review queues only | campaign items only | queue sizes only (on the summary page) |
| System health | yes | no | no | summary: sources OK or degraded |
| Audience | yes | no | own campaigns' clicks only | trends |
| Job quality | yes | yes | no | summary |
| Campaigns | yes | no | yes | totals |
| Revenue | yes | no | agreement fees and invoices only | totals |
| Telegram and community | yes | no | no | trends |
| Targets | yes (edit) | no | no | progress (read) |
| Inline actions | all | approve or reject jobs, resend dead emails | pause or extend campaigns | none |
| Security log | yes | no | no | no |

Accepting a held sync is owner-only. Leadership never sees item contents, partner contact details, technical detail or any action control. Every role needs TOTP. Panel data is cached per role, so a cached owner view can never be served to another role.

## 4. Panels

Order on the page follows the priority above, with the added areas below them.

1. **Needs attention.** Pending jobs and submissions (overdue after 48 hours), dead outbox rows, held anomaly runs, Uncategorised titles this week, source past its freshness limit, digest not posted, agreements ending within 14 days, broken promo links, certificate or backup problems.
2. **System health.** Per source: last complete run, freshness against its limit, fetch budget used today. Per cron command: last outcome and age. Outbox backlog, disk and inode use, database size, current release, last backup (time and size), certificate expiry date.
3. **Audience.** Views, apply clicks and click-through against the 15% target, by track and role, with comparison to the previous period. Clicks arriving from Telegram as one aggregate number.
4. **Campaigns.** Active agreements, clicks and approximate views, renewals due, and apply click-through with versus without cards (the guardrail). Pause and extend actions.
5. **Job quality.** Share with Unclear eligibility, Uncategorised rate and weekly list, duplicates attached versus held for review, rejected records per source, jobs that expired and later reappeared.
6. **Revenue.** Partner fees and invoice status (automatic), affiliate income (manual monthly), totals by month and currency. No currency conversion unless a rate is entered.
7. **Telegram and community.** Channel members (daily), digest posting history, events, members, sub-site activity, newsletter posts and subscribers.
8. **Targets.** PRD section 13 targets as progress bars, editable by the owner.
9. **Security.** Recent admin logins, failed logins and lockouts, recent admin changes (owner only).

## 5. Architecture

A new app `apps/dashboard/`. The existing admin site, secret path, TOTP and login rate limit are reused. The dashboard replaces the admin index and a read-only summary page is added.

**Panel registry.** A panel is a small class with a key, title, the roles that may see it, a `compute(range)` function that returns plain data, and a template. The dashboard view composes the panels the user's role allows. Adding a panel never changes the framework.

**Models**

| Model | Purpose |
|---|---|
| `CommandRun` | One row per cron command run: command, run id, outcome, duration, counts. 90 days. Written by `MonitoredCommand` and never allowed to break a command |
| `AlertEvent` | One row per attention item: key, severity, first seen, last seen, resolved at, times alerted. Shared by the dashboard and the alerter |
| `MetricDefinition` and `MetricSnapshot` | A metric (key, label, unit, source type) and its dated values from manual entry or a collector. Telegram, community and Substack numbers all land here |
| `RevenueEntry` | Manual monthly income with source, currency and note |
| `DashboardTarget` | A named target and its value, seeded from the PRD, editable, changes recorded |
| Monthly aggregates | Views and apply clicks per month by track and by source. They survive job purging, so long-term trends do not shrink as old jobs are deleted |

**Attention engine.** A registry of check functions, each returning zero or more items with a severity, a link to the fix and a runbook reference. The `check_attention` command (every 10 minutes, on `MonitoredCommand`) runs the registry, opens and resolves `AlertEvent` rows, and sends an alert when a new critical item opens. The dashboard renders the same rows. Re-alerting repeats while an item stays open (default every 6 hours, a setting).

**Charts and CSP.** One MIT-licensed charting library is vendored into static files at a pinned version with a recorded checksum, so there is no CDN and no runtime download. Chart data is embedded with `json_script` (data, not executable code) and read by one static JavaScript file, so no inline scripts are needed. The dashboard responses carry a CSP that allows same-origin scripts, and nothing else changes: public job pages keep their strict policy. Each chart is paired with a table, which is the accessible, print and no-JavaScript fallback.

**Mobile and print.** Panels are cards in a single column below tablet width, with tap-friendly controls and tables that collapse to lists. The leadership summary has a print stylesheet, so "Print, Save as PDF" produces a clean page with static charts and the date range stamped on it.

**Actions.** Every inline action is a `POST` with CSRF protection, a server-side permission check for the user's role, an accessible confirmation, idempotency, and a record in the admin's change history.

**Performance.** Panels are cached for 60 to 120 seconds per role with an "as of" time and a refresh control. Heavy panels can be precomputed by a short cron job. The host's Resource Usage is measured during the load test.

## 6. Critical instant alerts

| Class | Detected by |
|---|---|
| Site down or a deploy rolled back | External uptime monitor and the deploy workflow (the app cannot see its own outage). In-app: a failing health check |
| Backup missed or certificate under 7 days | The external canary and TLS monitor, plus in-app records (`record_backup_status` from the upload script and a `check_certificate` command) so the dashboard can show and double-check them |
| Source stale, anomaly held, or digest not posted by 09:15 EAT | The attention engine. A dedicated check at 09:15 EAT verifies that today's digest was posted (the 25-hour dead-man window cannot detect this) |
| Dead email rows, or an employer submission waiting over 48 hours | The attention engine. Pending jobs over 48 hours show as overdue on the dashboard but do not alert |

Alerts go to Telegram with an email fallback and carry the runbook link.

## 7. Data and history

Daily counters and metric values are kept 180 days, which is what a 90-day chart compared with the previous 90 days needs. `rollup_stats` then folds them into monthly rows that are kept permanently, including aggregates by track and source. Run history stays 90 days. Everything is aggregate data with no identifiers, so keeping monthly totals long term carries no privacy cost.

## 8. Phasing

| Milestone | Issues | What lands |
|---|---|---|
| Phase L | DASH01 to DASH05, DASH19 | Decision log, foundation and roles, charts and CSP, `CommandRun`, attention engine, foundation security tests |
| Phase 1 | DASH06 to DASH09, DASH20, DASH21 | Critical alert delivery, Needs attention and System health panels, moderation and ops actions, performance and mobile QA |
| Phase 5 | DASH10 to DASH18 | Audience, history rollups, job quality, metrics, collectors, revenue, campaigns panel, targets, leadership summary |

Phase 5 matches the campaign work, so the campaigns panel arrives with the campaign admin.

## 9. Defaults assumed where a question was not asked

Change any of these before the work starts.

- Targets are editable settings seeded from PRD section 13, with changes recorded.
- Times are shown in East Africa Time, and each panel shows an "as of" time.
- No auto-refresh by default (a manual refresh control instead), to protect the shared host.
- Re-alert every 6 hours while a critical item stays open.
- The leadership page is separate (`.../summary/`), read-only, and also behind login and TOTP.
- Moderators may resend dead emails, but only the owner may accept a held sync.
- The Security panel (recent logins and admin changes) is owner-only.
- Revenue is stored in the currency it was received in, with no conversion.

## 10. Unverified or open

- **Where the CSP for `/job/*` is set** (Apache headers generated by the frontend scripts, or Django). The scoped dashboard CSP depends on it. Check before writing the middleware.
- **Charting library choice.** Chart.js (MIT) is the likely pick for small bar, line and doughnut charts with touch support. Size and licence must be confirmed when it is vendored.
- **Telegram:** the Bot API can return a chat's member count, but per-post reach is not available through it.
- **Substack:** no official subscriber-count API is known. Subscribers stay manual, posts come from the public RSS feed. Verify before relying on either.
- **Events platform:** whether the backend may read it is the same open question as CAMP12.
- **Sub-site numbers** depend on what each site can publish, decided with the feed work (CAMP10 to CAMP12).
