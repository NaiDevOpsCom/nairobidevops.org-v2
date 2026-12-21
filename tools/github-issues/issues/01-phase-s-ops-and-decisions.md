# [S14] Server cleanup: Django test leftovers
milestone: Phase S: Server baseline
labels: type: chore, area: infra, needs: maintainer, priority: medium
blocked_by: S09

## Context
The hand-made Django skeleton on the server was a proof and is being replaced by the first real release. The proven infrastructure underneath it is kept. Run `ls` on every path first and delete only what you recognise. The keep list in System Design v2.1 section 2 must not be touched.

## Tasks
- [ ] `~/virtualenv/jobsboard-production-keep` and `-keep2`
- [ ] `~/jobsboard-production-app-keep*`
- [ ] `~/htaccess.production.mount*.bak` and `~/htaccess.staging.bak`
- [ ] `~/jobsboard-proof`, `~/jobsboard-stubs`, `~/jobs-py-spike`, and the `proof1` and `proof2` folders
- [ ] `~/bin/jobsboard-backup.sh.bak`
- [ ] `base.py.bak` inside the staging skeleton release
- [ ] Skeleton releases in `~/jobsboard-releases/staging/` and `~/jobsboard-releases/production/`. Caution: removing the target of `current` makes `/job/health` fail and the frontend deploy health gate then fails. Either leave the skeletons until the first real deploy swaps them, or set `STAGING_DJANGO_ENABLED` and `PRODUCTION_DJANGO_ENABLED` to `false` first and back to `true` at deploy
- [ ] Remove the stale Python 3.9 `jobsboard-proof` registry entry at `staging.nairobidevops.org/job` after checking what removal deletes
- [ ] Decide whether to keep `nairobid_restoretest` (recommended: keep, empty it; see the decision issue)

## Keep (do not touch)
`~/jobsboard/staging` and `~/jobsboard/production` app roots and their Python 3.12 virtualenvs, `~/jobsboard-mounts/<env>/` (mode 755), registry entries `jobsboard/staging` (`jobtest`) and `jobsboard/production` (`jobprod`; deleting it may remove its venv), `~/config/jobsboard-<env>.env`, the two Django databases and users, backup scripts, crons and R2 config, the `naidevops` registry entry (purpose unknown) and the `talks` DNS names.

## Acceptance criteria
- Only recognised test leftovers removed, keep list intact
- `/job/health` still returns the `python` key on both environments afterwards

## References
Task Plan v3.1 S7, System Design v2.1 section 2

# [S15] PHP retirement: archive, tag, drop and remove
milestone: Phase S: Server baseline
labels: type: task, area: infra, area: backend, needs: maintainer, priority: medium
blocked_by: S08, DEC-D1, S14

## Context
The PHP backend is retired without a shadow run: nothing migrates and the comparison had little value. Before removal confirm that production `/jobs` is not publicly calling the PHP API (decision D1) and that the PHP dump is safe in R2 and proven to decrypt (S08).

## Tasks
- [ ] Tag `php-final` in git
- [ ] Drop the PHP databases and their users whole (`nairobid_jobs_staging`, and the PHP production database; confirm its exact name in cPanel first)
- [ ] Remove the PHP crons from cPanel and their logs
- [ ] Remove `~/backend-releases`, `~/backend-staging-releases`, the `jobs-api` links in `public_html` and `public_html/staging`, and the `jobs-api` rules and bypass in the `.htaccess` template
- [ ] Delete `~/config/backend-config.php`, `backend-config-staging.php`, `staging-secrets.env.php` and the `.save`, `.save.1`, `.save.2` copies
- [ ] Delete old `nairobid_jobs_staging-*` dumps by hand (the 7-day prune no longer matches them)
- [ ] GitHub: delete the two deactivated PHP workflows and the secrets `BACKEND_REMOTE_PATH` and `BACKEND_STAGING_REMOTE_PATH`
- [ ] Remove the PHP `backend/` folder from the repo in one commit (history keeps it) and keep the new Django `backend/`
- [ ] Leave `/api/luma/*` and `/api/imagesCloudinary.php` alone: they are PHP proxies that stay

