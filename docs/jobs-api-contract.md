# Jobs API contract (v0.2)

Shared spec for the Django API (Task Plan L11) and the React listing (L15). Until L11 lands,
`backend/apps/catalog/stub_api.py` serves seed data that follows this contract exactly.

Base path: `/job/api`. Same origin everywhere (Vite proxy locally, Apache on the server). JSON only.

### How the client builds the URL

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
| `role_type` | csv of role names | Classifier role names from `facets.role_type`; `Uncategorised` is never returned |
| `location_type` | csv of `africa_remote,africa_onsite,international_remote` | |
| `eligibility` | csv of `africa_based,open_worldwide,unclear,restricted` | **Omitted = all except `restricted`.** The UI offers a default-off Restricted toggle; `restricted` only when asked for |
| `experience` | single value: `junior`, `senior`, `lead`, `unspecified` | Derived from title tokens by `classify_experience()`; empty/absent = no filter |
| `posted_within` | single value: `24h`, `7d`, `30d` | Based on `posted_at`; empty/absent = no filter |
| `sort` | `newest` (default), `closing_soon`, `salary_desc`, `relevance` | `relevance` needs a non-empty `q`; without `q` it falls back to `newest` |
| `page` | integer, default 1 | Clamped to 1..200 |
| `per_page` | integer, default 20 | Clamped to 1..50. Asking for 1000 returns 50 |

Each csv accepts at most 10 values. An unknown enum value (including `experience` or
`posted_within`), an unknown `sort`, or a non-integer `page`/`per_page` returns **400**
`{"error": "..."}`. Out-of-range numbers are clamped, not errors. Jobs with role `Uncategorised`
are never returned. `relevance` sorting without `q` is treated as `newest`, not an error.

The `q` scope is title, company and description (the `job_search_ft` FULLTEXT index; tags are not
indexed). The temporary `stub_api.py` also matches tags for local development until L11A adds tag
search to the real API.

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
- `stats.last_synced_at` is the newest complete successful run across sources. The client turns it
  into "5h ago" at render time.
- `source_status[].status` is `ok`, `degraded` or `down`. The page names any source that is not `ok`.
- `total_pages` is 0 when `total` is 0.

### Job

| Field | Type | Notes |
|---|---|---|
| `id` | number | |
| `slug` | string | |
| `page_path` | string | `/job/<slug>`, the server-rendered page. A plain link, not a SPA route |
| `apply_path` | string | `/job/out/<id>`, the tracked redirect. The only Apply target |
| `is_affiliate` | boolean | Show "Affiliate link" beside Apply when true |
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

## `GET /job/out/<id>`

Id only, never a URL. Responds 302 to the stored `http`/`https` apply URL, `no-store`; 404 if the
id is unknown or the stored URL is not http(s). Never fetches the target.

## Decisions recorded in issue #521

These answers update the contract and the frontend together; see PRD v5.0
(`docs/ndc-jobs-prd-v5_0.md`, FR-L2, FR-C4, FR-E5, FR-K5) for the product requirements.

- **Experience level:** derived from titles by `classify_experience()`; stored as `experience_level`
  and filtered with the single-value `experience` param. No `mid` inference.
- **Posted within:** supported by `posted_within=24h|7d|30d` in API and UI.
- **Relevance sort:** supported with `sort=relevance` and non-empty `q`; real API uses FULLTEXT
  scoring, stub uses a deterministic local score. Without `q` it falls back to `newest`.
- **Salary display:** confirmed — show `From X` / `Up to X` when only one bound is known.
- **Role list:** frontend options come from `facets.role_type`, not a hardcoded enum;
  `Uncategorised` is never public.
- **Restricted eligibility:** explicit default-off UI toggle; API still hides Restricted unless
  `eligibility=restricted` is requested.

## Not built yet (L12 and later)

`/job/<slug>` pages, `/job/api/stats`, `/job/health/freshness`.
