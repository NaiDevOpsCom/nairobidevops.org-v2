# [S01] DNS sign-off: prove zone parity and record behaviour
milestone: Phase S: Server baseline
labels: type: task, area: infra, needs: maintainer, priority: high

## Context
Nameservers moved to Cloudflare on 15 Nov and MX, TXT and CNAME lines already diff clean against the old Truehost zone (proven 18 Nov). Sign-off is the formal "the zone is correct and stable" point. It starts the one-week clock that gates deleting the old zone (S21) and unblocks frontend deploys.

## Tasks
- [ ] Fix `names.txt`: remove the `talks` lines (that VM is a separate project) and make the www line plain `www.nairobidevops.org A`, not a pasted markdown link
- [ ] Re-run the diff against `ns1.cloudoon.com` (use `ns2.cloudoon.net` if it times out). Every line must print OK
- [ ] Confirm `cpanel`, `cpcalendars`, `cpcontacts`, `whm`, `webdisk`, `ftp`, `autodiscover`, `autoconfig` all return the origin IP from `damian.ns.cloudflare.com` (`staging` and `webmail` were grey on 18 Nov)
- [ ] Record the Cloudflare SSL/TLS mode. If anything is proxied it must be Full (strict), never Flexible
- [ ] Save a baseline export of the Cloudflare zone before the old zone is retired
- [ ] Paste the diff output here and write the sign-off date in a comment

```bash
while read -r n t; do
  a=$(dig @ns1.cloudoon.com +short "$n" "$t" | tr -d '" ' | sort)
  b=$(dig @damian.ns.cloudflare.com +short "$n" "$t" | tr -d '" ' | sort)
  [ "$a" = "$b" ] && echo "OK   $n $t" || { echo "DIFF $n $t"; echo "  old: $a"; echo "  new: $b"; }
done < names.txt
```

## Acceptance criteria
- Every line OK. Any DIFF on an MX, TXT or CNAME line is a defect and is fixed before sign-off
- Baseline export stored with the other infrastructure records
- Sign-off date recorded (starts the stable-week clock for S21)

## References
Task Plan v3.1 S1, System Design v2.1 section 6 (DNS), Infrastructure design v1.4 section 5.8

# [S02] Account security: 2FA, registrar lock and recovery contacts
milestone: Phase S: Server baseline
labels: type: task, area: security, needs: maintainer, priority: high

## Context
The domain and DNS are the single point of failure for site, mail and certificates. An account takeover at Cloudflare or NameSilo would let an attacker repoint everything. These controls are still marked Pending in the design.

## Tasks
- [ ] Enable 2FA (authenticator app or hardware key, not SMS) on the Cloudflare account
- [ ] Enable 2FA on the NameSilo account
- [ ] Turn on the registrar lock (transfer lock) at NameSilo
- [ ] Enable 2FA on GitHub for every account with write access to the repository
- [ ] Document recovery contacts and where backup codes are kept (password manager plus a second physical copy)
- [ ] Confirm no long-lived Cloudflare API tokens exist for DNS; if one is added later it must be scoped to this single zone with DNS edit only
- [ ] Record the date each item was verified in a comment

## Acceptance criteria
- 2FA and registrar lock seen enabled in each dashboard (screenshots or a dated comment)
- Recovery contacts written down where a second person can find them
- Nothing in this issue contains a secret or a backup code

## References
Task Plan v3.1 S1, System Design v2.1 section 8 (Accounts), Infrastructure design v1.4 section 5.7

# [S03] Check whether mail to @ndc addresses was lost while its MX was missing
milestone: Phase S: Server baseline
labels: type: task, area: email, needs: maintainer, priority: medium

## Context
During the migration the first Cloudflare import missed the `ndc` records, so the MX for `ndc.nairobidevops.org` was absent for a window. Mail sent to `@ndc` addresses then would have bounced or been delayed. The records are fixed, but the impact was never checked.

## Tasks
- [ ] In the Microsoft 365 admin centre run a message trace for the window (15 to 18 Nov) on `@ndc` recipients
- [ ] Ask the people who use `@ndc` addresses whether they missed anything expected in that window
- [ ] Review any bounces that reached senders you control
- [ ] If anything important was lost, contact the sender and ask them to resend
- [ ] Record the outcome in a comment

## Acceptance criteria
- Message trace reviewed and the result written down, even if the result is "nothing lost"

## References
Task Plan v3.1 S1, Infrastructure design v1.4 section 13.1 item 10

# [S04] Inbound mail routing and delivery tests
milestone: Phase S: Server baseline
labels: type: task, area: email, needs: maintainer, priority: medium
blocked_by: S01