## Acceptance criteria
- `php-final` tag exists and the dump decrypts
- No PHP secret copies remain on the server
- `/jobs-api/` is retired and nothing public breaks

## References
Task Plan v3.1 S7, System Design v2.1 section 1 and URL map

# [S16] Check wheel compatibility on the cPanel host before locking dependencies
milestone: Phase S: Server baseline
labels: type: task, area: infra, area: backend, needs: maintainer, priority: high

## Context
Production installs use `pip install --require-hashes --only-binary=:all:`, so a dependency with no compatible wheel fails by design. A local install does not prove the host works: recent `lxml`, `pydantic-core` and `cryptography` wheels may need a newer glibc than the host's CloudLinux provides. This is unverified and decides whether L7 can adopt httpx, pydantic, lxml and PyYAML.

## Tasks
- [ ] In a scratch venv under the app's Python 3.12 on the host run `pip install --only-binary=:all: httpx pydantic lxml PyYAML cryptography PyMySQL Django==5.2.*`
- [ ] Paste the full output (success or the error) in a comment
- [ ] If lxml fails, note that We Work Remotely's RSS can be parsed with the standard library instead
- [ ] If cryptography fails, find out whether MySQL 8's `caching_sha2_password` login still works through PyMySQL on the host
- [ ] Note the host's glibc version (`ldd --version`) for future reference
- [ ] Delete the scratch venv

## Acceptance criteria
- A pass or fail per package is recorded, so the dependency list in `requirements.in` can be extended with confidence

## References
Task Plan v3.1 L1 and L7, Project Brief v2.1 (verified environment facts)

# [S17] Runbook stubs in docs/runbooks
milestone: Phase S: Server baseline
labels: type: task, area: docs, priority: medium

## Context
Each runbook is short, lives in the repository and is linked from alert messages, so whoever is on call at 03:00 does not have to reconstruct the procedure. Create all eleven as stubs now and fill each as its feature lands.

## Tasks
- [ ] Create `docs/runbooks/` with one file per runbook and a short index
- [ ] 1 DNS rollback (NameSilo nameservers back to the three Cloudoon names; old zone resumes)
- [ ] 2 Certificate renewal failure (DNS only, AutoSSL, `curl --resolve`, non-wildcard fallback)
- [ ] 3 Failed deploy (confirm the automatic rollback, read the log, last-resort pre-migrate dump restore)
- [ ] 4 Source anomaly (compare counts with fixture and site, re-run or `--accept-anomaly`, add a fixture if the shape changed)
- [ ] 5 Cron missed alert (crontab, command log, lock files, heartbeat service, run by hand)
- [ ] 6 Outbox dead rows (read `last_error`, fix the cause, resend from the admin queue)
- [ ] 7 Backup failure (log, dump freshness and size, re-run, `rclone ls` and `rclone check`)
- [ ] 8 Restore from R2 (credentials, prefix, `rclone copy`, `sha256sum -c`, decrypt, scratch database, row counts, record elapsed time)
- [ ] 9 Passenger registration quirks (no leading slash on app root, label-only URI, mount folders mode 755, registration overwrites `passenger_wsgi.py` and leaves an empty venv)
- [ ] 10 Total host loss or planned move
- [ ] 11 Admin lockout or suspected compromise (rotate admin password, TOTP, secret key, HMAC keys, SES credentials, R2 token; invalidate sessions)

## Acceptance criteria
- Eleven files exist, each with trigger, steps and an owner, even if some steps are marked TODO
- Alert messages can link to a runbook section

## References
System Design v2.1 section 16

# [S18] Documentation and tooling housekeeping
milestone: Phase S: Server baseline
labels: type: chore, area: docs, priority: low

## Context
The project instructions still carry the old brief (`/api/`, `/sitemap.xml`, 30-day 410, Passenger "unproven", a shadow run). Conflicting documents cause conflicting work. The repository also needs to know about the new `backend/` folder.

## Tasks
- [ ] Replace the project brief with Project Brief v2.1 and remove the superseded files (Infrastructure v1.4, System Design v2.0, PRD v4.0, Task Plan v3.0)
- [ ] Redraw the three Eraser diagrams from the Mermaid blocks in System Design v2.1 (monitors, cache, outbox and rollback were added)
- [ ] Add `backend/` to `sonar-project.properties`
- [ ] Make sure the root `.prettierignore` and ESLint ignore `backend/`
- [ ] Add a short `backend/README` pointer to the root README and link the issue tool
- [ ] Fix the two cosmetic slips: "D1-section" in Task Plan S8, and D5 and D6 missing from System Design's decision list

