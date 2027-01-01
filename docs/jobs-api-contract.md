# Jobs API contract (v0.4)

Shared spec for the Django API (Task Plan L11) and the React listing (L15). The
database-backed implementation in `backend/apps/catalog/` serves this contract;
the temporary stub has been removed.

Base path: `/job/api`. Same origin everywhere (Vite proxy locally, Apache on the server). JSON only.

This file owns request and response shapes; the PRD owns product behaviour. Django admin is not part
of this API: no endpoint here reads or changes admin state, and the admin path is never written in
this file, the frontend or an API response.

## How the client builds the URL

`frontend/client/src/lib/jobsApi.ts` owns this in one place:

- `VITE_API_URL` is the **API root**, never the site root. Requests are `${VITE_API_URL}/jobs`.
- Unset or blank falls back to the same-origin default `/job/api`.
- Trailing slashes are stripped, so `${base}/jobs` cannot produce `//`.
- `.env.production` → `https://nairobidevops.org/job/api`;
  `.env.staging` → `https://staging.nairobidevops.org/job/api`.

A site-root value (e.g. `https://nairobidevops.org/job`) resolves to `/job/jobs` and 404s. That
regression is covered by `resolveApiBase` and `fetchJobs` tests in
`frontend/client/src/test/jobs/lib/jobsApi.test.ts`.

## `GET /job/api/jobs`

### Query parameters

| Param | Values | Notes |
|---|---|---|
| `q` | text, max 100 chars | Title, company and description. Longer input is truncated |
| `track` | csv of `core,security,software,data_ai,product,qa` | |
| `role_type` | csv of role names | Classifier role names from `facets.role_type`; `Uncategorised` is internal and rejected with 400 |
| `location_type` | csv of `africa_remote,africa_onsite,international_remote` | |
| `eligibility` | csv of `africa_based,open_worldwide,unclear,restricted` | **Omitted = all except `restricted`.** The UI offers a default-off Restricted toggle; `restricted` only when asked for |
| `experience` | single value: `junior`, `senior`, `lead`, `unspecified` | Derived from title tokens by `classify_experience()`; empty/absent = no filter |
| `posted_within` | single value: `24h`, `7d`, `30d` | Based on `posted_at`; empty/absent = no filter |
| `sort` | `newest` (default), `closing_soon`, `relevance` | `closing_soon` puts future close dates first, then jobs with no close date, then past-due dates awaiting expiry. `relevance` needs a non-empty `q`; without `q` it falls back to `newest`. `salary_desc` is accepted temporarily for frontend compatibility, not as part of the launch set (see **Proposed**) |
| `page` | integer, default 1 | Clamped to 1..200 |
| `per_page` | integer, default 20 | Clamped to 1..50. Asking for 1000 returns 50 |

Each csv accepts at most 10 values. An unknown enum value (including `experience` or
`posted_within`), the internal `role_type=Uncategorised` sentinel, an unknown `sort`, or a
non-integer `page`/`per_page` returns **400** `{"error": "..."}`. Out-of-range numbers are clamped,
not errors, even when the integer is arbitrarily long. Jobs with role `Uncategorised` are never
returned. `relevance` sorting without `q` is treated as `newest`, not an error.

The `q` scope is title, company and description (the `job_search_ft` FULLTEXT index; tags are not
searched). If any FULLTEXT word token in the query is shorter than the FULLTEXT minimum (3
characters, for example `go`, `C++` or `CI/CD`), the query falls back to `LIKE` on title and company
only, ordered by `posted_at` descending; `sort=relevance` orders by FULLTEXT score descending, then
`posted_at` descending.

### Response 200

```json
{
  "jobs": [ Job ],
  "page": 1, "per_page": 20, "total": 42, "total_pages": 3,
  "stats":   { "open_count": 120, "closing_this_week": 9, "last_synced_at": "2026-11-22T10:00:00+00:00" },
  "facets":  { "track": {"core": 40}, "eligibility": {"africa_based": 30}, "location_type": {}, "role_type": {} },
  "source_status": [ { "slug": "remotive", "name": "Remotive", "status": "ok", "last_success_at": "..." } ]
}
```

- `stats` and `facets` describe **all publicly visible open jobs**, not the filtered result, so
  counts stay stable while the user filters. `total` is the filtered count.
- The public universe is `status=active`, roles other than `Uncategorised`, and at least one live
  posting (`gone_at` is null) whose `apply_url_status` is `unchecked` or `ok`. `stats` and `facets`
  always use the default eligibility set (`africa_based`, `open_worldwide`, `unclear`);
  `eligibility=restricted` changes only the listing's `jobs` and `total`, never `open_count` or
  facet counts. `closing_this_week` counts default-universe jobs whose `closes_at` falls after the
  current moment and within the next 7 days.
- `stats.last_synced_at` is the newest complete successful run across enabled, non-employer
  sources. The client turns it into "5h ago" at render time.
- `source_status` lists enabled, non-employer sources, ordered by slug. `source_status[].status` is
  `ok`, `degraded` or `down`: `ok` requires the newest run to be a complete success within that
  source's freshness limit; `down` means the newest run failed; everything else (stale, partial,
  budget-skipped, anomalous or never synced) is `degraded`. It describes collector freshness, not
  upstream site availability. It never includes error text or credentials.
- `total_pages` is 0 when `total` is 0.

### Job

