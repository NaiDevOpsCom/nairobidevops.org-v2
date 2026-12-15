# [ST01] Backend deploy workflow to staging (pre-staging branch)
milestone: Phase 1: First deploy to staging
labels: type: feature, area: ci-cd, area: backend, priority: high
blocked_by: LGATE, S19, S14

## Context
The first real release replaces the hand-made skeleton. The workflow runs on `backend/**`; `pre-staging` deploys staging and `main` deploys production. `passenger_wsgi.py` lives in the stable app root and adds `current/` to the path, so a release swap never touches Passenger configuration.

## Tasks
- [ ] Validate: ruff, mypy, pytest with MySQL 8.0, `pip check`, `pip-audit`, `manage.py check --deploy`
- [ ] Package and upload to `~/jobsboard-releases/<env>/<timestamp>` with the restricted deploy key
- [ ] `pip install --require-hashes --only-binary=:all: -r requirements.txt` into the app venv
- [ ] `mysqldump` of the environment database, then `migrate` (expand-only migrations)
- [ ] `collectstatic` into the persistent mount folder
- [ ] Record the previous release, then atomic `current` switch (`ln -sfn` plus `mv -Tf`), keep 5 releases
- [ ] `touch tmp/restart.txt`; health check `/job/health` five times over 60 seconds requiring the `python` key and `db: "ok"`
- [ ] Status email and cache warm on success
- [ ] Never commit or deploy secrets; env files stay on the server

## Acceptance criteria
- A push to `pre-staging` deploys staging and the health check passes
- The previous five releases are retained

## References
Task Plan v3.1 D, System Design v2.1 section 7

# [ST02] Automatic rollback and a rollback rehearsal
milestone: Phase 1: First deploy to staging
labels: type: feature, area: ci-cd, area: testing, priority: high
blocked_by: ST01

## Context
A failed health check after a release should restore service without a person at the keyboard. This is only safe because migrations are expand-only, so the previous code works with the new schema. A migration is never reversed automatically.

## Tasks
- [ ] On a failed health check relink the previous release, restart, re-check health, alert (Telegram and email), and fail the workflow
- [ ] Never reverse a migration automatically; the pre-migrate dump is kept and restoring it is a manual decision in runbook 3
- [ ] Rehearsal on staging: deploy a release whose health check is broken on purpose and confirm the old release returns and an alert fires
- [ ] Confirm the migration check script is a required CI step so a contract change cannot ship
- [ ] Record the rehearsal result in a comment

## Acceptance criteria
- The rehearsal restores the previous release and alerts, with no manual step

## References
Task Plan v3.1 D, System Design v2.1 section 7, runbook 3

# [ST03] Workflow wiring: frontend triggers, Django-enabled variables, concurrency
milestone: Phase 1: First deploy to staging
labels: type: task, area: ci-cd, priority: medium
blocked_by: ST01

## Context
Two workflow families touch the same server. They must not race, and the frontend health gate must not fail because the Django app is mid-swap.

## Tasks
- [ ] Remove `backend/**` from the frontend workflow triggers
- [ ] Use the same concurrency group names in backend and frontend workflows so a backend swap cannot race a docroot swap
- [ ] Set the Actions variables `STAGING_DJANGO_ENABLED` and `PRODUCTION_DJANGO_ENABLED` back to `true` if they were turned off for the cleanup
- [ ] Confirm the frontend restore-mount step still links the mount folder as `release/job` before the docroot switch (proven 14 Nov)
- [ ] No frontend deploys on a DNS-change day

## Acceptance criteria
- A frontend and a backend push in quick succession serialise rather than collide

## References
Task Plan v3.1 D, System Design v2.1 section 7

# [ST04] Staging cron entries with heartbeats
milestone: Phase 1: First deploy to staging
labels: type: task, area: infra, area: monitoring, needs: maintainer, priority: high
blocked_by: ST01, S11

## Context
Cron on this host resolves bare `python` to the wrong binary and has no useful mail. Lines must use absolute interpreter paths, `flock -n` and a real `MAILTO`, and each command must ping its dead-man check.

## Tasks
- [ ] Put only the command in the cPanel Command field and the schedule in the schedule fields
- [ ] `sync_source remotive` at `0 2,10,18 * * *` (3 runs, 1 fetch reserved)
- [ ] `sync_source weworkremotely` at `30 */6 * * *`
- [ ] `expire_jobs` at `0 21 * * *`, `send_outbox` at `*/10 * * * *`
- [ ] `rollup_stats` and `purge_old` nightly, `check_links` weekly
- [ ] Absolute paths: `/home/nairobid/virtualenv/<app>/3.12/bin/python /home/nairobid/<app>/manage.py <command> >> /home/nairobid/logs/<name>.log 2>&1`
- [ ] A real `MAILTO` set on the crontab (the heartbeat remains the primary signal)
- [ ] `HC_URL_*` values present in the staging env file and each check showing activity

## Acceptance criteria
- Every command ran at least once on schedule and its heartbeat reports green

## References
Task Plan v3.1 D, System Design v2.1 section 5 (schedule table)

# [ST05] First syncs on staging, 100 jobs reviewed and a week with zero false expiries
milestone: Phase 1: First deploy to staging
labels: type: task, area: data, area: testing, needs: maintainer, priority: high
blocked_by: ST04

## Context
Fixtures prove the code; real data proves the rules. The first hundred live jobs are hand-reviewed and become the golden set, and a week of runs must not expire a single job wrongly.

## Tasks
- [ ] Run Remotive and We Work Remotely on staging
- [ ] Hand-review the first 100 jobs: role, track, eligibility and its evidence, salary, location
- [ ] Add every disagreement to the golden set or the eligibility tests before changing a rule
- [ ] Review the weekly Uncategorised list and promote or block recurring titles
- [ ] Watch for one week: every expiry must be a true closure (compare with the source site); record the count of false expiries
- [ ] Check duplicates across the two sources
- [ ] Check attribution and the affiliate link on the apply redirect

