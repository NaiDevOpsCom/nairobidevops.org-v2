# [L07A] Source configuration: one YAML file per source and a validated loader
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: S16, L04

## Context
Adding a source must never touch pipeline code. Each source is described by one YAML file and, for the common kinds, no custom adapter at all. The `Source` table holds health and limits; the YAML holds how to fetch and map the response. PyYAML must first be proven installable from a wheel on the host.

## Tasks
- [ ] Define the schema: `slug`, `kind` (`api_json`, `rss`, `greenhouse`, `lever`, `ashby`, `jsonld`, `html_selectors`, `playwright`), `runner` (`cpanel` or `actions`), `schedule`, `daily_fetch_limit`, `freshness_limit_hours`, `urls`, response key, field map, `complete_snapshot`, attribution, affiliate settings, robots check and result, terms link
- [ ] Validate every file with a Pydantic model; an invalid file fails loudly at load and in CI
- [ ] Loader that syncs the YAML into the `Source` row (`sync_sources` command), never overwriting health fields
- [ ] Create `sources/remotive.yml` (max 4 fetches a day, "via Remotive" attribution, affiliate link, `complete_snapshot: true`) and `sources/weworkremotely.yml` (RSS, `complete_snapshot: false`)
- [ ] Record the robots.txt and terms check on the source row for each launch source
- [ ] Tests: valid and invalid configs, unknown kind, missing required field, duplicate slug

## Acceptance criteria
- Adding a generic-kind source needs only a YAML file
- A malformed config is rejected before any fetch

## References
Task Plan v3.1 L7, Project Brief v2.1 (architecture), PRD v4.1 section 7

# [L07B] Fetch budget: 3 scheduled runs plus 1 reserved fetch per day
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L04

## Context
Remotive allows 4 fetches a day and the old plan used all 4, leaving nothing for a retry. The new rule is 3 scheduled runs and 1 fetch reserved for a retry or a manual run. The budget is the count of `SyncRun.http_requests` for the source since 00:00 UTC, so it survives restarts and needs no cache.

## Tasks
- [ ] `budget.consume(source)` called before every HTTP request; raises when the day's allowance is spent
- [ ] Scheduled runs may use only `daily_fetch_limit - 1`; a retry within a run or `sync_source --manual` may use the last one
- [ ] At zero the run is recorded as `skipped_budget`, nothing expires, and two skips in a row raise a warning alert
- [ ] Sources with no published limit get a conservative default of 24 a day
- [ ] Tests: arithmetic across the UTC day boundary, reserved fetch semantics, skip recording, persistence across restarts

## Acceptance criteria
- Remotive can never exceed 4 requests per UTC day, even with a manual run and a retry
- A skipped run never expires anything

## References
Task Plan v3.1 L7, System Design v2.1 section 5 (Fetch budget)

# [L07C] Remotive collector with raw and normalized Pydantic models
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L07A, L07B

## Context
Collectors fetch and emit RAW records only: HTTP and parsing, no database, no classification. The raw model describes the source's response shape and the normalized model is the one internal job shape the pipeline consumes. Never trust a `limit` parameter; count what arrived. Remotive jobs are delayed 24 hours by design and the source requires attribution.

## Tasks
- [ ] Pydantic raw model for the Remotive response and a normalized job model shared by all sources
- [ ] Collector with an injected HTTP client (testable without the network), timeout, response size cap, and retry with capped exponential backoff (each attempt consumes budget)
- [ ] Count `fetched` from what arrived, not from `limit`
- [ ] Map `candidate_required_location` to the eligibility input and mark every Remotive job `is_remote=True`
- [ ] Capture one live response as a fixture (use one of the 4 daily fetches), then work only from fixtures
- [ ] Add fixtures for a truncated and a reshaped response (used by the anomaly breaker tests)
- [ ] Contract test: a changed feed shape fails a test, not production

## Acceptance criteria
- The collector runs entirely from fixtures in tests; no test touches the network
- A malformed record is dropped and counted as rejected; it never fails the batch

## References
Task Plan v3.1 L7, Project Brief v2.1 (third-party sources)

# [L08A] Pipeline stage: validate, normalize, classify and eligibility
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, area: security, priority: high
blocked_by: L05, L06, L07C

## Context
All external data is untrusted. Validation and normalization sit between the collectors and the database, and they call the one classifier and the one eligibility function. Adding a source must not change this code.

