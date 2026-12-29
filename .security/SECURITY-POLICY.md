# Security scanning policy

This policy defines the blocking thresholds, suppression rules, accepted risks
and baseline process for the repository's security tooling. Configuration lives
in `.security/`, local scripts in `.security/scripts/`, and CI execution in
`.github/workflows/security.yml`.

The goal is to keep the existing security gates at least as strict as before,
fail closed when a scanner cannot run or its report is unusable, and require
explicit, reviewable documentation for any exception. No scanner or rule is
silenced automatically to make a build pass.

## Roles and ownership

- Repository maintainers own `.security/`, `.github/workflows/security.yml`,
  `.github/dependency-review-config.yml`, `.pre-commit-config.yaml` and the
  backend dependency exception file.
- The owner recorded for an exception is the GitHub login or maintainer role
  responsible for re-reviewing it by its expiry date. An exception without an
  owner and expiry date is invalid and must be rejected in review.
- Changes to scanner configuration, exceptions and this policy require a pull
  request review before merging. Removing or weakening a blocking check is a
  policy change, not a routine cleanup.

## Blocking thresholds

| Scanner / gate | Where it runs | Blocking condition | Configuration |
|---|---|---|---|
| Frontend lockfile and npm audit | `security.yml` → `frontend-npm-audit`; `scan-frontend.sh`; scheduled audit workflow | Any `lockfile-lint` failure, or any advisory at `AUDIT_FAIL_LEVEL` (default `moderate`: moderate, high, critical) as adjudicated by `scripts/audit-gate.mjs`. Registry outage/retry exhaustion fails closed. | `frontend/package-lock.json`, `scripts/audit-gate.mjs` |
| Backend pip-audit | `security.yml` → `backend-pip-audit`; `scan-backend.sh`; `backend/Makefile` `check-deps` | Any `pip check` failure or any vulnerability in `requirements.txt`, except reviewed IDs in `backend/pip-audit-ignore.txt`. | `backend/requirements.txt`, `backend/pip-audit-ignore.txt`; detailed rules in `docs/quality-gates.md` |
| Bandit | `security.yml` → `bandit`; `scan-backend.sh`; `backend/Makefile` `check-security` | Any Bandit finding in `backend/apps`, `backend/config`, `backend/scripts` after exclusions in config. | `.security/bandit.yaml` |
| Semgrep | `security.yml` → `semgrep`; `scan-all.sh` | Any unsuppressed `WARNING` or `ERROR` finding from `p/default` or project rules. `INFO`/note findings and in-source-suppressed findings are reported in SARIF without blocking. Scanner execution failure or missing/unparseable SARIF fails closed. | `p/default` + `.security/semgrep.yml` |
| Gitleaks | `security.yml` → `gitleaks`; `scan-all.sh`; pre-commit hook (advisory) | Any secret finding in git history not covered by a narrow documented allowlist. Missing/unparseable SARIF or non-zero scan error fails closed. | `.security/gitleaks.toml` |
| Trivy | `security.yml` → `trivy`; `scan-all.sh` | Any `HIGH` or `CRITICAL` vulnerability, secret or misconfiguration finding after `.security/trivyignore`. Non-zero exit fails closed. | `.security/trivy.yaml`, `.security/trivyignore` |
| OSV-Scanner | `security.yml` → `osv-scanner`; manual command | Deliberately an optional, non-blocking cross-check. `npm audit` and `pip-audit` are the authoritative dependency gates. Installation/checksum failures fail the job; an OSV scan finding/failure is reported in SARIF and does not fail the workflow. | Explicit lockfile list in workflow |
| Dependency Review | `security.yml` → `dependency-review` (PR and merge group) | Dependency changes at `moderate` or above, plus license rules in the action config. | `.github/dependency-review-config.yml` |
| CodeQL | `security.yml` → `codeql` | CodeQL analysis for `javascript-typescript` and `actions`; results publish to GitHub code scanning as a reporting-only gate (analysis failure fails the job, but there is no severity threshold that blocks on findings). | Workflow matrix, pinned CodeQL action |

Lower-severity informational findings must not block every build merely
because they are reported. They remain visible in SARIF/reports and are
triaged in normal review. A new blocking check must follow the baseline
process below before it can block existing code.

### Configuration exclusions that are intentional

- **Frontend/Backend dependency coverage:** dependency advisories remain
  authoritatively gated by `npm audit`, `pip-audit` and the OSV cross-check.
  Trivy skips generated/vendored output (`.venv`, `node_modules`, build output,
  caches, `staticfiles`) and migration directories; it configures no
  `skip-files`. Trivy scans project source, configuration, IaC and dependency
  manifests for vulnerabilities, secrets and misconfigurations, except that
  its built-in secret analyzer hard-skips lockfile filenames such as
  `package-lock.json`, `yarn.lock` and `Pipfile.lock`. Gitleaks owns credential
  scanning across dependency manifests: `.security/gitleaks.toml` vendors the
  v8.24.0 default rule set without the upstream global allowlist that excludes
  lockfiles, so `package-lock.json`, `requirements*.txt` and
  `pip-audit-ignore.txt` are scanned for committed credentials.
