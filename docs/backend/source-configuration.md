# Backend: Source configuration — one YAML file per source (L07A)

Nairobi DevOps Community · 27 December 2026
Implements GitHub issue #533 (`[L07A] Source configuration`), milestone "Phase L: Local build".
Companion documents: System Design v2.1 section 5, Task Plan v3.1 L7, PRD v4.1 section 7.

**Evidence labels:** **Proven** (observed in our own output), **Pending** (designed, not yet observed), **Unverified** (from general knowledge).

---

## 0. Who this document is for (target audience)

This document is written for **contributors** who want to add, change, or remove a job source on the backend.

| Audience | What to read |
|---|---|
| **Adding a new source** | Sections 1, 3, 4, 6. You only need to create one YAML file — no Python changes for common kinds. |
| **Editing an existing source** | Sections 2, 3, 6. Edit `backend/sources/<slug>.yml`, then run `sync_sources --check` and `sync_sources`. |
| **Reviewing a source PR** | Sections 1, 3, 5, 8. Verify the schema validates, health fields are untouched, and `--check` passes in CI. |
| **Troubleshooting loads** | Sections 5, 7, 9. The loader, robots recording, and the quality gate. |
| **Extending the loader/schema** | All sections, plus `backend/apps/sources/schemas.py` and `backend/apps/sources/management/commands/sync_sources.py`. |

**Prerequisites:** Python 3.12, the backend virtualenv (`backend/.venv`), Django settings loaded (`DJANGO_SETTINGS_MODULE=config.settings.local`). MySQL is only needed for the command (DB-backed) tests — schema validation and `--check` work without it.

---

## 1. Purpose

