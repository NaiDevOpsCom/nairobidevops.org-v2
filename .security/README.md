# Centralized security configuration

This directory is the single home for repository security scanner configuration
and local security scan entry points. Workflows stay in `.github/workflows/`;
they reference these files explicitly instead of keeping inline copies.

- Security policy, thresholds, exceptions and baseline rules:
  [SECURITY-POLICY.md](SECURITY-POLICY.md)
- Baseline strategy: [baselines/README.md](baselines/README.md)

## Layout

```text
.security/
├── README.md
├── SECURITY-POLICY.md
├── semgrep.yml
├── requirements-semgrep.in
├── requirements-semgrep.txt
├── gitleaks.toml
├── bandit.yaml
├── trivy.yaml
├── trivyignore
├── scripts/
│   ├── scan-frontend.sh
│   ├── scan-backend.sh
│   └── scan-all.sh
├── tools/
│   └── lockfile-lint/
└── baselines/
    └── README.md
```

`backend/pip-audit-ignore.txt` intentionally stays beside the backend
requirements it applies to, and `.github/dependency-review-config.yml` stays in
`.github/` because the Dependency Review action requires it there. Those are
policy artifacts for their owning scanners, not scanner configuration files.

## Scanner-to-directory matrix

| Scanner | Config / policy | Scope and directories | CI job | Local command |
|---|---|---|---|---|
| `lockfile-lint` + `npm audit` | `scripts/audit-gate.mjs` + frontend manifests | `frontend/package.json`, `frontend/package-lock.json`; install `lockfile-lint` from the standalone `.security/tools/lockfile-lint/` lockfile, never from `frontend/node_modules` | `security.yml` → `frontend-npm-audit` | `.security/scripts/scan-frontend.sh` |
| `pip-audit` | `backend/requirements*.txt`, `backend/pip-audit-ignore.txt` | Backend Python dependencies | `security.yml` → `backend-pip-audit` | `.security/scripts/scan-backend.sh` |
| Bandit | `.security/bandit.yaml` | `backend/apps`, `backend/config`, `backend/scripts` (excludes `.venv`, `staticfiles`, `tests`, explicit migration directories, `manage.py`) | `security.yml` → `bandit` | `.security/scripts/scan-backend.sh` |
| Semgrep | `p/default` + `.security/semgrep.yml` | Whole repository: frontend TypeScript/React, backend Python, YAML and GitHub Actions | `security.yml` → `semgrep` | `.security/scripts/scan-all.sh` |
| Gitleaks | `.security/gitleaks.toml` | Full git history (CI and local default) with vendored v8.24.0 rules (no upstream manifest allowlist) and a narrow path allowlist for generated/vendored output; dependency manifests, migrations and ignore-list files are scanned | `security.yml` → `gitleaks` | `.security/scripts/scan-all.sh` |
| Trivy | `.security/trivy.yaml`, `.security/trivyignore` | Repository filesystem: vulnerability, secret and misconfiguration scanners; skips generated/vendored output and migrations, no `skip-files`; built-in secret analyzer skips lockfile filenames, so Gitleaks covers manifest credentials while Trivy covers requirements files and other source/config/IaC | `security.yml` → `trivy` | `.security/scripts/scan-all.sh` |
| OSV-Scanner | No standalone config; explicit lockfiles | `frontend/package-lock.json`, `backend/requirements.txt` | `security.yml` → `osv-scanner` (optional cross-check) | See command below |
| Dependency Review | `.github/dependency-review-config.yml` | Dependency changes in PRs / merge groups | `security.yml` → `dependency-review` | Hosted action; no local equivalent |
| CodeQL | Workflow matrix | `javascript-typescript` and `actions` | `security.yml` → `codeql` | GitHub CodeQL; hosted analysis |

## Tool versions and installation