- **Bandit:** `.venv`, `staticfiles`, the explicit per-app migration
  directories, `tests` and `manage.py` are excluded because they are generated,
  vendored or test code not part of the runtime application. There are
  currently **no** global test-ID skips (`skips: []`); the previously present
  B104/B108 skips were removed because the current scan is clean without them.
- **Semgrep:** `.security/semgrep.yml` contains only narrow project rules; it
  does not duplicate or disable `p/default`.
- **Gitleaks:** the v8.24.0 detection rules are vendored without the upstream
  default allowlist, which path-excludes lockfiles and other manifests.
  Allowlisted paths are limited to generated/vendored output (`.venv`,
  `node_modules`, build output, caches, `staticfiles`, `graphify-out`).
  Dependency manifests, migration files and ignore-list files are intentionally
  scanned so credentials cannot bypass secret detection via a path exclusion.
  Regex allowlist entries are anchored to complete documented lines (currently
  only the public SonarCloud `sonar.projectKey` line), never a generic secret
  pattern. They are reviewed under "Accepted risks" below. Local gitignored
  environment files (for example `backend/.env.local`) are **not** allowlisted:
  CI and `scan-all.sh` run `gitleaks detect` against git history, where
  committed secrets must always be caught. A developer running
  `gitleaks detect --no-git` scans the working tree and may see their own local
  `.env.local`; treat that as expected local noise, never commit the file, and
  rotate any real credential that was exposed.

## Exceptions and suppression rules

1. **Fix first.** Upgrade the dependency, remove the risky pattern, or change
   the fixture/documentation so the scanner no longer matches.
2. **No broad suppression.** Do not disable a whole rule, exclude a whole
   source directory, or add a broad regex to make CI pass. Exclusions must be
   as narrow as the finding (specific ID, line, fingerprint or path).
3. **No automatic suppression.** A config allowlist entry, `# nosemgrep`,
   `# nosec`, `.trivyignore` entry or baseline entry requires a documented
   reason. Inline suppressions must include the reason next to the code.
4. **Exception record.** Every accepted exception must record:
   - scanner and finding ID/rule/fingerprint (or exact path/line for inline
     suppression);
   - impact and why the risk is acceptable or not reachable;
   - compensating control, if any;
   - owner (GitHub login or maintainer role);
   - justification and approval (maintainer/security reviewer in PR);
   - review/expiry date and removal condition.
5. **Expiry limits.** `pip-audit` entries follow `docs/quality-gates.md`
   (maximum 30 days and only when no fix exists and the code path is not
   reachable; maintainer approval required). Other scanner exceptions should
   have an expiry no later than 90 days out and must be re-reviewed before it
   passes. An expired exception is a failing gate in review and must be fixed
   or renewed with fresh justification.
6. **Scanner-specific storage:**
   - `pip-audit`: `backend/pip-audit-ignore.txt` (one ID per line; reason,
     owner and review date in the entry comment).
   - Trivy: `.security/trivyignore` (one ID per line with a reason/owner/review
     date comment; currently empty).
   - Bandit: inline `# nosec <id> # <reason>` on the exact line (the second
     `#` keeps reason words from being parsed as test IDs); no global test-ID
     skips.
   - Semgrep: inline `# nosemgrep` with a reason on the same line or an
     adjacent comment, plus the accepted-risk entry below. Do not use
     `.semgrepignore` to hide a finding; if a baseline is ever introduced it
     must follow `.security/baselines/README.md`.
   - Gitleaks: narrow `[allowlist]` entries in `.security/gitleaks.toml` with
     a comment; rotate any real secret immediately and purge history rather
     than allowlisting it.
7. **No weakening existing enforcement.** Existing gates and fail-closed
   behavior are preserved; exceptions are additive, reviewed records.

## Accepted risks and allowlist review

The following entries were reviewed at the time this policy was introduced.
They must be reviewed by the review date or sooner if the code/config changes.
If an entry is no longer needed, remove it; do not renew by default.

