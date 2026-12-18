# [CAMP00] Campaigns epic: partner and community cards on job pages (scope, rules, order of work)
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, priority: medium
blocked_by: CAMP01, CAMP02, CAMP03, CAMP04, CAMP05, CAMP06, CAMP07, CAMP08, CAMP09, CAMP13, CAMP14, CAMP15, CAMP10, CAMP11, CAMP12, CAMP16, CAMP17

## Context
Show one or two cards below the Apply button on job pages: community content (events, learning, shop, announcements) and placements agreed with named partner organisations. Content is entered manually in the admin, or pulled automatically from the community's own sub-sites, and it disappears by itself when its end date passes. This epic holds the scope and the order of work. The "Blocked by" list below links every child issue, so it doubles as the progress tracker (the blocked label here is expected until the last child closes).

## Scope
- Two kinds of card, one mechanism: community content ("From the community") and partner placements under an agreement ("Partner" or "Sponsored by X")
- Two lanes: a manual lane (Phase 5, built first and piloted) and an auto lane that pulls from our own sub-sites (Phase 6, only after the pilot proves value)
- Own tables in the same MySQL database as the jobs: `Partner`, `Agreement`, `Promo`, `PromoDailyStat`. Never stored in the job tables, and never reachable from the listing, sitemap, digest or JSON-LD
- One Django admin, behind the same secret path, TOTP and login limits, with a separate Campaigns section and a campaign-manager role
- Out of scope: ad networks, third-party scripts or iframes, user tracking, payment processing (see the monetisation issues), partner-pushed content

## Rules that apply to every child issue
- Cards sit below the Apply button and the description, never inside the job text, the Open Graph tags or the `JobPosting` JSON-LD
- Plain server-rendered text cards: no partner scripts, tracking pixels or remote images (the CSP stays unchanged)
- A card that exists because of an agreement is labelled in text, not colour alone
- Apply click-through is the guardrail metric; a global kill switch can switch every card off
- An auto-fetched feed is untrusted input: allow-listed domains only, a failed or empty fetch never removes anything
- Clicks are exact; views are approximate and the reports say so

## Tasks
- [ ] Settle the agreement and placement rules (CAMP01)
- [ ] Phase 5, manual lane in this order: models (CAMP02), admin (CAMP03), rendering (CAMP04), redirect and counters (CAMP05), guardrails (CAMP06), lifecycle (CAMP08), link health (CAMP09), security tests (CAMP13), labels and transparency page (CAMP14)
- [ ] Partner reporting (CAMP07) once counters exist
- [ ] Pilot with one or two partners for 30 days and decide whether to continue (CAMP15)
- [ ] Phase 6, auto lane only if the pilot succeeds: feed format (CAMP10), `sync_promos` (CAMP11), publisher side on each sub-site (CAMP12), staged rollout (CAMP16), shared plumbing with featured listings (CAMP17)

## Acceptance criteria
- Every child issue is closed and the pilot decision is recorded
- Apply click-through has not dropped beyond the agreed threshold, or the cards are switched off

## Approach
Build the manual lane end to end and measure before any automation. Every feed is something to maintain, and the pilot shows which sources earn that upkeep. If you want this earlier or later, change the `milestone:` line of the child issues and re-run the tool with `--update`.

## References
Conversation notes on campaigns, PRD v4.1 sections 3, 11 and 13, System Design v2.1 sections 8 and 9

# [CAMP01] Decision: agreement terms, placement rules, labelling and reporting
milestone: Phase 5: Growth
labels: type: decision, area: campaigns, status: needs-input, needs: maintainer, priority: medium

## Context
The code depends on what the agreements promise. Impressions in particular cannot be counted exactly (see CAMP05), so the contract language decides how much counting work is needed. These choices should be made before any partner signs and before slot and report logic is built.