## Acceptance criteria
- Only the current document versions remain in the project
- Sonar, Prettier and ESLint run without scanning the Python code

## References
Task Plan v3.1 S8

# [S19] Deploy access: restricted deploy key and protected production environment
milestone: Phase S: Server baseline
labels: type: task, area: security, area: ci-cd, needs: maintainer, priority: high
blocked_by: DEC-D9

## Context
The deploy workflow will SSH into the shared host. A general-purpose key stored in GitHub would give anyone who compromises the repository a shell. A dedicated key limited to the deploy script, and a production environment that needs your approval, shrink that risk. Forced-command support on the host is unverified (decision D9).

## Tasks
- [ ] Ask the host (or test) whether `authorized_keys` forced commands work
- [ ] If yes create a dedicated deploy key with `restrict` and a forced command wrapper `~/bin/deploy-gate.sh` that accepts only the release upload into `~/jobsboard-releases/<env>/` and the named deploy script
- [ ] Store it as a GitHub environment secret per environment (staging and production separately)
- [ ] Add GitHub environment protection on `production` with the maintainer as required reviewer
- [ ] Pin all GitHub Actions to commit SHAs
- [ ] Record the yearly rotation reminder (also rotate on suspected exposure)
- [ ] If forced commands are not possible, document the compensating controls and move on

## Acceptance criteria
- The deploy key cannot open an interactive shell or run arbitrary commands (test it)
- Production deploys wait for approval

## References
Task Plan v3.1 S8 and D9, System Design v2.1 sections 7 and 8

# [S20] Generate and place the secrets the backend needs
milestone: Phase S: Server baseline
labels: type: task, area: security, needs: maintainer, priority: medium

## Context
Several features need secrets that must exist only in mode-600 env files outside the web root, and never in git, chat or logs.

## Tasks
- [ ] Generate the master secret used to derive daily rate-limit keys
- [ ] Generate the first bundle HMAC key with a `key_id` (for later Playwright bundles)
- [ ] Generate a new Django secret key for each environment (and rotate the staging key, which has appeared in the proof era)
- [ ] Put the TOTP seed, admin password and SES SMTP credentials in the password manager
- [ ] Place values in `~/config/jobsboard-<env>.env` (mode 600) and confirm permissions with `ls -l`
- [ ] Confirm `.env.example` lists every variable with an empty value and that `.env.local` is gitignored

## Acceptance criteria
- Nothing secret exists in the repository history or issue comments
- Each environment has distinct values

## References
Task Plan v3.1 S8, System Design v2.1 section 8

# [S21] Retire the old Truehost DNS zone after one stable week
milestone: Phase S: Server baseline
labels: type: chore, area: infra, needs: maintainer, priority: low
blocked_by: S01

## Context
The old Truehost zone was left untouched as the DNS rollback path. It stays until the new zone has been stable for a week after sign-off.

## Tasks
- [ ] Confirm one stable week since the S01 sign-off date with no DNS or mail incidents
- [ ] Confirm the baseline export of the Cloudflare zone is saved
- [ ] Delete the old zone (only then)
- [ ] Update runbook 1 (DNS rollback), because the rollback target no longer exists

## Acceptance criteria
- Old zone removed after the stable week and the runbook updated

## References
Task Plan v3.1 S1, Infrastructure design v1.4 section 5.1

# [S22] Dated reminder: talks certificates expire 23 Dec and need DNS records when that VM goes live
milestone: Phase S: Server baseline
labels: type: task, area: infra, needs: maintainer, priority: low, deadline

## Context
`talks` and `staging.talks` are intentionally absent from the Cloudflare zone because that site is work in progress on another VM, and they are excluded from the zone diff. Their certificates expire on 23 Dec 2026, and the DNS records must be added when that VM goes live. This is a reminder so the dependency is not forgotten, not part of the jobs board.

