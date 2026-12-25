#!/usr/bin/env python3
"""Find related issues and add the security review tasks to them.

plan   read GitHub, write security-plan.json for you to edit
show   preview the changes from the edited plan
apply  make the changes
"""
import difflib, json, os, re, subprocess, sys
from pathlib import Path

PLAN = Path(__file__).with_name("security-plan.json")

# key: (title, milestone prefix, search terms, docs, sub-tasks)
ITEMS = {
 "docs": ("Reconcile security doc edits with the current PRD", "Phase S", ["PRD", "API contract"], ["ndc-job-prd", "jobs-api-contract"],
   ["Confirm which PRD, System Design, Task Plan and Brief are current", "Apply the security edits without overwriting newer work"]),
 "cert": ("Confirm the origin TLS certificate", "Phase S", ["S3", "certificate", "AutoSSL"], ["task-plan", "system-design"],
   ["Record the current expiry from the origin", "Issue a replacement if it lapsed or will not renew"]),
 "2fa": ("Enable 2FA on every account under the application", "Phase S", ["2FA", "SEC-12", "registrar lock"], ["ndc-job-prd", "task-plan"],
   ["Host, GitHub, Cloudflare, NameSilo and admin mailbox", "Store recovery codes offline"]),
 "ssh": ("Move SSH to key login", "Phase S", ["SSH", "password login"], ["task-plan", "system-design"],
   ["Test key login in a second session", "Disable password login, or record the host's refusal"]),
 "admin": ("Harden Django admin access", "Phase L", ["L13", "SEC-8", "admin", "TOTP"], ["ndc-job-prd", "system-design", "task-plan", "project-brief"],
   ["Read the admin path from ADMIN_PATH and never commit it", "Enforce TOTP server-side, with recovery codes",
    "Wrap custom admin views in admin_view", "Add a login rate limit and an SSH command to clear blocks",
    "Test /admin/ 404, missing TOTP, non-staff and no-store"]),
 "alerts": ("Alert on admin logins and lockouts", "Phase L", ["L14", "alert", "lockout"], ["system-design", "task-plan"],
   ["Send a Telegram warning on each admin login and lockout", "Keep raw IPs and the admin path out of messages", "Prove with a test lockout"]),
 "redirect": ("Refuse redirects for links that failed validation", "Phase L", ["L12", "redirect", "apply_url"], ["jobs-api-contract", "ndc-job-prd"],
   ["Return 404 from /job/out/<id> when apply_url_status has failed", "Keep redirecting unchecked links",
    "Add tests, and the same rule in stub_api.py if it serves this path"]),
 "cache": ("Set cache headers on the jobs API", "Phase L", ["L11", "Cache-Control", "cache"], ["jobs-api-contract", "system-design"],
   ["Set Cache-Control and the 60 s server cache from the contract", "Add tests"]),
 "access": ("Validate Cloudflare Access tokens at the origin", "Phase 5", ["Cloudflare Access", "proxy"], ["system-design"],
   ["Only if proxying: verify signature, audience and expiry", "Confirm a direct-to-origin request is refused"]),
 "decide": ("Decide lockout rule, salary sort and tag search", "Phase L", ["salary_desc", "lockout", "tag search"], ["ndc-job-prd", "jobs-api-contract"],
   ["Decide the per-username lockout rule", "Decide whether to remove salary_desc from launch", "Decide whether to defer tag search"]),
}


def gh(*args, stdin=None):
    r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()}")
    return r.stdout


def repo():
    return json.loads(gh("repo", "view", "--json", "url,visibility,defaultBranchRef"))


def issues():
    return json.loads(gh("issue", "list", "--state", "all", "--limit", "1000",
                         "--json", "number,title,body,state,labels,milestone"))


def marks(key):
    return f"<!-- security-review:{key} -->", f"<!-- /security-review:{key} -->"


def score(issue, terms):
    total = 0
    for term in terms:
        rx = re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w-])", re.I)
        total += 3 * bool(rx.search(issue["title"])) + bool(rx.search(issue["body"] or ""))
    return total


def make_plan():
    if PLAN.exists():
        sys.exit(f"{PLAN.name} exists. Delete it to plan again.")
    all_issues, plan = issues(), {}
    for key, (title, _, terms, _, _) in ITEMS.items():
        done = [i for i in all_issues if marks(key)[0] in (i["body"] or "") or i["title"] == title]
        ranked = sorted(((score(i, terms), i) for i in all_issues), key=lambda p: -p[0])
        found = [f"#{i['number']} [{i['state']}] {i['title']} ({(i['milestone'] or {}).get('title', 'no milestone')})"
                 for s, i in ranked[:5] if s >= 3]
        target = done[0]["number"] if done else ("" if found else "new")
        plan[key] = {"title": title, "target": target, "labels": ["security"], "candidates": found}
    PLAN.write_text(json.dumps(plan, indent=2) + "\n")
    print(f"Wrote {PLAN}\nSet each empty target to an issue number, \"new\" or \"skip\".")


