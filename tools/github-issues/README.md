# GitHub issues for the NDC jobs board

The whole project plan (PRD v4.1, System Design v2.1, Task Plan v3.1) as GitHub issues, plus a
small tool that creates them. Nothing here talks to GitHub until you run the create command.

## What you get

| | |
|---|---|
| Issues | About 157, one per task, each with Context, Tasks (checkbox subtasks), Acceptance criteria and References |
| Campaigns | A set of `CAMP*` issues for partner and community cards on job pages (manual lane in Phase 5, auto lane in Phase 6), tracked by the `CAMP00` epic |
| Dashboard | A set of `DASH*` issues for the role-aware admin dashboard (panels, attention engine, instant alerts, interactive charts, leadership summary), tracked by the `DASH00` epic and specified in `docs/admin-dashboard-design.md` |
| Milestones | 8, one per phase: S (server baseline), L (local build), 1 (staging), 2 (public surface), 3 (Telegram), 4 (launch), 5 (growth), 6 (monetisation) |
| Labels | 29, created automatically with colours, grouped by prefix: `type:`, `area:`, `priority:`, `status:`, `needs:`, `deadline` |
| Dependencies | Each issue lists `Blocked by #N` with live issue numbers, and open blockers add the `status: blocked` label |
| Delivered work | Finished tasks (L01, L02, L04, L04X, L05, L06) are created already closed, with a "Delivered" section, so the history is complete |

Colour scheme: type is blue and purple, areas are distinct hues, priority runs red (critical),
orange (high), yellow (medium), green (low), `status: blocked` is grey, `needs: maintainer` is
salmon (only you can do it), `deadline` is bright red.

## Create everything

Prerequisites: the GitHub CLI (`gh`), logged in with `gh auth login`, and Python 3.9 or newer.
No token is read or stored by the script; it uses your own `gh` login.

```bash
# 1. Check the files without touching GitHub
python tools/github-issues/create_issues.py --dry-run

# 2. Create labels, milestones and issues (run from inside the repo, or pass --repo)
python tools/github-issues/create_issues.py --repo OWNER/REPO
```

It takes a couple of minutes (a pause between creations keeps clear of GitHub's rate limits, and
rate-limit errors are retried automatically).

## Safe to re-run

Each issue carries a hidden marker, so running the command again skips anything that exists.

| Command | Effect |
|---|---|
| `... --repo OWNER/REPO` | Create what is missing, skip the rest |
| `... --repo OWNER/REPO --update` | Also refresh title, body, labels and milestone of existing issues |
| `... --repo OWNER/REPO --only S06 S01` | Only these keys (their blockers must already exist) |
| `... --dry-run` | Validate and print the plan, no GitHub calls |

## Editing the plan

Issues live in `issues/*.md`, one block per issue:

```
# [KEY] Title
milestone: Phase S: Server baseline
labels: type: task, area: infra, priority: high
blocked_by: S01, S02
state: open

## Context
...
```

- `state: closed` creates the issue already closed (for delivered work)
- Labels and milestones must exist in `labels.json` and `milestones.json`
- Edit a file, run the tests, then `--update` to push the change

Run the checks whenever you edit anything:

```bash
cd tools/github-issues && python -m pytest -q
```

The tests fail on an unknown label or milestone, a missing or circular dependency, a duplicate
key or title, an issue without Tasks and Acceptance criteria, or a deadline issue that has lost
its `critical` priority. They also run the whole create flow against a stand-in `gh`.

## Suggested order of work

1. The `priority: critical` and `deadline` issues first (the certificate, S06)
2. Everything labelled `needs: maintainer` in Phase S can run in parallel with the code
3. Then follow the dependency chain in Phase L: L04A* and L07A first, then the pipeline, API, pages
4. Use the milestone view as the board: a phase is done when all its issues are closed