## Tasks
- [ ] Impressions: contract a fixed period and placement only (recommended), or guaranteed impressions (needs a more careful counting method)
- [ ] Slots and tiers: for example one headline partner slot and one community slot per page; how many partners can run at once
- [ ] Rotation rule: weighted by tier, stable for a day (recommended), or random
- [ ] Category exclusivity: may two competing providers run together, or one per category
- [ ] Targeting: all job pages, or by track (for example a cloud-training partner on Core-track jobs)
- [ ] Employer conflicts: never show a partner card on a competing employer's job; a partner that also posts jobs is handled as featured listings, not a campaign
- [ ] Label wording for community items and for partner items, and the link to the transparency page
- [ ] Reporting: what each partner receives (exact clicks, approximate views, by week and track), how often, and whether it is emailed or shared on request
- [ ] Takedown and termination: the community may remove content at any time; what happens to fees on early termination
- [ ] Data: partners receive aggregate numbers only, never lead data (any future lead sharing needs an explicit opt-in form)
- [ ] Have whoever drafts the agreement check the Kenyan advertising and consumer-protection requirements (not legal advice from this project)
- [ ] Record the answers in a comment and update the agreement template

## Acceptance criteria
- Each bullet answered in a comment, and an agreement template exists that matches the answers
- The model and report issues reference the decided rules

## Approach
Answer the questions with one or two real partners in mind rather than in the abstract. Anything a partner has asked for that is not on this list should be added before signing. The recommended defaults are a period-and-placement guarantee, daily-stable rotation, one headline plus one community slot, and aggregate-only reporting.

## References
Conversation notes on campaigns, PRD v4.1 sections 10 and 11

# [CAMP02] Campaign data model: Partner, Agreement, Promo and PromoDailyStat
milestone: Phase 5: Growth
labels: type: task, area: campaigns, area: backend, area: data, priority: medium
blocked_by: LN04

## Context
Campaign data gets its own tables in the same MySQL database, not columns on `Job`. A promo has different fields, lifecycle and retention from a job, and keeping it apart prevents promos from leaking into the listing, the sitemap, the Telegram digest or the JSON-LD. One database keeps one backup chain, one migration path and one restore test. This follows the same rules as the job models: Django migrations only, expand-only, and `db_default` on counter columns because upserts bypass Python defaults.