## Context
cPanel Email Routing must be Remote for each domain that has mail elsewhere, otherwise mail the server generates to your own addresses is delivered locally and never reaches Google Workspace or Microsoft 365. `nairobidevops.org` is Remote (proven 18 Nov). `ndc.nairobidevops.org` still needs it. `africadevopssummit` has no mail and is skipped.

## Tasks
- [ ] Set `ndc.nairobidevops.org` to Remote in cPanel Email Routing, then reload the page and confirm the option is shown in bold
- [ ] Send from a personal Gmail to `lawrence.juma@nairobidevops.org` and confirm delivery
- [ ] Send from a Microsoft account to an `@ndc` address and confirm delivery
- [ ] In cPanel Email Accounts identify the third mailbox (besides `nairobid` and `staging-test@`)
- [ ] Check whether `staging-test@` holds anything needed before it is removed
- [ ] Send one server-generated message (for example a cron mail) to your own domain and confirm it reaches Google or Microsoft
- [ ] Compare Gmail "Show original" headers with the pre-move baseline: SPF, DKIM and DMARC unchanged

## Acceptance criteria
- Both inbound tests delivered
- Email Routing is Remote for `nairobidevops.org` and `ndc.nairobidevops.org`
- Unknown mailboxes identified and documented

## References
Task Plan v3.1 S2, Infrastructure design v1.4 sections 5.6 and 13.1 items 5 and 6

# [S05] Amazon SES as the application mail route (decision D3)
milestone: Phase S: Server baseline
labels: type: task, area: email, area: security, needs: maintainer, priority: high
blocked_by: S01

## Context
Server-generated mail currently leaves through Truehost's smarthost with its Return-Path and DKIM on `rbx111.truehost.cloud`. That gives SPF no policy and DKIM no key for `nairobidevops.org`, so DMARC (`p=quarantine`, strict SPF alignment) fails and mail lands in spam (proven from headers, 18 Nov). The decision is to send all application mail through Amazon SES SMTP from an address on `nairobidevops.org`. The three SES DKIM CNAMEs are already published and match. Nothing else is built. This is decision D3: confirm the sending address and the sandbox status.

## Tasks
- [ ] Choose and record the sending address (for example `jobs@nairobidevops.org`)
- [ ] Verify the sending identity on `nairobidevops.org` in SES
- [ ] Confirm the three DKIM CNAMEs show Verified in the SES console. One target was once published without its final `com`: check all three end in `.dkim.amazonses.com`
- [ ] Set a custom MAIL FROM subdomain and publish its MX and SPF records in Cloudflare so SPF aligns
- [ ] Find out the current sandbox status and request production access (AWS can take a day or more; say what mail is sent, how bounces are handled and the expected volume)
- [ ] Create SMTP credentials and place them only in the env files (`~/config/jobsboard-<env>.env`, mode 600)
- [ ] Acceptance test: send through SES to Gmail, open "Show original" and confirm `dkim=pass` and `dmarc=pass`
- [ ] Add bounce and complaint handling notes to the runbook

## Acceptance criteria
- A received message shows `dkim=pass` and `dmarc=pass` with the From domain `nairobidevops.org`
- SES is out of the sandbox, or the sandbox status is recorded with a plan
- SMTP credentials exist only in env files and the password manager, never in git, chat or logs

## References
Task Plan v3.1 S2 and D3, System Design v2.1 section 6 (Mail), PRD v4.1 section 12

# [S06] Origin certificate renewal test and fallback (decision D4)
milestone: Phase S: Server baseline
labels: type: task, area: infra, area: security, needs: maintainer, priority: critical, deadline
blocked_by: DEC-D2

## Context
The origin certificate is a Let's Encrypt wildcard `*.nairobidevops.org` that expires on 19 Dec 2026. cPanel validates wildcards by writing a DNS TXT record into its own zone, and that zone is no longer authoritative, so wildcard renewal may fail. Truehost's AutoSSL run reported no problem, which only means the certificate is not yet due. Renewal is untested. The 28 Nov and 5 Dec checkpoints have passed. Check the real expiry now and do not wait for the date.

## Tasks
- [ ] Set apex and `www` to DNS only in Cloudflare
- [ ] Run AutoSSL in cPanel SSL/TLS Status and paste the exact result here
- [ ] Check the origin certificate directly (commands below) and record the expiry
- [ ] If the expiry did not move past 19 Dec, issue the fallback immediately: a non-wildcard certificate for the named hosts, validated over HTTP (this already works for `ndc`, `staging` and `africadevopssummit`)
- [ ] Confirm decision D4 in a comment (fallback is the non-wildcard HTTP-validated certificate; Cloudflare Origin CA only applies if names are proxied and is unverified)
- [ ] After renewal is proven, delete the stale `_acme-challenge` and `_cpanel-dcv-test-record` TXT records
- [ ] Add the 21 and 7 day expiry alerts (see the off-host monitors issue)

