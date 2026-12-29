# Quality gates

What has to be green before a change merges, and before a phase is called done.
Frontend gates are described in [CONTRIBUTING](CONTRIBUTING.md); this page adds the
backend, the two hosted analysers and dependency updates.

## The gates

| Gate | Where it runs | Passing means |
|---|---|---|
| Backend gate | `make gate` in `backend/`; `.github/workflows/backend-ci.yml` on every PR that touches `backend/**` | ruff, mypy strict, migration checks, pytest on MySQL 8, `pip check`, `pip-audit`, Django checks and the deploy check all pass |
| Frontend gate | `npm run check` and `npm run test:coverage` in `frontend/`; the project checks workflow | Lint, types, format and tests pass |
| SonarCloud | Automatic Analysis on every PR and on `main` | Quality gate passes and there are **no open issues** on the code the phase touched |
| Codacy | On every PR | "Up to standards" |
| Dependencies | Dependabot PRs, each running the gates above | No open security update older than the limits below |
| Security scans | `.github/workflows/security.yml` (parallel jobs) and local `.security/scripts/` | npm audit/lockfile-lint, pip-audit, Bandit, Semgrep, Gitleaks, Trivy and Dependency Review pass under the thresholds in [`.security/SECURITY-POLICY.md`](../.security/SECURITY-POLICY.md); CodeQL analysis publishes as reporting-only (no severity threshold). Semgrep, Gitleaks, Trivy and CodeQL upload SARIF, and the frontend npm audit JSON report is uploaded as an artifact; pip-audit, Bandit and Dependency Review report through job logs/check results. |

Security scanner configuration, local scan commands, scanner-to-directory
coverage and accepted-risk rules are centralized in
[`.security/`](../.security/README.md). The existing backend dependency policy
below remains authoritative for `pip-audit` entries.

## Marking a phase done

A phase is done when every line below is true. The person closing the phase
milestone checks them and says so in a comment on the milestone's tracking issue.

1. Every issue in the milestone is closed, or moved out with a reason.
2. `make gate` passes on the merged branch, and the backend CI run for its last
   commit is green.
3. `npm run check` and `npm run test:coverage` pass on the merged branch.
4. SonarCloud shows a passed quality gate and **zero open issues** for `backend/`
   on that branch. Filter: project → Issues → Directory `backend`. An issue is
   closed by fixing it, or by marking it Accepted or False Positive in SonarCloud
   with a comment that gives the reason. A `# NOSONAR` comment in code needs the
   reason on the same line.
5. Codacy reports no open issues for the files the phase added or changed.
6. `backend/pip-audit-ignore.txt` has no entry past its review date.
7. No Dependabot security PR is open past its limit (see below).
8. The blocking jobs in the `Security` workflow pass on the phase branch:
   `Frontend npm audit`, `Backend pip-audit`, `Bandit Python SAST`,
   `Semgrep SAST`, `Gitleaks secrets`, `Trivy filesystem scan`, `CodeQL SAST`
   (both matrix languages), and `Dependency Review` on pull requests. The
   frontend npm audit artifact and Semgrep/Gitleaks/Trivy SARIF reports are
   present; `OSV-Scanner cross-check` is intentionally non-required.

Warnings count. "It is only a code smell" is not a reason to leave one open; either
fix it or record why it does not apply.

## Vulnerable dependencies (`pip-audit`)

`make check-deps` fails on any known vulnerability in `requirements.txt`. It runs in
the backend gate, so a new advisory can turn an unrelated PR red. That is intended:
it is how the team finds out.

**A fixed release exists.** Upgrade. Limits from the day the advisory appears:
critical or high, 3 days; anything else, 14 days. No exceptions file entry.

**No fixed release exists.** In this order:

1. Check whether the vulnerable code is reachable from this service. Write down how
   you checked.
2. If it is reachable, remove or replace the dependency, or switch off the feature
   that uses it. Do not ship with a reachable, unfixed vulnerability.
3. If it is not reachable, add the id to `backend/pip-audit-ignore.txt` with the
   reason, an owner and a review date at most 30 days ahead. The PR that adds the
   line needs a maintainer's approval.