Adding a new job source is described by exactly one YAML file in
`backend/sources/<slug>.yml`. For the common kinds (RSS, Greenhouse, Lever,
Ashby, …) no custom collector or pipeline adapter is required *once a generic
collector exists that reads these configs*. This PR (L07A, issue #533) builds
the foundation: the validated schema, the YAML files for the two launch
sources, and the `sync_sources` loader that syncs source metadata into the
`catalog.Source` table. A collector that consumes the YAML to fetch and map
jobs is a follow-on (L07C and later).

The `catalog.Source` database table holds runtime/health fields; the YAML holds
how to fetch and map the response. A validated loader (`sync_sources`) syncs
the YAML into the `Source` row without ever overwriting health fields.

## 2. Where each field lives

| Field | Lives in | Synced by loader? | Notes |
|---|---|---|---|
| `slug` | DB + YAML | lookup key | unique across files |
| `name`, `kind`, `runner` | DB + YAML | yes | `kind`/`runner` must match `Source.Kind`/`Source.Runner` |
| `daily_fetch_limit`, `freshness_limit_hours` | DB + YAML | yes | fetch budget + freshness SLO |
| `complete_snapshot` | DB + YAML | yes | `false` for rolling RSS feeds |
| `affiliate` | DB (`is_affiliate`) + YAML | yes | explicit opt-in for the public "Affiliate link" disclosure; defaults to `false` |
| `attribution`, `terms_url` | DB + YAML | yes | display + legal |
| `urls`, `response_key`, `field_map`, `schedule`, `affiliate_url` | YAML only | no | how to fetch and map the response; `affiliate_url` is homepage metadata and never proves affiliation or appears in public JSON |
| `enabled`, `health`, `last_success_at`, `robots_checked_at`, `robots_result` | DB only | **never** | runtime/health, owned by the collector |

The loader intentionally never writes the health/runtime fields so a bad config sync can never corrupt a source's observed health.

## 3. Schema

Defined in `backend/apps/sources/schemas.py` as a Pydantic v2 `SourceConfig` model. Every file is validated before any fetch; an invalid file fails loudly at load time and in CI.

Key validation rules:

- `slug` — lowercase alphanumeric with single hyphens (e.g. `remotive`).
- `kind` — one of `api_json`, `rss`, `greenhouse`, `lever`, `ashby`, `jsonld`, `html_selectors`, `playwright`.
- `runner` — `cpanel` or `actions`.
- `urls` — non-empty list of absolute http(s) URLs.
- `response_key` — required when `kind == api_json`; the key in the JSON response holding the job list.
- `schedule` — non-empty cron expression.
- `daily_fetch_limit` / `freshness_limit_hours` — must be `>= 0`.
- `affiliate` — boolean, defaults to `false`; persisted as `source.is_affiliate` for the API's disclosure flag.
- Duplicate slugs across files are rejected.

## 4. The launch sources

Two source files were created in `backend/sources/`:

### `backend/sources/remotive.yml`

```yaml
slug: remotive
name: Remotive
kind: api_json
runner: cpanel
schedule: "0 8,13,18 * * *"
daily_fetch_limit: 4
freshness_limit_hours: 9
urls:
  - "https://remotive.com/api/remote-jobs"
response_key: jobs
field_map:
  title: title
  company: company_name
  location: candidate_required_location
  url: url
  description: description
  posted_at: publication_date
complete_snapshot: true
attribution: "via Remotive"
affiliate: true
affiliate_url: "https://remotive.com/"
terms_url: "https://remotive.com/terms"
robots_result: "allowed"
```

- `daily_fetch_limit: 4` — Remotive's published cap; the scheduler may use only 3 (1 fetch reserved for retry/manual per the fetch-budget rule).
- `complete_snapshot: true` — jobs expire by absence.
- `affiliate: true` — explicit disclosure flag for outbound posting links; `affiliate_url` alone never sets it.

### `backend/sources/weworkremotely.yml`

```yaml
slug: weworkremotely
name: We Work Remotely
kind: rss
runner: cpanel
schedule: "0 6,12,18 * * *"
daily_fetch_limit: 12
freshness_limit_hours: 7
urls:
  - "https://weworkremotely.com/remote-jobs.rss"
complete_snapshot: false
attribution: "via We Work Remotely"
affiliate_url: "https://weworkremotely.com/"
terms_url: "https://weworkremotely.com/terms"
robots_result: "allowed"
```

- `kind: rss`, `complete_snapshot: false` — RSS is a rolling-window feed; jobs never expire by absence.

## 5. The loader: `sync_sources`

`backend/apps/sources/management/commands/sync_sources.py`

```bash
# Validate every source file and upsert into the Source table
python manage.py sync_sources

# CI dry-run: validate all files, write nothing, exit non-zero on error
python manage.py sync_sources --check

# Also record each source's robots.txt check (robots_result + robots_checked_at)
python manage.py sync_sources --record-robots

# Use a different sources directory
python manage.py sync_sources --sources-dir /path/to/sources
```

Behaviour:

1. Reads every `*.yml` / `*.yaml` in `backend/sources/` (sorted).
2. Parses YAML and validates each against `SourceConfig`.
3. Detects duplicate slugs across files.
4. On a **config error** (bad YAML, schema violation, duplicate slug): prints
   all errors, raises `CommandError`, performs **no writes**.
5. Otherwise: upserts every source row in a single database transaction
   (`update_or_create`, writing only the non-health fields), then reports
   created/updated per source. A database failure partway through rolls back
   the whole batch, so sources are never left half-committed.

The command accepts `--check` for CI so a malformed config fails the gate
before any fetch happens — satisfying the acceptance criterion *"A malformed
config is rejected before any fetch"*.

## 6. Contributor guide: adding / editing / removing a source

The acceptance criterion for L07A: **adding a generic-kind source needs only a YAML file.** No collector code, no pipeline code, no migration.

### 6.1 Add a new source

1. Create `backend/sources/<new-slug>.yml` (slug lowercase alphanumeric with single hyphens, e.g. `wellfound`).
2. Fill in the schema fields from section 3. Copy the shape of `remotive.yml` (api_json) or `weworkremotely.yml` (rss) as a template.
3. Validate without writing anything:

   ```bash
   DJANGO_SETTINGS_MODULE=config.settings.local \
   python manage.py sync_sources --check
   ```

   This exits non-zero on any error (invalid YAML, unknown kind, missing `urls`, duplicate slug, …) and performs no writes.
4. Upsert into the `Source` table:

   ```bash
   DJANGO_SETTINGS_MODULE=config.settings.local \
   python manage.py sync_sources
   ```

   The row is created with `health=ok`, `enabled=true`. Health/runtime fields (`health`, `last_success_at`, `robots_checked_at`, `robots_result`) are never touched by a normal sync.

### 6.2 Edit an existing source

1. Edit `backend/sources/<slug>.yml`.
2. Run `sync_sources --check`, then `sync_sources`. The loader updates the row in place; no duplicate rows are created because `slug` is unique.

### 6.3 Remove a source

1. Delete `backend/sources/<slug>.yml`.
2. Run `sync_sources`. The loader only creates/updates rows present in YAML; it does **not** delete `Source` rows (a source may still have historical postings). Deactivate it manually if needed:

   ```bash
   DJANGO_SETTINGS_MODULE=config.settings.local \
   python manage.py shell -c "
   from apps.catalog.models import Source
   Source.objects.filter(slug='<slug>').update(enabled=False)
   "
   ```

### 6.4 Pull-request checklist (for reviewers)

- [ ] New/edited YAML validates with `sync_sources --check` (CI gate).
- [ ] `slug` is lowercase alphanumeric with single hyphens and unique across files.
- [ ] `kind` is one of `api_json`, `rss`, `greenhouse`, `lever`, `ashby`, `jsonld`, `html_selectors`, `playwright`.
- [ ] `runner` is `cpanel` or `actions`.
- [ ] `response_key` is present when `kind == api_json`.
- [ ] `urls` is non-empty.
- [ ] `sync_sources` does not overwrite pre-set health fields (see test `test_sync_sources_never_overwrites_health_fields`).
- [ ] `affiliate` is only `true` when outbound posting links genuinely carry an affiliate relationship.
- [ ] `ruff check`, `ruff format --check`, and `mypy --strict` pass.
- [ ] `docs/backend/source-configuration.md` updated if the schema changed.

## 7. Recording robots.txt checks

For each launch source, `terms_url` is stored on the YAML as metadata, and
`robots_result` is populated by actually fetching `robots.txt`. Run:

```bash
python manage.py sync_sources --record-robots
```

to fetch each source's `robots.txt` and record `robots_checked_at` +
`robots_result` on the `Source` row. Network failures are recorded as an error
string so the check attempt is still reflected; the command never fails on a
robots problem.

**No live terms-page check is performed.** `terms_url` is stored as-is for
reference/auditing only; `--record-robots` checks `robots.txt`, not the terms
page.

## 8. Tests

`backend/tests/test_sync_sources.py` covers:

- valid config loads; RSS requires no `response_key`
- unknown `kind` rejected; missing required field rejected
- `api_json` without `response_key` rejected; empty `urls` rejected
- duplicate slug across files rejected
- `sync_sources` creates/updates `Source` rows without duplicating
- `sync_sources` never overwrites pre-set health/runtime fields
- `sync_sources --check` writes nothing to the DB
- invalid YAML rejected with a loud `CommandError`
- `--record-robots` stores `robots_result` and `robots_checked_at`

The schema tests run without a database; the command tests need MySQL (the project gate runs them in CI).

## 9. Quality gate

Run from `backend/`:

```bash
make gate   # lint, typecheck, check-migrations, test, check-deps, check, check-deploy
```

Relevant checks for this work:

- `ruff check` / `ruff format --check` — clean (**Proven**)
- `mypy --strict` on `apps/sources/` and `tests/test_sync_sources.py` — clean (**Proven**)
- `manage.py makemigrations --check --dry-run` — no model change needed, so no new migration (**Proven**)
- `scripts/check_migrations.py` — expand-only OK (**Proven**)
- `manage.py sync_sources --check` on the real `sources/` dir — both launch files valid (**Proven**)

## 10. Blockers and dependencies

Issue #533 is `status: blocked` until its own blockers close:

| Blocker | Issue | State |
|---|---|---|
| `S16` wheel compatibility on cPanel host before locking deps | #510 | resolved locally for PyYAML/pydantic/httpx; pending formal close |
| `L04` Models and migrations | #525 | done — `Source` table already exists |

Finishing L07A unblocks `L07C` (Remotive collector), which is blocked by `L07A` and `L07B`.

## 11. Files changed

| File | Purpose |
|---|---|
| `backend/apps/sources/schemas.py` | Pydantic v2 source-config schema |
| `backend/apps/sources/management/commands/sync_sources.py` | `sync_sources` management command |
| `backend/sources/remotive.yml` | Launch source: Remotive |
| `backend/sources/weworkremotely.yml` | Launch source: We Work Remotely |
| `backend/tests/test_sync_sources.py` | Schema + command tests |
| `backend/requirements.in` / `requirements.txt` | Added httpx, pydantic, PyYAML (wheel-checked) |