## Tasks
- [ ] `Partner`: name, slug, website, allowed link domains (list), contact name and email (private), notes, active flag, created at
- [ ] `Agreement`: partner (protect on delete), reference, status (`draft`, `active`, `paused`, `ended`), `starts_on` and `ends_on` as dates, tier (`headline` or `community`), placement and track targets, exclusivity group, excluded companies, fee amount and currency or an in-kind description, invoice reference and status, consent to emailed reports, notes, created by
- [ ] `Promo`: optional agreement, kind (`event`, `learning`, `shop`, `partner`, `announcement`), title (short cap), body (short cap), link URL, link label, optional own start and end (default to the agreement's), priority, track targets, status (`draft`, `pending_review`, `active`, `paused`, `expired`, `rejected`), source (`manual` or `feed`), feed slug and external id for the auto lane, approved by, timestamps
- [ ] `PromoDailyStat`: promo, date, track (empty string for none), `impressions` and `clicks` with `db_default=0`, unique on promo, date and track
- [ ] Database check constraint: a promo of kind `partner` must have an agreement; unique `(feed slug, external id)` for feed items; indexes for the active-promo query
- [ ] Resolve the question of dates and time zones: store dates, interpret the end date as the end of that day in East Africa Time
- [ ] Hand-reviewed migrations 0001 for the new app (a new `campaigns` app), passing `scripts/check_migrations.py`
- [ ] Model and constraint tests on MySQL

## Acceptance criteria
- `makemigrations --check` is clean and the constraint tests fail if a rule is removed
- No campaign table has a foreign key into the job tables except through the optional company exclusion list

## Approach
Create `apps/campaigns/` with models, migrations and tests, and add it to `INSTALLED_APPS`. Keep text caps in model validators so the admin and the feed importer share them. Use the existing atomic `increment` helper for the stats table and reuse the `db_default` pattern. Store the exclusion list as company ids in a JSON field rather than a join table until the volume justifies one. Do not add any column the feature does not need yet.

## References
System Design v2.1 section 5, Conversation notes on campaigns

# [CAMP03] Campaigns admin: partners, agreements, promo cards, preview and roles
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, area: security, priority: medium
blocked_by: CAMP02, L13A, L13C

## Context
Campaigns are managed in the same Django admin as the jobs, behind the same secret path, TOTP and login rate limit, but in their own section with their own role. Manual entry is the first lane, so this form is where nearly all content comes from at launch. The admin must make it hard to publish something unsafe or unlabelled.

## Tasks
- [ ] Admin sections for Partners, Agreements (with the promo cards editable inline on the same page) and Promos
- [ ] Form validation: plain text only (strip or reject markup), length caps, `http` and `https` links only
- [ ] Link allow-list: a partner promo may link only to that partner's allowed domains; a community promo only to the community's own domains (a setting); reject lookalike domains, userinfo (`user@host`) and punycode tricks
- [ ] A sponsored or partner promo cannot be set to active without an active agreement inside its dates
- [ ] Preview: a button that renders the card exactly as it will look on a job page, in light and dark mode
- [ ] Actions: pause, resume, extend 30 days, end now, and a filter for "agreements ending in 14 days"
- [ ] Roles: Owner (everything), Campaign manager (campaign models only, no access to jobs, sources or settings), and the planned Job moderators who see no campaign data
- [ ] TOTP required for every role; rely on the admin's built-in change history for who changed what and when, and make sure agreements and promos cannot be deleted without leaving a trace (prefer `ended` over delete)
- [ ] Permission tests: what each role can and cannot reach

## Acceptance criteria
- A campaign manager can run a whole campaign without being able to open jobs, sources or users
- Submitting an unlabelled sponsored card, a `javascript:` link or an off-list domain fails validation with a clear message

## Approach
Extend the work in L13A and L13C instead of building a second admin: register the new models there, create the groups with a data migration, and put the domain checks in shared validator functions that CAMP11 reuses for feed items. Write the preview view first, because it also drives the template in CAMP04. Keep the admin plain; the form is used by one or two people.

## References
Task Plan v3.1 L13, System Design v2.1 section 8 (Admin)

# [CAMP04] Select and render cards on job pages
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, area: seo, area: a11y, priority: medium
blocked_by: CAMP01, CAMP02, L12A

## Context
Job pages are server-rendered Django templates. The card block must never slow the page, never block the Apply path and never leak into search metadata. It shows nothing at all when there is nothing to show.

## Tasks
- [ ] Selection function: active promos whose agreement and dates are valid today (East Africa Time), matching the job's track or untargeted, excluding companies on an agreement's exclusion list
- [ ] Pick at most two cards: one headline partner slot and one community slot (per the decision in CAMP01); at most one card per exclusivity group
- [ ] Rotation stable for a day: order by tier, priority, then a deterministic daily hash of promo and date
- [ ] Template partial rendered below the Apply button and the description, as an accessible `aside` with a visible text label ("From the community", "Partner", or "Sponsored by X")
- [ ] Partner links use `rel="sponsored noopener noreferrer"`, community links `rel="noopener"`, and both point at the tracked redirect (CAMP05), never straight at the destination
- [ ] No promo text or URL in the `JobPosting` JSON-LD, Open Graph or Twitter tags, and no promo on closed (410) pages; test all three
- [ ] Global kill switch (`CAMPAIGNS_ENABLED`) and per-agreement pause both hide the block immediately
- [ ] Cache interplay: do not let the page cache hide expiry or the kill switch (see approach)
- [ ] Style the card to match the existing light and dark theme, readable on mobile
- [ ] Tests: selection rules, expiry on the end date, exclusion, empty case renders nothing, JSON-LD never contains promo text

## Acceptance criteria
- A card appears on the right jobs, expires at the end of its last day and disappears at once when paused
- An empty selection leaves the page byte-for-byte as it was before the feature

## Approach
Keep the cached object the rendered job HTML, but build the card block outside it. The selected promo ids are cached for a short time under a key that includes today's East Africa date and the campaign version from `cachekeys`, and the version is bumped on every admin save, so edits and pauses show up on the next request and expiry happens at midnight EAT. The view function must still run on each request so the counters in CAMP05 see every page view; that means caching in the view with the low-level cache, not with whole-response caching middleware. Cloudflare edge caching, if enabled later, would hide impressions and expiry, so list that in the proxy rollout checklist.

## References
Task Plan v3.1 L12, System Design v2.1 section 9, PRD v4.1 section 8

# [CAMP05] Tracked promo redirect and click and impression counters
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, area: security, area: privacy, priority: medium
blocked_by: CAMP01, CAMP04

## Context
Clicks go through a redirect by id, never a URL, so the route cannot be turned into an open redirect. Counters follow the existing cookieless design: no IP, no user agent, no identifier. Clicks are exact. Impressions are approximate, and every report must say so.

## Tasks
- [ ] Route `/job/promo/<id>` (id only): look up the active promo, re-check the link against the allow-list at redirect time (the list may have changed since it was saved), then redirect with 302
- [ ] Append fixed UTM parameters only: `utm_source=nairobidevops`, `utm_medium=jobboard`, `utm_campaign=<agreement reference>`, `utm_content=<promo id>`; preserve any query string the destination already has
- [ ] `no-store`, never fetch the target, 404 for unknown, inactive or off-list promos
- [ ] Atomic upserts into `PromoDailyStat`: `clicks` on the redirect, `impressions` when the card is rendered, with the job's track as the only dimension; skip known bots by user agent before writing
- [ ] Add `/job/promo/` to the `robots.txt` disallow rules and the reserved route words
- [ ] Document the approximation: impressions count rendered pages, so edge caching or prefetching will undercount or overcount
- [ ] Tests: unknown id, `javascript:` stored by mistake, off-list domain at redirect time, concurrent clicks, bot skipping, UTM merging

## Acceptance criteria
- 200 concurrent clicks produce exactly 200 stored clicks
- `/job/promo/https://evil.example` is a 404 and a promo pointing at an off-list domain refuses to redirect

## Approach
Copy the structure of the job `/job/out/<id>` view and its counter code, and share the bot-skipping helper. Count impressions inside the same view function that renders the card (see the cache note in CAMP04) so every request is counted once. Keep the counters in their own table so a partner's numbers can be reported without touching job data. The same view-versus-cache question applies to job page view counts (L12C); decide it once for both.

## References
Task Plan v3.1 L12, System Design v2.1 sections 8 and 9, PRD v4.1 section 10

# [CAMP06] Guardrails: apply click-through baseline, kill switch and rollback rule
milestone: Phase 5: Growth
labels: type: task, area: campaigns, area: testing, area: monitoring, priority: medium
blocked_by: CAMP04, L12C

## Context
The product exists to get people to the original application. Anything on the page that competes with Apply must be measured. The PRD target is apply click-through of 15% of page views, and the cards must not erode it. The pilot needs a baseline taken before any card shows, and a rule agreed in advance for pulling the cards.

## Tasks
- [ ] Record a baseline: apply click-through (apply clicks divided by job page views) per week for the 2 to 4 weeks before the pilot, overall and per track
- [ ] Agree the rollback rule in writing, for example "switch the cards off if click-through falls by more than 10% relative to baseline for 7 days" (set the number deliberately)
- [ ] Global kill switch (`CAMPAIGNS_ENABLED`) usable without a deploy where the host allows it, and per-agreement pause
- [ ] A small admin view that compares click-through in weeks with and without cards, per track, with the sample size shown
- [ ] Check page weight and response time with cards enabled (the block should add only a few KB and no queries beyond the cached selection)
- [ ] Confirm no new third-party request appears and the CSP is unchanged
- [ ] Tell the partners that the community may pause cards if apply click-through drops

## Acceptance criteria
- A written baseline and rollback rule exist before the pilot starts
- The comparison view shows click-through with and without cards

## Approach
Use the existing `DailyStat` apply and view counts, so no new tracking is needed. Compare the same weekdays and the same tracks, and treat small samples as inconclusive rather than as a result. If cards run on every job page there is no control group, so start by running them on a share of tracks or days, which also makes the comparison honest.

## References
PRD v4.1 sections 10 and 13

# [CAMP07] Partner reporting: monthly report per agreement
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, priority: low
blocked_by: CAMP01, CAMP05

## Context
A report that shows partners what they got is what makes renewals easy. It contains aggregate numbers only: exact clicks, approximate views, and the rate between them. It never contains personal data or lead details.

## Tasks
- [ ] Report per agreement for a date range: impressions (approximate), clicks (exact), click-through rate, by week and by track
- [ ] A fixed methodology note on every report: how clicks and views are counted and why views are approximate
- [ ] Printable HTML view and a CSV export in the admin
- [ ] A fixed `utm_*` set on links so partners can see the traffic in their own analytics (no personal data)
- [ ] Optional: send the report by email through the outbox to the partner's reporting contact when the agreement records consent, with an idempotency key per agreement and month
- [ ] Never include job-level or employer data in a partner report
- [ ] Tests: totals match the counters, a partner cannot see another partner's data (the report is generated per agreement)

## Acceptance criteria
- Any agreement can produce a month's report in two clicks
- Numbers in the report equal the sum of the stored daily counters

## Approach
Start with the admin view and the CSV, because they need no email or scheduling. Add the outbox email only if partners ask for it. Build the report from `PromoDailyStat` with plain aggregation queries, and cover them with tests that use known counter values so a wrong query fails loudly.

## References
Conversation notes on campaigns, System Design v2.1 section 11 (Email outbox)

# [CAMP08] Agreement lifecycle: automatic expiry, renewal reminders and retention
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: backend, area: privacy, priority: medium
blocked_by: CAMP02, L14B

## Context
Cards must disappear by themselves when their end date passes, and the maintainer should be reminded before an agreement ends. Correctness cannot depend on a cron job having run, because a missed cron would leave an expired partner card live. Retention rules apply to the partner contact details too.

## Tasks
- [ ] Primary expiry in the query: a promo is shown only while the agreement is active and today (EAT) is within its dates, so expiry works even if no command ever runs
- [ ] `campaign_maintenance` command on `MonitoredCommand`, daily, 25-hour heartbeat window: mark promos and agreements `expired` or `ended`, bump the campaign cache version, record what changed
- [ ] Renewal reminders to the maintainer (Telegram and email through the existing alert route) 14 days and 3 days before an agreement ends
- [ ] Early termination: ending an agreement hides its cards at once and records who and when
- [ ] Retention: decide how long partner contact details are kept after an agreement ends (propose 12 months) and clear them from `purge_old`; roll daily promo stats into monthly rows with the same rollup job as job stats
- [ ] Tests at each date boundary, including the last day (still shown) and the next day (gone) in East Africa Time

## Acceptance criteria
- With the cron disabled, an expired card still disappears on its end date
- A reminder fires 14 and 3 days before an end date, once each

## Approach
Treat the command as housekeeping plus notifications, never as the thing that hides cards. Reuse the heartbeat and alert patterns from the job commands, and add the new command to the schedule table and the dead-man checks list. Keep dates as dates, and convert to East Africa time in one helper that the selection code and the command both use.

## References
System Design v2.1 section 5 (commands), PRD v4.1 section 9

# [CAMP09] Link health and the domain allow-list
milestone: Phase 5: Growth
labels: type: feature, area: campaigns, area: security, priority: low
blocked_by: CAMP03, L04A2

## Context
A card that links to a dead page, or to a page whose owner changed, makes the board look careless and could send readers somewhere harmful. Manual links are checked weekly, and the allow-list is enforced everywhere a link is accepted or followed.

## Tasks
- [ ] `check_promo_links` weekly command on `MonitoredCommand`, fetching only through `safe_fetch`
- [ ] Mark a promo link `ok` or `broken`; hide a card after two consecutive failures and alert the maintainer; re-enable automatically when the link recovers
- [ ] Re-check the allow-list on every run, so removing a partner's domain disables its cards
- [ ] Respect the destination's terms and rate limits; use a fixed user agent that names the board
- [ ] Tests with a stubbed resolver: private-address targets, redirects to other domains, timeouts, and recovery

## Acceptance criteria
- A broken link is hidden within two weekly runs and shown again when it recovers
- A link that resolves to a private address is never fetched and never redirected

## Approach
Reuse the job `check_links` design and the same helper, adding only the promo table as a target. Keep the status fields on the promo row so the admin can show them. Do not follow redirects off the allowed domain list.

## References
Task Plan v3.1 L14, System Design v2.1 section 8 (SSRF)

# [CAMP13] Security and privacy tests for campaigns
milestone: Phase 5: Growth
labels: type: task, area: campaigns, area: security, area: testing, area: privacy, priority: medium
blocked_by: CAMP03, CAMP05

## Context
Campaigns add a new write path (the admin), a new redirect and, later, a new inbound fetch. Each needs tests that fail when a control is removed, in the same spirit as the main security suite.

## Tasks
- [ ] XSS payloads in promo title, body, link label and partner name render as text on pages and in the admin
- [ ] `javascript:`, `data:` and other non-http(s) links rejected on save, at import and at redirect time
- [ ] Open redirect: `/job/promo/<url>` and encoded variants are 404
- [ ] Allow-list bypasses: lookalike domains, `partner.com@evil.com`, subdomain tricks, punycode, trailing dots, mixed case
- [ ] Permission tests: a campaign manager cannot open jobs, sources or users; a job moderator cannot open campaigns; no role works without TOTP
- [ ] Promo text and URLs never appear in JSON-LD, Open Graph, the sitemap or the Telegram digest
- [ ] No third-party request is made by the card block (the CSP is not loosened)
- [ ] Partner contact data never appears in any public response or in a report, and is cleared on schedule
- [ ] Report access: one agreement's numbers cannot be read through another's identifier

## Acceptance criteria
- Each bullet maps to at least one named test, and removing a control makes a test fail (spot check three)

## Approach
Add the cases to the existing security suite (SEC01) as a campaigns group so they run in the same CI job. Build the allow-list bypass cases from a table so new tricks are one line each.

## References
System Design v2.1 sections 8 and 12

# [CAMP14] Labels and a short "how partnerships work" page
milestone: Phase 5: Growth
labels: type: task, area: campaigns, area: privacy, area: frontend, needs: maintainer, priority: medium
blocked_by: CAMP01

## Context
The board is trusted because it is honest about where its content comes from. Every partner card must say so in text, and readers should be able to learn what the relationship is and that partners do not influence which jobs appear or how roles are labelled.

## Tasks
- [ ] Final label wording, in plain language, for community content, partner placements and sponsored items
- [ ] A short public page or section: who the partners are, how placements are agreed, that partners cannot change listings, eligibility labels or the verified badge, and how to report a concern
- [ ] Each card's label links to that page
- [ ] State that the board does not endorse a partner's content or services
- [ ] Add a short note to the privacy page: partners receive aggregate numbers only, and cards set no cookies
- [ ] Review the wording with whoever drafts the agreements

## Acceptance criteria
- Every card carries a visible text label linking to the page, and the page matches how the system actually behaves

## Approach
Write the copy first, in a comment on this issue, and have it reviewed before any template change, because changing words after a partner has signed is harder than changing code.

## References
Conversation notes on campaigns, PRD v4.1 section 11

# [CAMP15] Pilot: one or two partners for 30 days, then decide
milestone: Phase 5: Growth
labels: type: task, area: campaigns, area: testing, needs: maintainer, priority: medium
blocked_by: CAMP03, CAMP04, CAMP05, CAMP06, CAMP08, CAMP13, CAMP14

## Context
The manual lane should prove itself before anything is automated. A short pilot with existing partners gives real numbers on click-through, on partner interest and on the effect on apply click-through, and it shows what the process costs the maintainer.

## Tasks
- [ ] Choose one or two partners and sign a pilot agreement using the decided template
- [ ] Capture the baseline (CAMP06) and confirm the kill switch and rollback rule are in place
- [ ] Enter the cards, preview them, and go live on a limited set of tracks first
- [ ] Review weekly: card click-through, apply click-through against baseline, any complaints, time spent
- [ ] After 30 days produce the partner report (CAMP07) and ask each partner for feedback
- [ ] Record the outcome: continue, change the placement rules, or stop; and whether the auto lane is worth building
- [ ] Update the agreement template with what the pilot taught

## Acceptance criteria
- A written decision exists with the numbers behind it
- The auto-lane issues are either confirmed or closed as not needed

## Approach
Keep the pilot small on purpose. The point is learning cheaply: how much effort a campaign costs per month, whether partners value the report, and whether readers click. Do not build the feed sync until this is answered.

## References
Conversation notes on campaigns

# [CAMP10] Auto lane: promo feed format and the publisher guide
milestone: Phase 6: Monetisation
labels: type: task, area: campaigns, area: docs, priority: low
blocked_by: CAMP15

## Context
Our own sub-sites (shop, learning, ads website, events) can publish a small JSON feed that the board pulls. Pulling, never pushing, matches the rule of no public write endpoint. A fixed, versioned format lets each site publish it with a few lines of code and lets the board validate it strictly.

## Tasks
- [ ] Write `docs/promo-feed-format.md` with the schema, limits and an example
- [ ] Fields per item: `id` (stable and unique within the feed), `kind`, `title`, `body`, `url`, `starts_at`, `ends_at`, optional `tracks`, optional `priority`
- [ ] Rules: plain text only, https links only, every URL on an allow-listed domain, an end date is required (and capped, for example 90 days ahead), maximum item count and file size (propose 50 items and 200 KB)
- [ ] `schema_version` and `generated_at` at the top level; an unknown major version is rejected
- [ ] Publisher guidance: serve with the correct content type and caching headers, keep ids stable when an item is edited, remove or end-date an item rather than reusing its id
- [ ] A JSON Schema file that publishers and the importer both use, plus a tiny validator script publishers can run

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-17T08:00:00Z",
  "items": [
    {
      "id": "event-2027-01-24-devops-day",
      "kind": "event",
      "title": "DevOps Day Nairobi",
      "body": "A day of talks and workshops on cloud and platform engineering.",
      "url": "https://example.org/events/devops-day",
      "starts_at": "2027-01-10T00:00:00+03:00",
      "ends_at": "2027-01-24T23:59:59+03:00",
      "tracks": ["core"],
      "priority": 0
    }
  ]
}
```

## Acceptance criteria
- The format document and schema exist, and a sample feed validates against the schema and fails when a rule is broken

## Approach
Keep the format small and boring. Everything optional stays optional so a site with one item can publish a ten-line file. Put the example in the repository as a test fixture too, so the importer's tests and the document cannot drift apart.

## References
System Design v2.1 section 8 (external data is untrusted)

# [CAMP11] Auto lane: sync_promos command with safe expiry
milestone: Phase 6: Monetisation
labels: type: feature, area: campaigns, area: backend, area: security, priority: low
blocked_by: CAMP02, CAMP10, S11

## Context
`sync_promos` pulls each configured feed and keeps the `Promo` rows in step. The sites are ours, but a misconfigured or compromised feed must not be able to publish arbitrary links or wipe the cards by returning an empty file.

## Tasks
- [ ] One YAML file per feed in `promo_feeds/`: slug, URL, allowed domains, default kind, label, maximum items, schedule and freshness limit
- [ ] Validate each response with Pydantic and the JSON Schema; drop invalid items and count them as rejected, never failing the whole feed
- [ ] Domain check with the shared validator from the admin work (CAMP03); items off the allow-list are rejected
- [ ] Upsert by `(feed slug, external id)`: new items become active (auto items from our own domains publish directly), changed items update, unchanged items are untouched
- [ ] Items missing from a feed are hidden only after two consecutive complete fetches that omit them (the same rule as job postings); a failed, partial or empty fetch never removes anything
- [ ] Anomaly hold: an empty feed or a large drop in item count when the previous fetch had items holds the run, alerts, and changes nothing
- [ ] Cap each item's life: use `ends_at`, clamp to the maximum allowed span, and let the query-time expiry hide it
- [ ] Reuse `Source` (new kind `promo_feed`) and `SyncRun` for health, freshness and the heartbeat, so `/job/health/freshness` and the admin source page cover feeds with no new monitoring code
- [ ] Bump the campaign cache version after any change
- [ ] Tests from fixtures: valid feed, malformed items, off-list domain, feed shrinks, empty feed, one feed failing while another succeeds

## Acceptance criteria
- A feed that returns nothing or garbage changes no live card
- Removing an item from the feed hides its card after two complete fetches and not before

## Approach
Model it on `sync_source`: a collector that only fetches and parses, a small pipeline that validates and upserts, and a command that wires them together on `MonitoredCommand`. Add `promo_feed` to the `Source.Kind` choices (choices are not database-enforced, so this is an expand-only change). Use an injected HTTP client so every test runs from fixtures with no network.

## References
Task Plan v3.1 L7 and L8, System Design v2.1 sections 5 and 11

# [CAMP12] Auto lane: publish the feed from each sub-site
milestone: Phase 6: Monetisation
labels: type: task, area: campaigns, area: infra, status: needs-input, needs: maintainer, priority: low
blocked_by: CAMP10

## Context
The board can only pull what the sub-sites publish. Where the shop, learning, ads and events sites are hosted, and what they are built with, decides how cheap this is. It needs information that is not in the project documents.

## Tasks
- [ ] List each site (shop, learning, ads website, events), its hosting and what it is built with
- [ ] For each, decide the source of items: an existing content type, a manually kept file, or an export
- [ ] Add a `/promos.json` (or equivalent) endpoint per site that validates against the schema
- [ ] Events: check whether the events platform offers a calendar feed (an iCalendar feed is common) or API access the backend can use; the frontend already proxies an events API, so confirm what it needs. If neither works, add events in the admin by hand
- [ ] Make sure each feed is public, cached sensibly, and served over https from the allow-listed domain
- [ ] Hand each feed's URL and domain to the maintainer for the `promo_feeds/` config
- [ ] Record what each site's maintainer must do to publish or end an item

## Acceptance criteria
- Each participating site serves a feed that passes the schema validator

## Approach
Start with the one site that already has dated, structured content (most likely events or learning). Keep the others manual until the pilot shows which sources are worth the upkeep.

## References
Conversation notes on campaigns

# [CAMP16] Auto lane: staged rollout with a switch per feed
milestone: Phase 6: Monetisation
labels: type: task, area: campaigns, area: monitoring, priority: low
blocked_by: CAMP11, CAMP12

## Context
A new automatic source can fail in ways fixtures do not show. Enable them one at a time and watch each before adding the next.

## Tasks
- [ ] Enable the first feed in staging with a few items and check cards, labels, expiry and the redirect
- [ ] Enable it in production while watching the heartbeat, the freshness endpoint and the anomaly alerts
- [ ] After a week with no incidents, enable the next feed
- [ ] Confirm the per-feed switch (disabling the `Source`) hides that feed's cards without a deploy
- [ ] Confirm apply click-through is still inside the agreed threshold with the extra cards
- [ ] Add each feed's dead-man check and runbook entry (a feed that stops updating, a feed that returns garbage)

## Acceptance criteria
- Every enabled feed has a heartbeat, a documented switch and a week of clean runs

## Approach
Treat each feed like a new job source: one at a time, hand-reviewed first output, with the kill switch tested before it is needed.

## References
Task Plan v3.1 D (staged rollout of sources)

# [CAMP17] Shared plumbing with featured listings
milestone: Phase 6: Monetisation
labels: type: task, area: campaigns, area: backend, priority: low
blocked_by: CAMP15, MO01

## Context
Partner agreements and featured job listings are both manually invoiced, time-boxed placements. They should share what they can (dates, priority, status, invoice register, admin actions, renewal reminders), but unifying too early invites a poor abstraction. Decide after the pilot, once both are real.

## Tasks
- [ ] Compare the fields and actions of the agreement model and the featured-listing fields on `Job`
- [ ] Decide what is shared: an invoice register, reminder logic, pause and extend actions, or nothing
- [ ] If sharing, extract it with a migration that is expand-only and keep both admin screens simple
- [ ] Make sure a partner that also posts jobs is handled as a featured listing for those jobs, not through a campaign
- [ ] Update the reports and the guardrail view if the shared model changes

## Acceptance criteria
- A recorded decision, and any extracted code has tests and no behaviour change for existing agreements

## Approach
Do the smallest thing that removes duplication you can already see. If the two features have diverged, record that and close the issue.

## References
PRD v4.1 section 11, Conversation notes on campaigns
