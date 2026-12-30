# Backend: Deduplication (L08B)

Nairobi DevOps Community · 30 December 2026
Implements GitHub issue #537 (`[L08B] Deduplication: same source, cross-source and ambiguous matches`), milestone "Phase L: Local build".
Companion documents: System Design v2.1 section 5, Task Plan v3.1 L8, PRD v4.1 section 7, Project Brief v2.1.

**Evidence labels:** **Proven** (covered by the test suite), **Pending** (deferred to L08C/L09 or a later decision).

---

## 0. Who this document is for (target audience)

This document is for contributors changing or reviewing the ingest dedupe stage.

| Audience | What to read |
|---|---|
| **Implementing L08C `sync_source`** | Sections 2, 4, 6, 7. Call `record_job()` once per processed record and use `DedupeResult` for counters/cache. |
| **Changing matching rules** | Sections 2, 3, 8, 9. Update the tests and the normative docs in the same PR. |
| **Reviewing a dedupe PR** | Sections 2, 5, 6, 8. Check rule precedence, transaction handling, and the test matrix. |
| **Admin / operations** | Sections 2.3, 7. Ambiguous matches appear in the existing Pending review queue. |

**Prerequisites:** Python 3.12, the backend virtualenv (`backend/.venv`), and MySQL 8 for the database tests. The dedupe stage is database-aware; the L08A pipeline remains pure.

---

## 1. Purpose

`backend/apps/ingest/dedupe.py` turns a `ProcessedJob` from the L08A pipeline into stored catalog records:

- `catalog.Company`
- `catalog.Job` (canonical job)
- `catalog.Posting` (one listing of a job on one source)

It enforces three rules:

1. **Same source:** a listing is identified by `(source, external_id)`. Seeing it again only refreshes its sighting fields.
2. **Cross-source:** a listing whose `dedup_key` matches an open job within 14 days attaches to that job as an additional posting. The first-inserted job keeps its page and fields.
3. **Ambiguous:** a listing with the same normalized title and company as an open job, but a different `country-or-remote` component, is never auto-merged. It is stored as a new job in `pending_review` for a human decision.

The stage does **not** write `SyncRun`, change `Source` health, enforce the fetch budget, or run expiry. Those belong to L08C/L08D/L09.

---

## 2. Rules and precedence

For each `ProcessedJob`, `record_job()` applies these checks in order:

| Order | Check | Outcome |
|---|---|---|
| 1 | Existing `Posting` with the same `(source, external_id)` | `SAME_SOURCE`: update `last_seen_at`, reset `missing_runs = 0`, clear `gone_at`. No new job or posting. |
| 2 | Existing open `Job` with the same `dedup_key` and `created_at >= now - 14 days` | `EXACT_MATCH`: create a new `Posting` attached to the existing job. Do not modify the job. |
| 3 | Open job for the same normalized company with the same normalized title but a different `dedup_key` inside the window | `AMBIGUOUS`: create a new `Job(status=pending_review)` and its `Posting`. Never attach to the candidate. |
| 4 | No match | `NEW`: create a new `Job(status=pending_review)`, its `Company` if needed, and its `Posting`. |

Precedence matters: an exact match wins over an ambiguous candidate. A same-source repeat never re-enters cross-source matching, even if the source later changes the title or location for that `external_id`.

### 2.1 Same-source rule

- Database guard: `Posting` unique constraint `posting_source_external_uniq` on `(source, external_id)`.
- Repeat sighting updates only:
  - `last_seen_at = now`
  - `missing_runs = 0`
  - `gone_at = None`
- It preserves `first_seen_at`, the canonical `Job`, and all posting URLs/payload fields.
- This is the idempotency mechanism: running the same fixture twice creates zero new jobs and zero new postings.

### 2.2 Cross-source rule