| Location | Entry / finding | Owner | Justification and impact | Review by |
|---|---|---|---|---|
| `frontend/client/index.html:44,51` | Semgrep `html.security.audit.missing-integrity.missing-integrity` suppression introduced by this PR on the favicon and canonical links | Frontend maintainers | The external `rel="icon"` image and first-party `rel="canonical"` URL are not executable/fetched subresources for which Subresource Integrity applies. The narrow suppressions preserve both links without adding ineffective `integrity` attributes. Introduced in this PR; maintainer/security review and approval must be recorded in the PR review before merge. | 2027-03-29 |
| `backend/apps/common/heartbeat.py:25` | Semgrep `python.lang.security.audit.dynamic-urllib-use-detected` (`# nosemgrep`) and Bandit B310 (`# nosec B310 # URL must start with https://`) suppressions introduced by this PR | Backend maintainers | URL comes from an environment variable and is validated to use `https://` before `urllib.request.urlopen`; only the monitoring heartbeat path is affected. Introduced in this PR; maintainer/security review and approval must be recorded in the PR review before merge. | 2027-03-29 |
| `backend/apps/common/upsert.py:40-42` | Bandit B608 (`# nosec B608 # identifiers are quoted model metadata`) suppression introduced by this PR on the quoted upsert SQL string | Backend maintainers | Table and column identifiers come from Django model metadata and are quoted with the database backend's `quote_name`; values remain parameterized placeholders. Introduced in this PR; maintainer/security review and approval must be recorded in the PR review before merge. | 2027-03-29 |
| `.security/gitleaks.toml` | Public `sonar.projectKey` line and generated/vendored paths | Repository maintainers | The only regex allowlist entry is anchored to the complete public SonarCloud project key line (not a credential). Dependency manifests, migrations and ignore-list files are scanned; only generated/vendored output is path-excluded. | 2027-03-29 |
| `.github/dependency-review-config.yml` | Dependency Review license exemption for `pkg:pypi/semgrep@1.190.0` (`LGPL-2.1-or-later`) | Repository maintainers | SAST security tooling used in CI and locally via `.security/scripts/scan-all.sh`, not shipped with the application. Exempted by PURL, so LGPL is not added to the allowed licenses; vulnerability checks still apply. Remove when Semgrep is no longer used or its license is allowed. Maintainer/security review and approval must be recorded in the PR review before merge. | 2027-03-29 |
| `.security/bandit.yaml` | No global test-ID skips; explicit migration paths and generated/vendored/test path exclusions | Backend maintainers | Runtime scan covers `apps`, `config`, `scripts`; excluded migration/generated/test paths are not runtime application code. | 2027-03-29 |
| `.security/trivyignore` | No entries | Repository maintainers | No accepted Trivy exceptions; any future entry needs ID, severity, reason, owner and expiry. | 2027-03-29 |
| `backend/pip-audit-ignore.txt` | No active entries | Backend maintainers | Follows the 30-day, no-fix/unreachable-code process in `docs/quality-gates.md`. Any entry needs reason, owner and review date. | 2027-03-29 |

## Baseline strategy

New blocking rules are baselined before enforcement so pre-existing findings
are triaged rather than silently suppressed. The baseline process is documented
in `.security/baselines/README.md` and requires exact fingerprint/content-hash
matching covering the matched code rather than path/line-only matching. There
is currently **no active baseline file**. The inline suppressions introduced
by this PR and recorded above include the Semgrep dynamic-urllib and Bandit B310
suppressions in `backend/apps/common/heartbeat.py`, and the Bandit B608
suppression in `backend/apps/common/upsert.py`. Baseline snapshots must never
contain secrets or be used as a substitute for fixing a finding.

## Reporting, response and required GitHub settings

- Semgrep, Gitleaks, Trivy and CodeQL publish SARIF to the GitHub Security tab.
  The frontend npm audit JSON report is uploaded as a workflow artifact.
  pip-audit, Bandit and Dependency Review report through job logs and check
  results. Missing or unparseable SARIF/reports fail their blocking job.
- If a real secret is reported, treat it as exposed: rotate/revoke it, remove
  it from the current tree, and purge it from history if required. Do not
  allowlist a real credential or open a bypass PR.
- Local environment files such as `backend/.env.local` are gitignored and never
  committed. They contain developer-local values and are intentionally outside
  the history-scanned surface; do not add them to `.security/gitleaks.toml`.
  If a history scan ever reports one, a real file was committed and must be
  handled by the secret response above, not by allowlisting the path.
- Branch protection should require the `Security` workflow's blocking jobs
  (`Frontend npm audit`, `Backend pip-audit`, `Bandit Python SAST`,
  `Semgrep SAST`, `Gitleaks secrets`, `Trivy filesystem scan`, and `CodeQL SAST`
  matrix results; `Dependency Review` on pull requests) and keep
  `OSV-Scanner cross-check` non-required. Remove retired check contexts such as
  `Comprehensive Quality Validation (security)` and
  `Security Scan / Security and Dependency Analysis` when updating branch
  protection so PRs do not wait on jobs that no longer exist. Repository
  settings must allow GitHub Actions and code scanning SARIF uploads
  (`security-events: write`). Keep `workflow_dispatch` and the scheduled
  security sweep enabled for manual and periodic detection.
  