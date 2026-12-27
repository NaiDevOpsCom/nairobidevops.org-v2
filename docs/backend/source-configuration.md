# Backend: Source configuration — one YAML file per source (L07A)

Nairobi DevOps Community · 27 December 2026
Implements GitHub issue #533 (`[L07A] Source configuration`), milestone "Phase L: Local build".
Companion documents: System Design v2.1 section 5, Task Plan v3.1 L7, PRD v4.1 section 7.

**Evidence labels:** **Proven** (observed in our own output), **Pending** (designed, not yet observed), **Unverified** (from general knowledge).

---

## 1. Purpose

Adding a new job source must **never** touch pipeline or collector code. Each source is described by exactly one YAML file in `backend/sources/<slug>.yml`. For the common kinds (RSS, Greenhouse, Lever, Ashby, …) no custom adapter is required at all.

The `catalog.Source` database table holds runtime/health fields; the YAML holds how to fetch and map the response. A validated loader (`sync_sources`) syncs the YAML into the `Source` row without ever overwriting health fields.

## 2. Where each field lives

| Field | Lives in | Synced by loader? | Notes |
|---|---|---|---|
| `slug` | DB + YAML | lookup key | unique across files |
| `name`, `kind`, `runner` | DB + YAML | yes | `kind`/`runner` must match `Source.Kind`/`Source.Runner` |
| `daily_fetch_limit`, `freshness_limit_hours` | DB + YAML | yes | fetch budget + freshness SLO |
| `complete_snapshot` | DB + YAML | yes | `false` for rolling RSS feeds |
| `attribution`, `terms_url` | DB + YAML | yes | display + legal |
| `urls`, `response_key`, `field_map`, `schedule`, `affiliate_url` | YAML only | no | how to fetch and map the response |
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
affiliate_url: "https://remotive.com/"
terms_url: "https://remotive.com/terms"
robots_result: "allowed"
```

- `daily_fetch_limit: 4` — Remotive's published cap; the scheduler may use only 3 (1 fetch reserved for retry/manual per the fetch-budget rule).
- `complete_snapshot: true` — jobs expire by absence.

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
4. On any error: prints all errors, raises `CommandError`, performs **no writes**.
5. Otherwise: `Source.objects.update_or_create(slug=..., defaults={...})` writing only the non-health fields, then reports created/updated per source.

The command accepts `--check` for CI so a malformed config fails the gate before any fetch happens — satisfying the acceptance criterion *"A malformed config is rejected before any fetch"*.

## 6. Adding a new source (the acceptance criterion)

To add a generic-kind source, create only `backend/sources/<new-slug>.yml` following the schema in section 3, then run:

```bash
python manage.py sync_sources --check    # validate, no writes
python manage.py sync_sources            # upsert into the Source table
```

No collector code, no pipeline code, no migration is required for common kinds. The source row is created with `health=ok`, `enabled=true`, and the loader never touches its health fields.

## 7. Recording robots.txt and terms checks

For each launch source, `terms_url` and a `robots_result` are stored on the YAML. Run:

```bash
python manage.py sync_sources --record-robots
```

to fetch each source's `robots.txt` and record `robots_checked_at` + `robots_result` on the `Source` row. Network failures are recorded as an error string so the check is still reflected; the command never fails on a robots problem.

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