- `dedup_key = sha256(normalized title | normalized company | country-or-remote)`, computed by `apps.ingest.pipeline.compute_dedup_key()`.
- `normalized` here means lowercase with whitespace collapsed and trimmed (`normalize_dedup_component`). `country-or-remote` maps known cities to their country (for example `Nairobi, Kenya` and `Kenya` both become `kenya`) and falls back to `remote` or `unknown`.
- The 14-day window is anchored on the existing job's **`created_at`** (the first-inserted time), not on `posted_at`. The boundary is **inclusive**: `created_at >= now - timedelta(days=14)` matches; one second older does not.
- Only jobs in `pending_review` or `active` are candidates. `rejected`, `expired` and `archived` jobs are never matched.
- If more than one exact candidate exists, the earliest `created_at` (then lowest primary key) wins, preserving the first-inserted job's page.
- The new posting records the new source and `external_id`; the canonical job's title, company, description, slug, status and other fields are left untouched.

### 2.3 Ambiguous rule

- After no exact match, candidate jobs are limited to the same normalized `Company`, open statuses (`pending_review`, `active`), and the same 14-day window.
- A candidate is ambiguous when its normalized title equals the incoming normalized title and its `dedup_key` differs. Because the company and title components match, a different key means the `country-or-remote` component differs (for example Kenya vs Germany).
- The incoming record is stored as a separate new job with `status=pending_review` and its own posting. The existing job is not changed.
- A warning is logged with the source slug, external ID, and candidate job IDs. It does not log descriptions, URLs, or raw payloads.
- The new job appears in the existing **Pending review** admin queue (`PendingJobAdmin`) and can be approved or rejected through `apps.catalog.moderation`.
- Ambiguity is deliberately conservative: title comparison uses the same lowercase/whitespace normalization as the dedup key, not fuzzy matching or punctuation stripping. A different company or a different title is not ambiguous and follows the `NEW` path.

---

## 3. Matching components

### 3.1 Shared normalization

`apps.ingest.pipeline` exposes:

- `normalize_dedup_component(text)` — lowercase, trim, collapse internal whitespace. Used for the title and company components of `dedup_key`, for `Company.normalized_name`, and for ambiguity title comparison.
- `country_or_remote(location, is_remote)` — canonical location component used by `compute_dedup_key()`.
- `compute_dedup_key(title, company, location, is_remote)` — builds the 64-character SHA-256 key.

Do not use `apps.ingest.classify`'s title normalizer for dedupe: it has different punctuation rules and would drift from the stored `dedup_key`.

### 3.2 Company identity

`Company.normalized_name` is unique and uses `normalize_dedup_component(company_name)`. The first-inserted display name is kept; later sightings reuse the row.

`_get_or_create_company()` locks the existing company row with `select_for_update()`. If the row is absent, it creates it inside a nested savepoint; a concurrent creator's `IntegrityError` is caught and the newly created row is re-read under lock.

---

## 4. Module API

`backend/apps/ingest/dedupe.py`:

```python
MATCH_WINDOW = timedelta(days=14)
MATCHABLE_STATUSES = (Job.Status.PENDING_REVIEW, Job.Status.ACTIVE)

class DedupeAction(StrEnum):
    SAME_SOURCE = "same_source"
    EXACT_MATCH = "exact_match"
    AMBIGUOUS = "ambiguous"
    NEW = "new"

@dataclass(frozen=True)
class DedupeResult:
    action: DedupeAction
    job: Job
    posting: Posting
    created_job: bool
    created_posting: bool
    ambiguous_with: tuple[int, ...] = ()

def record_job(
    processed: ProcessedJob,
    source: Source,
    *,
    now: datetime | None = None,
    raw_payload: dict[str, object] | None = None,
) -> DedupeResult: ...
```

- `now` defaults to `timezone.now()`; tests inject it for deterministic window assertions. It is used for `last_seen_at`, `first_seen_at`, and a new job's `created_at`.
- `raw_payload` is optional. When supplied, `Posting.raw_payload` stores it and `payload_hash` is the SHA-256 of canonical sorted JSON. When omitted, `payload_hash` is `""` and `raw_payload` is `None`.
- `record_job()` owns one short `transaction.atomic()` block. It retries once on `IntegrityError` (the expected same-source race). Unexpected errors propagate to the caller.