| Field | Type | Notes |
|---|---|---|
| `id` | number | |
| `slug` | string | |
| `page_path` | string | `/job/<slug>`, the server-rendered page. A plain link, not a SPA route |
| `apply_path` | string | `/job/out/<id>`, the tracked redirect. The only Apply target |
| `is_affiliate` | boolean | Show "Affiliate link" beside Apply when true. Comes from the explicit source-level affiliate setting; affiliate URLs/IDs are never exposed |
| `title`, `company` | string | Plain text |
| `role_type` | string | |
| `track` | enum | |
| `experience_level` | string | `junior`, `senior`, `lead` or `unspecified`; derived from title |
| `location_type` | enum or null | |
| `location_detail` | string or null | |
| `eligibility` | enum | |
| `eligibility_evidence` | string or null | Matched phrase and field. Shown as a tooltip |
| `verified` | boolean | Human badge, separate from `eligibility` |
| `salary_min`, `salary_max` | number or null | Either may be null |
| `salary_currency` | string or null | ISO code |
| `salary_period` | `monthly`, `annual` or null | |
| `tags` | string[] | |
| `source` | string | Display name, e.g. `"Remotive"` |
| `posted_at`, `closes_at` | ISO 8601 or null | |
| `days_remaining` | number or null | Null when there is no close date |
| `is_featured` | boolean | |

Not in the list payload on purpose: `description`, `apply_url` (the redirect hides it), logos
(initials avatars, because the CSP blocks remote images).

### Failure behaviour (client side)

- 5xx, network error, timeout (15 s) or a malformed envelope: the client shows the last good
  response for the **same query** from the last 10 minutes under a "showing saved results"
  banner. With none saved it shows the error state with a Retry button that really refetches.
  A failure is never rendered as "no roles match".
- Malformed individual jobs are dropped, never fatal.

### Response headers and errors

`200`: `Cache-Control: public, max-age=30, s-maxage=60, stale-while-revalidate=120`, with a 60 s
server cache keyed by the normalised query string.

- Invalid query parameters return `400` with `{"error": "..."}` and `Cache-Control: no-store`.
- Non-GET methods return `405`.
- A database failure returns `503` with `{"error": "Service unavailable"}` and
  `Cache-Control: no-store`; internal details stay in server logs.

## `GET /job/api/stats`

Returns the same `stats` and `facets` objects as `/job/api/jobs` for the same public universe:

```json
{
  "stats":   { "open_count": 120, "closing_this_week": 9, "last_synced_at": "2026-11-22T10:00:00+00:00" },
  "facets":  { "track": {"core": 40}, "eligibility": {"africa_based": 30}, "location_type": {}, "role_type": {} }
}
```

It does not include `jobs`, pagination or `source_status`. Response headers are
`Cache-Control: public, max-age=60, s-maxage=300` with a 5-minute server cache, version-bumped on
job, source or sync-run changes. Database failures return the same generic `503` with `no-store`.

## `GET /job/out/<id>`

Id only, never a URL. Responds 302 to the stored `http`/`https` apply URL with
`Cache-Control: no-store`. Returns 404 with `no-store` if the id is unknown, the job is not in the
public listing universe (active, role other than `Uncategorised`, at least one live `unchecked` or
`ok` posting), the stored URL is malformed or not http(s), or its `apply_url_status` has failed
validation. A link not yet checked is not a failure. Restricted eligibility stays redirectable
because the listing exposes those jobs when requested explicitly. For a job with multiple
postings, the listing's `source`/`is_affiliate` fields and this redirect both use the primary
posting: an active sighting over a gone one, then earliest `first_seen_at`, then lowest id. On a
successful redirect the API records one anonymous per-job per-UTC-day apply click with an atomic
upsert, skipping known bots by User-Agent; no IP, User-Agent or identifier is stored. Database
failures return the generic `503` JSON with `no-store`. The endpoint never fetches the target.

## Decisions recorded in issue #521

These answers update the contract and the frontend together; see PRD v5.0
(`docs/ndc-job-prd.md`, FR-L2, FR-C4, FR-E5, FR-K5) for the product requirements.

- **Experience level:** derived from titles by `classify_experience()`; stored as `experience_level`
  and filtered with the single-value `experience` param. No `mid` inference.
- **Posted within:** supported by `posted_within=24h|7d|30d` in API and UI.
- **Relevance sort:** supported with `sort=relevance` and non-empty `q`; the API uses FULLTEXT
  scoring. Without `q` it falls back to `newest`.
- **Salary display:** confirmed — show `From X` / `Up to X` when only one bound is known.
- **Role list:** frontend options come from `facets.role_type`, not a hardcoded enum;
  `Uncategorised` is never public.
- **Restricted eligibility:** explicit default-off UI toggle; API still hides Restricted unless
  `eligibility=restricted` is requested.

## Changes in v0.4

| Change | Code work |
|---|---|
| Database-backed `/job/api/jobs`, `/job/api/stats`, `/job/out/<id>`; stub removed | L11A / L12 |
| Affiliate disclosure from an explicit persisted source flag; affiliate URLs are never public | L11A |
| Tags are not searched by `q`; `LIKE` fallback is title/company only for short terms | L11A |
| Server-side 503 hides database details | L11A |

### Changes in v0.3

| Change | Code work |
|---|---|
| Redirect refuses links that failed validation | L12, and the stub if it serves `/job/out/` |
| Cache headers stated for `/jobs` | L11 |
| Admin declared outside this API | None |

## Proposed, not yet in effect

- **Remove `salary_desc` from launch (PRD section 10 excludes salary sorting).** Mixed currencies and
  pay periods make raw sorting misleading. It is not part of the launch API contract; the backend
  accepts it temporarily and it will be removed with the frontend in L15.
- **Tag search remains deferred.** `q` does not search tags.

## Alignment with the PRD

Field names and types here (`last_synced_at`, `source_status[].status` with `down`,
`eligibility_evidence` as a string) are authoritative and match the examples in
`docs/ndc-job-prd.md`; product behaviour lives in the PRD, wire shapes in this contract.

## Not built yet (L12 and later)

`/job/<slug>` server-rendered job pages.