4. At the review date, look again. Remove the line once a fix is released.

The exceptions file is the only way to silence a finding. Do not pass
`--ignore-vuln` by hand, and do not remove `pip-audit` from the gate.

> This policy is a proposal from issue #565 and stands once a maintainer approves
> the PR that adds it. Change the limits here if the team wants different ones.

## Dependency updates

`.github/dependabot.yml` covers npm (`/frontend`, weekly), GitHub Actions (weekly)
and pip (`/backend`, monthly). The pip entry opens grouped PRs for minor and patch
releases, one group for runtime packages and one for tooling. Django feature
releases and majors are left to a planned upgrade.

Each Dependabot PR runs the same gates as any other PR. Two things to know:

- GitHub reads `dependabot.yml` from the default branch only, so the pip entry
  starts working when it reaches `main`.
- It targets `pre-staging`. Until `backend/` exists on that branch, Dependabot will
  report that it found no manifest there.

Security updates are separate from the monthly schedule: GitHub opens them as soon
as an advisory is published.

## SonarCloud: how it is set up, and what is missing

The project is analysed by **Automatic Analysis**. In that mode SonarCloud:

- reads `.sonarcloud.properties` from the default branch, and ignores
  `sonar-project.properties`;
- cannot import test coverage at all.

So the repository now holds both files:

- `.sonarcloud.properties` tells Automatic Analysis which directories are tests and
  that the backend is Python 3.12. It takes effect once it is on `main`.
- `sonar-project.properties` is complete for a CI scan: Python version, test
  directories and `backend/coverage.xml`.

Backend CI already produces `backend/coverage.xml` (`make coverage`). Getting it
into SonarCloud needs three steps that only a project admin can take:

1. SonarCloud → project → Administration → Analysis Method: turn Automatic Analysis
   off. The two modes cannot run together; a CI scan fails while it is on.
2. Add a `SONAR_TOKEN` repository secret.
3. Add a scan step to `backend-ci.yml` after "Tests with coverage", in the same job
   (the report holds absolute paths). The frontend's `lcov.info` has to be produced
   in that job too, or frontend coverage will read as zero.

Until then, coverage is visible in the CI log and is not part of the Sonar gate.

## Codacy: one setting to change

Codacy flags most backend docstrings because two pydocstyle rules that contradict
each other are both switched on: D212 (summary on the first line) and D213 (summary
on the second line). No docstring can satisfy both. The backend uses the D212
layout throughout.

Fix, in Codacy → repository → Code patterns: switch **D213 off**. This cannot be
done from the repository; `.codacy/codacy.config.json` is generated and lists no
Python tool.

## First triage (2026-12-23)

Taken from SonarCloud's public API. `feat/jobpage01` itself has **no open backend
issues**. Everything below comes from pull requests that were open on that day.

| Rule | Where | Decision |
|---|---|---|
| S5778, more than one call inside `pytest.raises` | tests in #661, #663, #664, #665, #667 | Fix: build the arguments before the `with` block |
| S9073, composite assertion | tests in #661, #663, #666, #667 | Fix: one assertion per fact |
| S5754, broad `except` | `apps/common/netsafe.py` in #663 | Fix or narrow in that PR |
| S8786, slow regular expression | `scripts/check_deploy.py` in #660 | Fix in that PR |
| S1313, hard-coded IP address | `apps/common/netsafe.py` in #663: cloud metadata addresses that must be blocked | Not a defect. The addresses are the point of the block list. Mark Accepted |
| S1313, hard-coded IP address | `config/settings/base.py` in #659: Cloudflare's published proxy ranges | Not a defect. Mark Accepted |
| S8443, "Command should inherit from BaseCommand" | `send_outbox.py` in #665 | False positive: `MonitoredCommand` is a `BaseCommand`. Mark False Positive |
| Duplication on new code, 12.9% | test file in #668 | Expected to go away once `.sonarcloud.properties` is on `main` and marks the test directories as tests. Not yet observed |
| Codacy D212/D213 | every backend PR | Configuration, see above |

Accepting an issue or marking a false positive needs a SonarCloud account with
that permission on the project.