def block(key, old_body, info):
    _, _, _, docs, tasks = ITEMS[key]
    start, end = marks(key)
    ticked = set()
    if start in old_body and end in old_body:
        old = old_body.split(start)[1].split(end)[0]
        ticked = set(re.findall(r"^- \[[xX]\] (.+)$", old, re.M))
    lines = [start, "### Security review", ""]
    lines += [f"- [{'x' if t in ticked else ' '}] {t}" for t in tasks]
    base = f"{info['url']}/blob/{info['defaultBranchRef']['name']}/docs"
    lines += ["", "References: " + ", ".join(f"[{d}]({base}/{d}.md)" for d in docs), end]
    return "\n".join(lines)


def merged(key, body, info):
    start, end = marks(key)
    new = block(key, body, info)
    if start in body and end in body:
        return body.split(start)[0] + new + body.split(end, 1)[1]
    return (body.rstrip() + "\n\n" + new).lstrip()


def run(write):
    plan, info = json.loads(PLAN.read_text()), repo()
    if write and info["visibility"] == "PUBLIC" and os.environ.get("ALLOW_PUBLIC") != "1":
        sys.exit("Stopped: public repository, and these describe open security gaps. Set ALLOW_PUBLIC=1 to override.")
    by_number = {i["number"]: i for i in issues()}
    empty = [k for k, v in plan.items() if v["target"] == ""]
    if empty:
        sys.exit(f"Set a target for: {', '.join(empty)}")
    # Check every target before changing anything
    for key, entry in plan.items():
        t = entry["target"]
        if t in ("new", "skip"):
            continue
        if t not in by_number:
            sys.exit(f"{key}: issue {t!r} not found (use a plain number)")
        if by_number[t]["state"] != "OPEN":
            sys.exit(f"{key}: #{t} is closed. Use \"new\" to open a follow-up.")
    numbers = [v["target"] for v in plan.values() if isinstance(v["target"], int)]
    if len(numbers) != len(set(numbers)):
        print("Note: one issue receives more than one security section.")
    milestones = gh("api", "repos/{owner}/{repo}/milestones?state=open&per_page=100", "--jq", ".[].title").splitlines()
    existing = {l["name"] for l in json.loads(gh("label", "list", "--limit", "200", "--json", "name"))}
    wanted = {l for v in plan.values() if v["target"] != "skip" for l in v["labels"]}
    unknown = wanted - existing - {"security"}
    if unknown:
        sys.exit(f"Unknown labels: {', '.join(sorted(unknown))}")
    if write and "security" in wanted - existing:
        gh("label", "create", "security", "--color", "B60205")

    for key, entry in plan.items():
        t = entry["target"]
        if t == "skip":
            continue
        title, prefix = ITEMS[key][0], ITEMS[key][1]
        milestone = next((m for m in milestones if m.startswith(prefix + ":")), None)
        if t == "new":
            # A rerun must not create the same issue twice
            if any(marks(key)[0] in (i["body"] or "") for i in by_number.values()):
                print(f"\n== {key}: already created, skipped")
                continue
            print(f"\n== {key}: NEW '{title}' | {milestone or 'no milestone'} | {entry['labels']}")
            body = merged(key, "", info)
            print(body)
            if write:
                args = ["issue", "create", "--title", title, "--body-file", "-"]
                for label in entry["labels"]:
                    args += ["--label", label]
                if milestone:
                    args += ["--milestone", milestone]
                print(gh(*args, stdin=body).strip())
            continue
        # Read again so an earlier edit to the same issue is kept
        issue = json.loads(gh("issue", "view", str(t), "--json", "body,title,milestone"))
        old = (issue["body"] or "").replace("\r\n", "\n")
        new = merged(key, old, info)
        add_ms = milestone if not issue["milestone"] else None
        print(f"\n== {key}: UPDATE #{t} {issue['title']} | +labels {entry['labels']} | +milestone {add_ms}")
        print("\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="")))
        if write:
            args = ["issue", "edit", str(t), "--body-file", "-"]
            for label in entry["labels"]:
                args += ["--add-label", label]
            if add_ms:
                args += ["--milestone", add_ms]
            gh(*args, stdin=new)
    if not write:
        print("\nPreview only. Nothing changed.")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command == "plan":
        make_plan()
    elif command in ("show", "apply"):
        run(command == "apply")
    else:
        sys.exit(__doc__)