```bash
curl -vI --resolve nairobidevops.org:443:<origin-ip> https://nairobidevops.org
echo | openssl s_client -connect <origin-ip>:443 -servername nairobidevops.org 2>/dev/null | openssl x509 -noout -enddate
```

## Acceptance criteria
- Origin expiry is later than 19 Dec 2026 for every named host, proven with the commands above
- The fallback is either live or documented with the exact steps to run
- Cloudflare's edge certificate is not relied on: it does not renew the origin certificate

## References
Task Plan v3.1 S3, System Design v2.1 section 6 (TLS), runbook 2 (certificate renewal failure)

# [S07] R2 bucket lock and lifecycle rules, then remove the test rules
milestone: Phase S: Server baseline
labels: type: task, area: infra, area: security, needs: maintainer, priority: high

## Context
The R2 backup chain works (dump, age encrypt, upload, verify, download, decrypt proven 15 Nov, and the scheduled 22:45 UTC run succeeded). Bucket lock refusing delete and overwrite is proven on a test prefix. The six real rules are not created yet, so backups are not yet protected from a compromised server token and are never deleted. Rules are set only from the Cloudflare dashboard, never from the server.

## Tasks
- [ ] Create the three lock rules: `daily/` 14 days, `weekly/` 30 days, `monthly/` 30 days
- [ ] Create the three lifecycle delete rules: `daily/` after 35 days, `weekly/` after 100, `monthly/` after 400 (locks stay shorter than expiry)
- [ ] Confirm `lifetest/a.txt` is gone (it was due about 17 Nov 18:17 UTC). That is the proof that lifecycle deletion works
- [ ] Delete `locktest/e.txt` now that its lock has expired
- [ ] Delete the `locktest/` and `lifetest/` rules and objects with `rclone delete`
- [ ] Re-run the upload by hand and confirm a lock still refuses an overwrite of a fresh `daily/` object (HTTP 409, `ObjectLockedByBucketPolicy`)

## Acceptance criteria
- Six real rules visible in the dashboard and a locked object cannot be deleted with the server token
- Test prefixes and their rules removed
- The upload script never deletes anything (unchanged)

## References
Task Plan v3.1 S4, System Design v2.1 section 6 (Backups), Infrastructure design v1.4 section 7.3

# [S08] Upload the PHP archive dump to R2 and prove it decrypts
milestone: Phase S: Server baseline
labels: type: task, area: infra, needs: maintainer, priority: medium

## Context
The PHP-era database has only a local dump (`nairobid_jobs_staging-20261114-222604.sql.gz`) and the PHP database is going to be dropped (S15). Nothing may be dropped before an off-server copy is proven readable.

## Tasks
- [ ] Encrypt the dump with the age public key and upload it to R2
- [ ] Download it on the laptop, verify the SHA-256, decrypt with the offline private key
- [ ] Confirm it is a valid SQL dump (`gunzip -t` and a quick `head`)
- [ ] Check whether the PHP production database holds anything worth keeping; if so dump and archive it the same way
- [ ] Record the R2 object keys in a comment

## Acceptance criteria
- The decrypted dump is readable and non-empty
- Object keys recorded so the PHP retirement issue can reference them

## References
Task Plan v3.1 S4, Infrastructure design v1.4 section 7.1

# [S09] Backup hardening: production cron, visible failures, size check, key custody
milestone: Phase S: Server baseline
labels: type: task, area: infra, area: security, needs: maintainer, priority: high

## Context
Staging has a nightly dump and encrypted upload. Production has none yet. Cron mail is disabled, so a failed dump leaves no trace unless the cron line writes one. A silently empty dump is the classic backup failure, and the upload script has no size check yet.

## Tasks
- [ ] Add the production backup cron: `15 22 * * *`, lock `backup-production.lock`, log `backup-production.log`
- [ ] Add an `|| echo ... >> log` suffix to both dump crons so a failure leaves a visible line (the staging dump entry still lacks it)
- [ ] Add the size sanity check to `jobsboard-r2-upload.sh`: fail if a new dump is under 50% of the previous one
- [ ] Verify the age private key is stored offline in two places (password manager and a second physical copy), and never on the server
- [ ] Verify the R2 access key and secret are stored separately from the encrypted archive (the archive also contains them, which does not help after total server loss)
- [ ] After any key rotation run a test decrypt

## Acceptance criteria
- Both environments produce a dump at 22:00 UTC and an uploaded set at 22:45 UTC
- A forced failure leaves a visible log line
- Key custody confirmed in a dated comment (no secrets pasted)

## References
Task Plan v3.1 S4, System Design v2.1 section 6 (Backups), Infrastructure design v1.4 section 7.4

# [S10] Off-host monitors: uptime, freshness and TLS expiry
milestone: Phase S: Server baseline
labels: type: task, area: monitoring, needs: maintainer, priority: high
blocked_by: DEC-D8