CI installs pinned versions: Node 22, Python 3.12, Semgrep 1.190.0 (from the
committed hash-locked `.security/requirements-semgrep.txt`), Gitleaks 8.24.0
(checksum-verified release archive), Trivy 0.70.0 (via `aquasecurity/setup-trivy`
pinned to a commit SHA), OSV-Scanner 2.8.1 (checksum-verified release binary),
and Backend tools from `backend/requirements-dev.txt` (Bandit 1.9.4,
pip-audit 2.10.1, hash-pinned). `lockfile-lint` is installed from the committed
tool lockfile in `.security/tools/lockfile-lint/` with integrity hashes rather
than from the frontend lockfile under validation. Third-party GitHub Actions
are pinned to reviewed commit SHAs.

### Local prerequisites

Scripts run from the repository root (they resolve the root from their own path
when invoked from elsewhere), check required directories/tools before scanning,
write reports only to a temporary directory or `SECURITY_REPORT_DIR` (never
into the repository), and exit non-zero if a scan fails or is incomplete.

- **Node.js 22 + npm** for `scan-frontend.sh`, plus a standalone
  `lockfile-lint@5.1.1` matching the major declared in `frontend/package.json`.
  Install it independently of the project lockfile, for example:
  `(cd .security/tools/lockfile-lint && npm ci --ignore-scripts --no-audit --no-fund)`
  then add `.security/tools/lockfile-lint/node_modules/.bin` to `PATH`, or
  `npm install --global --ignore-scripts lockfile-lint@5.1.1`. Do not use
  `frontend/node_modules/.bin/lockfile-lint`; the script rejects that path
  because the project lockfile is untrusted until validated.
- **Backend virtual environment** at `backend/.venv` for `scan-backend.sh`:
  `cd backend && make install` (uses `python3.12 -m venv .venv` and
  hash-pinned wheels). The script uses `.venv/bin/{python,pip,pip-audit,bandit}`
  and never installs into system Python.
- **Semgrep 1.190.0** for `scan-all.sh`.
- **Gitleaks 8.24.0** for `scan-all.sh`.
- **Trivy 0.70.0** for `scan-all.sh`.

Kali Linux and other PEP 668 systems mark the system Python as externally
managed. Do **not** run `pip install` as root or with
`--break-system-packages`. Use an isolated virtual environment or `pipx`:

```bash
# Semgrep (isolated; no system Python modification)
pipx install semgrep==1.190.0
# or from the committed hash-locked file (the full list is pinned and hashed;
# `--no-deps` is needed because Semgrep's metadata still pins vulnerable
# `mcp==1.29.0`, while the lock deliberately installs fixed `mcp==1.30.0`):
# python3.12 -m venv /tmp/semgrep-venv
# /tmp/semgrep-venv/bin/pip install --no-deps --require-hashes --only-binary=:all: \
#   -r .security/requirements-semgrep.txt
# PATH="/tmp/semgrep-venv/bin:$PATH" .security/scripts/scan-all.sh

# Backend tools (project venv, PEP 668-safe)
cd backend
python3.12 -m venv .venv
.venv/bin/pip install --require-hashes --only-binary=:all: -r requirements-dev.txt
# or: make install

# Gitleaks 8.24.0 and Trivy 0.70.0: install official release binaries into
# ~/.local/bin (no sudo, no pip). Verify release checksums before use.
# Example checksum verification for the current CI archive:
curl -sSfL -o /tmp/gitleaks.tar.gz \
  https://github.com/gitleaks/gitleaks/releases/download/v8.24.0/gitleaks_8.24.0_linux_x64.tar.gz
echo "cb49b7de5ee986510fe8666ca0273a6cc15eb82571f2f14832c9e8920751f3a4  /tmp/gitleaks.tar.gz" | sha256sum -c -
tar -xzf /tmp/gitleaks.tar.gz -C ~/.local/bin gitleaks
chmod +x ~/.local/bin/gitleaks
```

For Trivy, use the official release binary or distribution package
(`sudo apt install trivy` if your distribution provides v0.70.0 or newer);
avoid mixing an older distribution version with `.security/trivy.yaml` without
validating it first.

## Local commands