---

## 5. Field mapping

| Target | Source / rule |
|---|---|
| `Company.name` | `processed.company_name` (first-inserted display name) |
| `Company.normalized_name` | `normalize_dedup_component(processed.company_name)` |
| `Job.company` | resolved `Company` |
| `Job.company_name` | `processed.company_name` |
| `Job.title` | `processed.title` |
| `Job.description` | `processed.description` (plain text from L08A) |
| `Job.role_type` | `processed.role_type` |
| `Job.track` | `processed.track` or `Job.Track.CORE` for `Uncategorised` |
| `Job.experience_level` | `processed.experience_level` |
| `Job.location_type` | `processed.location_type` |
| `Job.location_detail` | `processed.location or ""` |
| `Job.eligibility` / `Job.eligibility_evidence` | `processed.eligibility`, `processed.eligibility_evidence` |
| `Job.salary_min` / `Job.salary_max` | `processed.salary_min`, `processed.salary_max` |
| `Job.salary_currency` / `Job.salary_period` | `processed.salary_currency or ""`, `processed.salary_period or ""` |
| `Job.tags` | `processed.tags` |
| `Job.status` | `Job.Status.PENDING_REVIEW` for new and ambiguous jobs |
| `Job.dedup_key` | `processed.dedup_key` |
| `Job.posted_at` | `processed.posted_at` |
| `Job.slug` | generated once by `Job.save()`; never overwritten by dedupe |
| `Job.created_at` | supplied `now` |
| `Posting.job` | matched or newly created job |
| `Posting.source` | passed `Source` |
| `Posting.external_id` | `processed.external_id` |
| `Posting.source_url` / `Posting.apply_url` | `processed.url` (only one URL exists in the current contract) |
| `Posting.apply_url_status` | model default `unchecked` |
| `Posting.payload_hash` | SHA-256 of canonical JSON when `raw_payload` supplied, else `""` |
| `Posting.raw_payload` | supplied `raw_payload` or `None` |
| `Posting.first_seen_at` | `now` on creation; never changed on repeat |
| `Posting.last_seen_at` | `now` on creation and repeat |
| `Posting.missing_runs` | `0` on creation and repeat |
| `Posting.gone_at` | `None` on creation and repeat |

No migration is required for L08B: `Posting`'s unique constraint, `Job.dedup_key` and its index, `Company.normalized_name`, and the status choices already exist in migration `0001_initial`.

---

## 6. Transactions, concurrency and integrity

- **Per-record transaction.** `record_job()` wraps one record in `transaction.atomic()`. Callers should not hold a long batch transaction; L08C should catch unexpected per-record errors so one record does not fail the batch.
- **Same-source race.** Two workers inserting the same `(source, external_id)` collide on `posting_source_external_uniq`. The losing transaction rolls back, `record_job()` retries once, and the retry finds the winning posting and takes the `SAME_SOURCE` path.
- **Cross-source race.** Matching for the same normalized company is serialized by locking the `Company` row before exact/ambiguous lookup. Concurrent sources for the same role therefore converge on one canonical job and two postings.
- **Lock order.** The same-source posting lookup happens before company locking; the company lock is acquired before job/posting writes. Keep this order when extending the module to reduce deadlock risk.
- **Company creation race.** The nested savepoint around `Company.objects.create()` catches a duplicate-normalized-name `IntegrityError`, then re-reads the row with `select_for_update()`.
- **No unique `Job.dedup_key`.** Multiple jobs may legitimately share a key outside the window or after an ambiguous/rejected decision. Dedupe must not assume global uniqueness; it filters by window, status and deterministic order.
- **ORM only.** No raw SQL or string-built queries. Input fields have already been validated by L08A and bounded by the model/schema contracts.
- **Provenance.** Every source listing remains its own `Posting`; cross-source attachment never deletes or merges postings.