## Tasks
- [ ] Ask the owner of the `talks` VM whether it will be live before 23 Dec
- [ ] If it goes live: add `talks` and `staging.talks` A records in Cloudflare (DNS only), re-run the zone diff with those names added, and confirm their certificates renew
- [ ] If it does not: record that the certificates are allowed to expire, and keep the names out of `names.txt`

## Acceptance criteria
- A written decision before 23 Dec; no surprise certificate expiry on that VM

## References
Task Plan v3.1 dates to keep, System Design v2.1 section 6 (DNS)

# [DEC-D1] Decision D1: is production /jobs publicly linked and calling the PHP API?
milestone: Phase S: Server baseline
labels: type: decision, area: infra, needs: maintainer, priority: high

## Context
The PHP API cannot be removed while the live site depends on it. If production `/jobs` is publicly linked and calls `/jobs-api/`, removing PHP before Django is live would break a public page.

## Tasks
- [ ] Check whether the production Navbar or any public page links to `/jobs`
- [ ] Check what the deployed production `/jobs` calls (browser network tab)
- [ ] Record the answer in a comment and choose: (a) keep the PHP API until Django is live, or (b) ship a maintenance state on `/jobs` meanwhile

## Acceptance criteria
- The decision and its evidence are in a comment; the PHP retirement issue is unblocked or reordered accordingly

## References
Task Plan v3.1 open decision D1

# [DEC-D2] Decision D2: does www.nairobidevops.org serve the site or redirect to the apex?
milestone: Phase S: Server baseline
labels: type: decision, area: infra, area: backend, priority: medium

## Context
The answer sets `ALLOWED_HOSTS` and the certificate names. The `www` name currently is a CNAME to the apex.

## Tasks
- [ ] Request `https://www.nairobidevops.org` and observe the behaviour today
- [ ] Choose: serve both, or redirect `www` to the apex (and decide the status code)
- [ ] Record the choice so `ALLOWED_HOSTS` and the certificate host list can follow

## Acceptance criteria
- A written decision that lists the exact hostnames the application must accept

## References
Task Plan v3.1 open decision D2

# [DEC-D5] Decision D5: the approved ATS employer list
milestone: Phase 4: Submissions and launch
labels: type: decision, area: data, priority: medium

## Context
Greenhouse, Lever and Ashby boards are only added for hand-approved African and Africa-hiring employers, one config file each. The list is a product decision, not an engineering one.

## Tasks
- [ ] Draft candidates (partners, community employers, companies known to hire in Africa)
- [ ] For each, record the ATS provider and board URL
- [ ] Check robots and terms for each board and record the result
- [ ] Approve the first batch (start small)

## Acceptance criteria
- A list of approved employers, each with provider, board URL and a recorded robots/terms check

## References
Task Plan v3.1 open decision D5, PRD v4.1 section 7

# [DEC-D6] Decision D6: keep nairobid_restoretest for the quarterly restore test?
milestone: Phase S: Server baseline
labels: type: decision, area: infra, priority: low

## Context
Restore tests need a scratch database. The recommendation is to keep `nairobid_restoretest` and keep it empty between tests, so each quarterly test uses a known clean target.

## Tasks
- [ ] Confirm the database and its user still exist
- [ ] Decide keep or drop; if kept, document that it must be emptied after each test

## Acceptance criteria
- Decision recorded and reflected in the restore runbook

## References
Task Plan v3.1 open decision D6

# [DEC-D7] Decision D7: approve the service levels and host exit triggers
milestone: Phase S: Server baseline
labels: type: decision, area: monitoring, priority: medium

## Context
The design proposes availability 99.0% per month (about 7 hours of downtime), p95 under 800 ms warm and cold start under 3 s, freshness windows per source, a digest by 09:15 EAT, and exit triggers for the shared host (any limit above 70% p95 for 3 days, 3 or more host-caused 503s in 7 days, host-caused SLO misses two months running).

## Tasks
- [ ] Read the SLO and exit-trigger tables in System Design v2.1 sections 9 and 10
- [ ] Approve or change each number, with a reason for any change
- [ ] Confirm the monthly error-budget rule: no risky changes after the budget is spent

## Acceptance criteria
- Final numbers recorded so monitors and alerts can be configured against them