## Acceptance criteria
- Zero false expiries in a week of runs
- Classifier accuracy above 95% on the reviewed 100

## References
Task Plan v3.1 D, PRD v4.1 sections 5 and 13

# [ST06] First restore test with real data and measured recovery time
milestone: Phase 1: First deploy to staging
labels: type: task, area: infra, area: testing, needs: maintainer, priority: high
blocked_by: ST05, S07

## Context
The 4 to 8 hour recovery-time estimate is a claim until it is measured. The first full restore with real data happens as soon as staging holds real jobs, not just before launch. The chain was proven with a dump of an empty database, so this is the first real test.

## Tasks
- [ ] Follow runbook 8 using only the password manager, as if the server were gone: credentials, choose a timestamped prefix, `rclone copy`, `sha256sum -c MANIFEST-*.sha256`
- [ ] Decrypt with the offline age key
- [ ] Restore into `nairobid_restoretest` and compare row counts with staging
- [ ] Empty the scratch database afterwards (see the restore-database decision)
- [ ] Record elapsed time at each step and update the recovery-time objective from the measurement
- [ ] Note anything the runbook missed and fix it

## Acceptance criteria
- Row counts match; the measured recovery time replaces the estimate in the design

## References
Task Plan v3.1 D, System Design v2.1 section 6 (Restore tests), runbook 8

# [ST07] Forced-failure drills on staging
milestone: Phase 1: First deploy to staging
labels: type: task, area: testing, area: monitoring, priority: high
blocked_by: ST04, S13

## Context
Resilience claims need evidence. Each failure class must be provoked on purpose and the containment and alert observed.

## Tasks
- [ ] Truncated response served by a stub source: the breaker trips, nothing expires, an alert fires
- [ ] SMTP failure: outbox retries with backoff then recovers and delivers once
- [ ] Missed cron: the dead-man check alerts
- [ ] Source skipped for budget: recorded as `skipped_budget` and alerts on a repeat
- [ ] API 503: the listing shows saved results (or the error state with a working Retry)
- [ ] Database unreachable: public pages serve stale-if-error where cached
- [ ] Record the time each alert took and which runbook it linked

## Acceptance criteria
- Every induced failure produced an alert and no good listing was lost

## References
Task Plan v3.1 D, System Design v2.1 section 11 (Fault tolerance matrix)

# [ST08] Load test, Resource Usage and cold-start measurements
milestone: Phase 1: First deploy to staging
labels: type: task, area: infra, area: testing, needs: maintainer, priority: medium
blocked_by: ST05

## Context
The host is memory-pressured shared hosting. The 09:00 EAT digest brings many readers to a cold Passenger app within minutes. Readings under load decide the worker cap and whether the exit triggers are close.

## Tasks
- [ ] Simulate a digest spike: a few hundred requests to one job page in a minute, with the cache cold and warm
- [ ] Record cPanel Resource Usage (EP, PMEM, CPU, NPROC, IO) during the test
- [ ] Measure cold start and the idle spin-down delay
- [ ] Apply the 70% exit-trigger rule: any limit above 70% p95 is a finding
- [ ] Decide the worker cap setting from the readings
- [ ] Record all numbers in a comment and in the capacity section of the design

## Acceptance criteria
- Numbers recorded and compared with the exit triggers; p95 under 800 ms warm

## References
Task Plan v3.1 D, System Design v2.1 section 9 (Capacity and exit triggers)

# [ST09] Verify cache headers, static headers and proxy-forwarding behaviour on the live host
milestone: Phase 1: First deploy to staging
labels: type: task, area: backend, area: infra, area: security, priority: medium
blocked_by: ST01

## Context
Several settings were deliberately left off until the real host behaviour is seen: `SECURE_PROXY_SSL_HEADER`, SSL redirect and HSTS. Wrong values cause redirect loops. Cache and static headers must match the design.

## Tasks
- [ ] Check what Passenger forwards (scheme and host headers); only then decide `SECURE_PROXY_SSL_HEADER` and `SECURE_SSL_REDIRECT`
- [ ] Stage HSTS: 300 seconds, then one week, then one year; no `preload` until all subdomains are stable
- [ ] Verify the `Cache-Control` header per route against the table in System Design section 9
- [ ] `collectstatic` header check: hashed files long-cache, unhashed not
- [ ] `/job/static/*` served by Apache from the mount folder
- [ ] Run `manage.py check --deploy` against the live settings and record the warnings left

## Acceptance criteria
- No redirect loop, headers match the design, and the remaining deploy-check warnings are intentional

## References
Task Plan v3.1 D and Phase 2, System Design v2.1 section 8

# [ST10] First production deploy: strict SQL mode and environment parity
milestone: Phase 1: First deploy to staging
labels: type: task, area: infra, area: backend, needs: maintainer, priority: high
blocked_by: ST02, ST09, S20

## Context
Strict SQL mode is proven on staging. Production gets it through the first real deploy, not through a hand edit, and the production environment is protected by a required approval.

## Tasks
- [ ] Deploy `main` to production through the workflow with the approval step
- [ ] Confirm the live connection reports `STRICT_TRANS_TABLES` (`check_setup`)
- [ ] Confirm production env file permissions (600) and distinct secrets from staging
- [ ] Rotate the staging secret key (it appeared during the proof phase)
- [ ] Production backup cron active and uploading
- [ ] Do NOT switch public traffic or retire PHP here; that is the cutover issue

## Acceptance criteria
- Production Django is healthy behind the same health gate with strict mode proven

## References
Task Plan v3.1 S6 and D