---

## 7. Integration and operations

### L08C `sync_source`

L08C should, for each record:

1. Run `pipeline.process(normalized_job, source.slug)`.
2. Skip/record rejections without calling dedupe.
3. Call `record_job(processed, source, now=run_time, raw_payload=...)` inside per-record error handling.
4. Use `DedupeResult.action` and `created_job` / `created_posting` for `SyncRun` counters.
5. Bump the cache version when a job or posting changed; `Job` creation already triggers the existing post-save cache bump, while posting-only `EXACT_MATCH` updates need L08C's explicit bump (`created_posting` is true).
6. Keep `SyncRun`, source health, anomaly checks and expiry in L08C/L08D/L09.

### L09 expiry interaction

L09 increments `missing_runs` for absent postings and sets `gone_at`/expiry. When a posting is seen again, L08B resets `missing_runs` to `0` and clears `gone_at`, so a returning listing is not treated as simultaneously present and gone.

### Admin workflow

Ambiguous and new jobs both enter `pending_review` and appear in the existing **Pending review** queue. A human can approve or reject the new job; the existing candidate job is never auto-merged. There is no merge UI in L08B; if merge tooling is needed, track it separately.

### Cache and API

Pending jobs are not public. Cross-source attachment changes only posting provenance and does not alter public job fields. No API contract change is required.

---

## 8. Test matrix

`backend/tests/test_dedupe.py` uses MySQL 8 and covers:

- same-source repeat updates `last_seen_at`, resets `missing_runs`, clears `gone_at`, preserves `first_seen_at` and canonical job fields;
- running the same fixture twice creates no duplicate jobs or postings;
- cross-source exact match attaches a second posting to the first job and preserves the first-inserted page/fields;
- 14-day boundary is inclusive; one second older creates a new job;
- earliest exact candidate wins when multiple open jobs share a key;
- company normalization reuses one `Company`;
- ambiguous same-title/company different-location creates a separate `pending_review` job and never attaches to the candidate;
- normalized-title ambiguity and false-positive guards (different company or title);
- exact match takes precedence over an ambiguous candidate;
- ambiguity outside the 14-day window follows the new-job path;
- rejected/expired/archived jobs are not match candidates;
- `Uncategorised` jobs map to the model's default track;
- optional raw payload hash is stored;
- concurrent cross-source and same-source calls converge on one job/posting.

`backend/tests/test_ingest_pipeline.py` covers the shared normalization helpers and the pure dedup-key behaviour.

Run the focused suite with:

```bash
cd backend
.venv/bin/pytest tests/test_dedupe.py tests/test_ingest_pipeline.py -q
```

The full gate is `make gate` in `backend/`.

---

## 9. Decisions and known limits

| Topic | Current decision / limit |
|---|---|
| 14-day anchor | `Job.created_at` (first-inserted time), inclusive boundary. |
| Ambiguity definition | Same normalized title + same normalized company + different `country-or-remote` component, within window and open statuses. Not fuzzy matching. |
| Ambiguous storage | New `Job(status=pending_review)` + posting; never attach to the existing job. |
| New job status | `pending_review` (existing model default). Auto-publish policy is not part of L08B. |
| Matchable statuses | `pending_review`, `active`; rejected/expired/archived excluded. |
| Repeat sighting fields | `last_seen_at`, `missing_runs`, `gone_at`; URLs and payload are not refreshed. |
| Ambiguity reason | Not persisted; structured warning log only. A future admin requirement may add an expand-only field. |
| URLs | `source_url` and `apply_url` both use the single `ProcessedJob.url` available today. |
| Uncategorised track | Falls back to `Job.Track.CORE`; `role_type=Uncategorised` keeps it non-public. |
| Merge tooling | Out of scope. |

If any decision changes, update this document, the matching tests, and the dedupe sections of `docs/system-design.md`, `docs/ndc-job-prd.md` and `docs/project-brief.md` together.