## References
Task Plan v3.1 open decision D7, PRD v4.1 section 12

# [DEC-D8] Decision D8: which free uptime and dead-man service?
milestone: Phase S: Server baseline
labels: type: decision, area: monitoring, needs: maintainer, priority: high

## Context
About eleven heartbeat checks plus uptime, freshness and TLS monitors are needed. Free-tier limits (number of checks, interval, alert channels) are unverified and differ between services.

## Tasks
- [ ] Shortlist two or three services
- [ ] Check each one's free-tier limits against the need: about 11 checks, a 5-minute uptime interval, Telegram and email alerts, TLS expiry checks
- [ ] Choose one, or choose one for heartbeats and one for uptime
- [ ] Record the choice and any limits worked around (for example grouping low-frequency commands under one check)

## Acceptance criteria
- A named service with confirmed limits, so S10 and S11 can proceed

## References
Task Plan v3.1 open decision D8, System Design v2.1 section 10

# [DEC-D9] Decision D9: does the host allow forced commands in authorized_keys?
milestone: Phase S: Server baseline
labels: type: decision, area: security, needs: maintainer, priority: medium

## Context
A restricted deploy key depends on `authorized_keys` forced commands working on this shared host. Support is unverified.

## Tasks
- [ ] Test a forced command on a throwaway key, or ask the host
- [ ] Record the result and the fallback if unsupported

## Acceptance criteria
- A yes or no with evidence, so the deploy-access issue knows which path to take

## References
Task Plan v3.1 open decision D9, System Design v2.1 section 7

# [DEC-SCOPE] Decisions: frontend filter scope, salary display and role list
milestone: Phase L: Local build
labels: type: decision, area: frontend, priority: low, area: docs

## Context
The PRD lists some filters that no data source supports yet, and leaves a few display questions open. Each needs a yes or no so the frontend does not carry dead controls.

## Tasks
- [x] Experience level filter: derive from titles (`junior`, `senior`, `lead`) via `classify_experience()`; store as `experience_level` and expose `experience` param. No `mid` inference
- [x] Posted-within filter (24 h, 7 d, 30 d): added to API and UI as `posted_within`
- [x] Relevance sort: added with `sort=relevance`; requires non-empty `q`; stub scores locally, real API uses FULLTEXT
- [x] Salary display when only one bound is known: confirmed "From" / "Up to" (PRD O-1 resolved)
- [x] Role filter list: options now come from `facets.role_type`; `Uncategorised` is never public
- [x] Restricted eligibility: visible default-off toggle labelled "Restricted (not open to Africa)"; API still hides by default
- [ ] Merge `issue-521-filter-scope` (PR #657) and close this issue once the frontend and contract changes land

## Decisions
- PRD v5.0 supersedes v4.1 and is the product-behaviour reference: `docs/ndc-jobs-prd-v5_0.md:5-8`.
- FR-L2 and gap #10 require experience, posted-within and relevance: `docs/ndc-jobs-prd-v5_0.md:239`, `:617`; API params approved at `:401-402`.
- Salary confirmation: FR-C4 and O-1 at `docs/ndc-jobs-prd-v5_0.md:259`, `:707`.
- Role values: FR-K5 and glossary amended at `docs/ndc-jobs-prd-v5_0.md:142`, `:718`.
- Restricted: FR-E5 at `docs/ndc-jobs-prd-v5_0.md:170`; visible toggle satisfies "explicit filter choice".
- Contract updated in `docs/jobs-api-contract.md` (v0.2).

## Acceptance criteria
- Each bullet answered in a comment; the frontend and API contract are updated to match

## Comments
Evidence that every checked task above was answered, posted on issue #521 after the decisions:

- Six answers to the scope questions: https://github.com/NaiDevOpsCom/nairobidevops.org-v2/issues/521#issuecomment-7910408005
- Auto-close handoff: https://github.com/NaiDevOpsCom/nairobidevops.org-v2/issues/521#issuecomment-7910617530

Each checked bullet in `## Tasks` was answered in these comments, so the boxes stay checked.

## References
PRD v5.0 (`docs/ndc-jobs-prd-v5_0.md`) sections 5, 8, 10, 15 and 20; `docs/jobs-api-contract.md`