## Tasks
- [ ] Validate the raw shape with Pydantic; drop malformed records, log them with source and reason, count as `rejected`
- [ ] Normalize: strip HTML to plain text (descriptions are stored as plain text; any HTML kept goes through an allowlist sanitizer), cap field lengths, trim and canonicalise salary, parse dates
- [ ] URLs must be `http` or `https` only; reject other schemes at ingest (and again at render)
- [ ] Call `classify_role(title)`, then eligibility with its stored evidence; `Uncategorised` jobs are stored but never public
- [ ] Call `classify_experience(title)` and store the result in `experience_level` (approved in #521; no `mid` inference)
- [ ] Derive `location_type` from location and eligibility
- [ ] Compute `dedup_key = sha256(normalized title | normalized company | country-or-remote)`
- [ ] Tests with hostile input: script tags, `javascript:` URLs, oversized fields, missing fields

## Acceptance criteria
- No malformed or hostile record can raise out of this stage
- Stored descriptions contain no HTML

## References
Task Plan v3.1 L8, System Design v2.1 sections 5 and 8

# [L08B] Deduplication: same source, cross-source and ambiguous matches
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L08A

## Context
The same role appears on several sources and the same source returns it every run. Duplicates would spam the digest and the listing. Merging wrongly would hide a different role, so ambiguous cases wait for a human.

## Tasks
- [ ] Same source: unique `(source, external_id)`; a repeat sighting only updates `last_seen_at`
- [ ] Cross-source: a matching `dedup_key` within 14 days attaches the new posting to the existing job; the first-inserted job keeps the page
- [ ] Ambiguous matches (for example same title and company but different location) go to `pending_review`; never auto-merge them
- [ ] Reset `missing_runs` when a posting is seen again
- [ ] Tests: each rule, the 14-day boundary, and re-running a sync twice produces no duplicates

## Acceptance criteria
- Running the same fixture twice creates zero new jobs
- A cross-source duplicate shows one job with two postings

## References
Task Plan v3.1 L8, Project Brief v2.1 (deduplication)

# [L08C] Store results, write sync_run and the sync_source command
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L08B, L04X

## Context
`sync_source <slug>` is the cron entry point for HTTP sources. It extends `MonitoredCommand`, so it takes a lock, pings its heartbeat and writes one structured log line. Every run writes a `SyncRun` row that drives freshness, the fetch budget and the anomaly breaker.

## Tasks
- [ ] Persist companies, jobs and postings in short transactions; never let one record fail the batch
- [ ] Write the `SyncRun` with `status` (`success`, `partial`, `failed`, `skipped_budget`), counts (`fetched`, `accepted`, `rejected`, `http_requests`), `would_expire`, error text and `finished_at`
- [ ] `complete` is true only if every sub-request succeeded AND no anomaly was raised
- [ ] Update `Source.health` and `last_success_at`
- [ ] Bump the cache version when anything changed
- [ ] `sync_source <slug> [--manual] [--accept-anomaly <run_id>]` and `sync_sources` registration
- [ ] A run that dies midway stays `failed` (the model default), never looks successful
- [ ] Tests on MySQL: full run from fixtures, partial failure, idempotent re-run

## Acceptance criteria
- One failing source never affects another
- The log line names the run id, source, counts, duration and outcome

## References
Task Plan v3.1 L8 and L14, System Design v2.1 section 5

# [L08D] Anomaly circuit breaker for suspicious source responses
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L08C

## Context
A source can return HTTP 200 with half its list, and the `complete` flag cannot see that. Expiring good listings because a response was truncated would be a visible, trust-damaging bug. Every run is checked before any expiry is applied.

## Tasks
- [ ] Count drop: accepted count below 60% of the median of the last 5 complete runs, with at least 10 jobs in that median
- [ ] Reject ratio: rejected above 20% of fetched, or the response key or field set differs from the saved shape
- [ ] Mass expiry: the run would mark more than 30% of the source's active postings gone
- [ ] Thresholds tunable per source in YAML; small sources (fewer than 10 active postings) are exempt from the count check
- [ ] On a trip: store `anomaly`, set `complete = false`, change no `missing_runs`, expire nothing, send a warning alert, show the source as degraded
- [ ] `sync_source <slug> --accept-anomaly <run_id>` records `accepted_by`
- [ ] Tests with the truncated and reshaped fixtures: breaker trips and nothing expires

## Acceptance criteria
- A truncated fixture never causes an expiry
- Accepting an anomaly is audited with who did it

## References
Task Plan v3.1 L8, System Design v2.1 section 5 (Anomaly circuit breaker), runbook 4

# [L09] Expiry: absence rules, age, close dates and the status machine
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: high
blocked_by: L08D

## Context
Closed roles must leave the listing promptly without false expiries. Absence-based expiry is applied at the end of each sync; the daily `expire_jobs` handles age and close dates only.

## Tasks
- [ ] Status flow: `pending_review` to `active` to `expired` to `archived`; `rejected` from `pending_review`
- [ ] Complete-snapshot sources: a posting is gone after two consecutive complete runs that omit it; a job expires when all its postings are gone
- [ ] Rolling-window sources (RSS) never expire by absence, only by age (45 days) or close date
- [ ] Employer listings expire at the close date, otherwise after 60 days
- [ ] A run with `complete = false` never changes `missing_runs`; failed, partial, skipped and anomalous runs never expire anything
- [ ] `expire_jobs` command (`0 21 * * *`, midnight EAT) on `MonitoredCommand`
- [ ] Set `expired_at` and bump the cache version
- [ ] Tests for every rule, including the boundary cases and "one source failing leaves another's jobs untouched"

## Acceptance criteria
- Zero false expiries across the test matrix and later in the one-week staging soak
- Remotive removals appear within 16 hours (two complete runs)

## References
Task Plan v3.1 L9, PRD v4.1 sections 3 and 9

# [L10] We Work Remotely collector (RSS, rolling window)
milestone: Phase L: Local build
labels: type: feature, area: backend, area: data, priority: medium
blocked_by: L08D

## Context
The second launch source. RSS is a rolling window, so absence from the feed means nothing and `complete_snapshot` is false. Parsing uses lxml only if the host wheel check passes; otherwise the standard library.

## Tasks
- [ ] Raw Pydantic model and collector with an injected client
- [ ] Parse title, company and location out of the feed's fields; handle the "Company: Title" convention
- [ ] `sources/weworkremotely.yml` with `complete_snapshot: false`, attribution and robots/terms result recorded
- [ ] Fixtures for a normal and a malformed feed (including a feed with an XML entity trick to confirm safe parsing)
- [ ] Schedule `30 */6 * * *` with a 7-hour heartbeat window

## Acceptance criteria
- Hostile XML cannot cause entity expansion or external fetches
- A job missing from the feed is not expired by absence

## References
Task Plan v3.1 L10, PRD v4.1 section 7
