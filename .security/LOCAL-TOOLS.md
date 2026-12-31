# Local security tool parity

The authoritative security gates run in CI (`.github/workflows/security.yml`)
using the pinned versions below. Local scans should use matching versions so a
green local run means the same thing as CI. Versions are enforced by
`.security/scripts/scan-all.sh --check-tools`.

| Tool | Pinned version | Required locally | Used by |
| --- | --- | --- | --- |
| Node.js | 22.x (CI) | Yes | `scan-frontend.sh`, SARIF adjudication in `scan-all.sh` |
| npm | bundled with Node | Yes | `scan-frontend.sh` (`npm audit`) |
| lockfile-lint | 5.1.1 (exact) | Yes | `scan-frontend.sh` |
| Semgrep | 1.190.0 (exact) | Yes | `scan-all.sh` |
| Gitleaks | 8.24.0 (exact) | Yes | `scan-all.sh` |
| Trivy | 0.70.0 (exact) | Yes | `scan-all.sh` |
| OSV-Scanner | 2.8.1 (exact) | No — optional cross-check | `scan-all.sh` |
| backend `.venv` (Bandit 1.9.4, pip-audit 2.10.1) | hash-pinned | Yes | `scan-backend.sh` |

A locally installed Trivy development build (`Version: dev`) is **not**
equivalent to CI's pinned v0.70.0 and is rejected by `--check-tools`.

## Check what is installed

```bash
.security/scripts/scan-all.sh --check-tools
```

This prints each tool as OK / MISSING / VERSION MISMATCH and exits non-zero
when a mandatory tool is unavailable or has the wrong version. Optional tools
missing are reported as `SKIP (optional)` and do not fail the check.

## Installation (local, no sudo for user-local paths)

Install release binaries into `~/.local/bin` and verify checksums before use.

### Gitleaks 8.24.0

```bash
curl --proto '=https' --tlsv1.2 -sSfL \
  https://github.com/gitleaks/gitleaks/releases/download/v8.24.0/gitleaks_8.24.0_linux_x64.tar.gz \
  -o /tmp/gitleaks.tar.gz
echo "cb49b7de5ee986510fe8666ca0273a6cc15eb82571f2f14832c9e8920751f3a4  /tmp/gitleaks.tar.gz" \
  | sha256sum -c -
tar -xzf /tmp/gitleaks.tar.gz -C ~/.local/bin gitleaks
chmod +x ~/.local/bin/gitleaks
gitleaks version
```

### OSV-Scanner 2.8.1 (optional cross-check)

```bash
curl --proto '=https' --tlsv1.2 -sSfL \
  https://github.com/google/osv-scanner/releases/download/v2.8.1/osv-scanner_linux_amd64 \
  -o ~/.local/bin/osv-scanner
echo "57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f  $HOME/.local/bin/osv-scanner" \
  | sha256sum -c -
chmod +x ~/.local/bin/osv-scanner
osv-scanner --version
```

### Trivy 0.70.0

Install the official v0.70.0 release binary (do not use a `dev` or older
distribution build) and verify it reports `0.70.0`:

```bash
# Example: download the release archive and its published checksums, then verify
# the archive with sha256sum against the checksum for your OS/architecture.
# See https://github.com/aquasecurity/trivy/releases/tag/v0.70.0
trivy --version   # must print Version: 0.70.0
```

In CI Trivy is installed with `aquasecurity/setup-trivy` pinned to a commit SHA
(`version: v0.70.0`).

### lockfile-lint 5.1.1

```bash
(cd .security/tools/lockfile-lint && npm ci --ignore-scripts --no-audit --no-fund)
export PATH="$PWD/.security/tools/lockfile-lint/node_modules/.bin:$PATH"
lockfile-lint --version   # 5.1.1
```

Do not use `frontend/node_modules/.bin/lockfile-lint`: `scan-frontend.sh`
rejects it because the frontend lockfile being validated is untrusted.

### Semgrep 1.190.0

Use the committed hash-locked requirements or an isolated environment; do not
modify system Python on PEP 668 systems:

```bash
pipx install semgrep==1.190.0
# or
python3.12 -m venv /tmp/semgrep-venv
/tmp/semgrep-venv/bin/pip install --no-deps --require-hashes --only-binary=:all: \
  -r .security/requirements-semgrep.txt
```

### Backend tools

```bash
cd backend && make install
```

This creates `backend/.venv` from hash-pinned wheels (`bandit 1.9.4`,
`pip-audit 2.10.1`, and backend dependencies).

## Notes

- CodeQL stays GitHub-hosted; do not install it locally.
- Never bypass a missing mandatory tool by running only the stages that happen
  to work; `scan-all.sh` fails closed and reports what did not execute.
- Commit only documentation/script changes here; do not commit downloaded
  binaries or downloaded scanner databases.