## Context
Everything that watches the site currently runs on the same host, so an outage also silences the monitoring. Off-host monitors need no new code and would have caught the certificate problem without anyone remembering a calendar date. A free uptime service also keeps Passenger warm.

## Tasks
- [ ] Uptime monitor on `/jobs`, `/job/health` and one stable job page (once it exists), 5-minute interval, alert after 2 failures
- [ ] Freshness monitor on `/job/health/freshness` (once built in L11), alert on 2 consecutive 503s
- [ ] TLS expiry monitor on the origin using a DNS-only hostname: warning at 21 days, critical at 7 days
- [ ] Route alerts to Telegram with an email fallback (see the alerting issue)
- [ ] Record the monitors and their thresholds in the runbooks

## Acceptance criteria
- Each monitor exists and a forced failure raises an alert
- Thresholds match the SLO table (availability 99.0% per month, p95 under 800 ms warm)

## References
Task Plan v3.1 S5, System Design v2.1 section 10 (Service levels and observability)

# [S11] Dead-man heartbeats for backups and every cron command
milestone: Phase S: Server baseline
labels: type: task, area: monitoring, area: backend, needs: maintainer, priority: high
blocked_by: DEC-D8

## Context
`MAILTO` is easy to miss, so a cron job that never runs is the hardest failure to notice. Every scheduled command pings its own dead-man check on start, success and fail, and a missing ping inside the window alerts. The `MonitoredCommand` base class and ping helper already exist in `apps/common`. The checks themselves and their URLs do not.

## Tasks
- [ ] Backup check: set `HC_PING_URL`, ping on start, success and fail from `jobsboard-r2-upload.sh`
- [ ] Create one check per command with these windows: `sync_source remotive` 9 h, `sync_source weworkremotely` 7 h, `expire_jobs` 25 h, `send_outbox` 30 min, `notify_digest` 25 h, `notify_weekly` 8 d, `check_links` 8 d, `rollup_stats` and `purge_old` 25 h, `import_bundle` 2 h (create these as each command is built)
- [ ] Record each URL in the env files only (`HC_URL_<COMMAND>`), never in git
- [ ] Check the free-tier limit on number of checks; if about 11 is too many, group low-frequency commands under one check
- [ ] Confirm an empty URL disables pinging locally

## Acceptance criteria
- The backup check alerts when a night is missed
- Each command added later has a check and a documented window

## References
Task Plan v3.1 S5, System Design v2.1 section 5 (schedule table) and section 10

# [S12] Backup canary and storage monitor (GitHub Actions)
milestone: Phase S: Server baseline
labels: type: task, area: monitoring, area: ci-cd, needs: maintainer, priority: medium

## Context
Backups failing quietly and a bucket quietly filling up are both invisible without an outside check. A scheduled GitHub Actions job with a read-only R2 token proves a recent, plausible backup exists. It does not prove the backup decrypts; the restore tests do that.

## Tasks
- [ ] Create a read-only R2 token scoped to the bucket and store it as a GitHub Actions secret
- [ ] Scheduled workflow: list the newest `daily/` object and alert if older than 26 hours or smaller than 50% of the median of the last 7
- [ ] Alert on bucket size near 8 GB of the 10 GB free tier, and on an unexpected drop in object count
- [ ] Pin the Actions used to commit SHAs
- [ ] Document that the server token (read and write) and the monitor token (read only) are separate

## Acceptance criteria
- A deliberately skipped backup raises an alert within a day
- The monitor token cannot write or delete (verify)

## References
Task Plan v3.1 S5, System Design v2.1 section 6 (Backups, canary)

# [S13] Alert routing and forced-failure drills
milestone: Phase S: Server baseline
labels: type: task, area: monitoring, area: testing, needs: maintainer, priority: medium
blocked_by: S10, S11, S12

## Context
An alert path that has never fired is an assumption. Critical alerts page immediately through Telegram; warnings go to Telegram without paging; email is the fallback when Telegram is unreachable. Each alert names the component, the symptom and the runbook section.

## Tasks
- [ ] Create the Telegram alert bot and a private alert chat
- [ ] Configure critical routing: site down, certificate under 7 days, backup missed, outbox dead rows, deploy rollback
- [ ] Configure warning routing: source anomaly, skipped budget, freshness near limit, certificate under 21 days, disk or inode above 80%
- [ ] Configure the email fallback
- [ ] Drill one forced failure and one forced missed run for each class: backup, cron command, uptime, canary
- [ ] Record each drill (date, what was forced, how long the alert took) in a comment

## Acceptance criteria
- Every class alerted during its drill, with the runbook reference in the message

## References
Task Plan v3.1 S5, System Design v2.1 section 10 (Alert routing)