```bash
# Frontend only (lockfile-lint + npm audit at moderate threshold)
.security/scripts/scan-frontend.sh

# Backend only (pip check + pip-audit + Bandit)
.security/scripts/scan-backend.sh

# Full local suite: frontend, backend, Semgrep, Gitleaks, Trivy
.security/scripts/scan-all.sh

# Keep reports for inspection
SECURITY_REPORT_DIR=/tmp/security-reports .security/scripts/scan-all.sh

# Individual scanners matching CI (run from the repository root)
(cd frontend && npm audit --json > /tmp/npm-audit.json)
node scripts/audit-gate.mjs --level moderate --report /tmp/npm-audit.json
(cd backend && .venv/bin/bandit -c ../.security/bandit.yaml -r apps config scripts)
semgrep scan --config p/default --config .security/semgrep.yml \
  --sarif --output /tmp/semgrep.sarif --metrics=off --quiet .
gitleaks detect --source . --config .security/gitleaks.toml --redact --exit-code 1
trivy --config .security/trivy.yaml fs . --format sarif --output /tmp/trivy.sarif
osv-scanner scan source \
  --lockfile frontend/package-lock.json \
  --lockfile backend/requirements.txt \
  --format sarif --output-file /tmp/osv.sarif
```

`SECURITY_REPORT_DIR` is optional; without it each script uses a temporary
directory and cleans it up on exit. Reports and scanner caches are written
outside tracked files; `gitleaks`, `trivy`, `npm`, `semgrep` and `pip-audit`
may use their normal user caches or network access.

## Editing scanner configuration

- Keep comments explaining each non-default setting and every allowlist or
  exclusion entry.
- Use configuration syntax supported by the pinned scanner version, and
  validate after editing:
  - `semgrep scan --validate --config .security/semgrep.yml`
  - `gitleaks detect --source . --config .security/gitleaks.toml --no-git --redact`
  - `backend/.venv/bin/bandit -c .security/bandit.yaml --help` / run scan
  - `trivy --config .security/trivy.yaml fs . --format json --quiet`
- Do not copy `p/default` into `.security/semgrep.yml`; CI and local scripts
  always load both `p/default` and `.security/semgrep.yml`.
- `.security/gitleaks.toml` embeds the gitleaks v8.24.0 default rules so the
  upstream default allowlist cannot hide dependency manifests; when upgrading
  gitleaks, refresh the vendored rules from the same upstream tag as the header
  describes and re-run the scan.
- Do not add a blanket rule disable or broad path exclusion to make a gate
  pass. Use the exception and baseline process in
  [SECURITY-POLICY.md](SECURITY-POLICY.md).

## Workflow and tool integration

- `.github/workflows/security.yml` runs the security jobs in parallel with the
  existing branch, schedule, merge-queue and `workflow_dispatch` triggers. It
  explicitly references `.security/bandit.yaml`, `.security/semgrep.yml`,
  `.security/gitleaks.toml`, and `.security/trivy.yaml` / `.security/trivyignore`.
- Semgrep, Gitleaks, Trivy and CodeQL upload SARIF to the GitHub Security tab.
  Semgrep and Trivy fail the job on blocking findings, while Gitleaks parses
  its SARIF report and fails if secrets are found or the report/scan is
  unusable. CodeQL publishes as reporting-only (an analysis failure fails the
  job, but there is no severity threshold blocking on findings).
- Gitleaks scans git history in CI and in `scan-all.sh`, so untracked/gitignored
  local files such as `backend/.env.local` are not part of that scan. Running
  `gitleaks detect --no-git` manually scans the working tree and may report a
  local `.env.local`; this is why `.env.local` is deliberately not allowlisted.
  Never commit it, and rotate any real credential found anywhere.
- The frontend npm audit job uploads its JSON report as an artifact. pip-audit,
  Bandit and Dependency Review report through job logs and check results.
  OSV-Scanner is an optional cross-check: an install/checksum failure fails
  the job, but the scan step is intentionally non-blocking because npm audit
  and pip-audit are the authoritative dependency gates; it uploads SARIF when
  a report is produced.
- `.pre-commit-config.yaml` uses the upstream managed gitleaks hook with
  `.security/gitleaks.toml`, staged-diff scanning, `--redact`, and the existing
  advisory `--exit-code 0` behavior.
- `backend/Makefile` `check-security` uses `.security/bandit.yaml`; Bandit no
  longer reads configuration from `backend/pyproject.toml`.
