#!/usr/bin/env python3
"""Create labels, milestones and issues for the NDC jobs board from Markdown files.

    python tools/github-issues/create_issues.py --dry-run                  # validate only, no GitHub calls
    python tools/github-issues/create_issues.py --repo OWNER/REPO          # create everything

Needs the GitHub CLI (`gh`), already logged in with `gh auth login`. No token is read or
stored by this script. Standard library only.

Safe to re-run: each issue carries a hidden marker (`<!-- ndc-issue-key: S01 -->`) and
issues whose marker already exists are skipped (use --update to refresh their text).

Issue file format (issues/*.md), one block per issue:

    # [KEY] Title
    milestone: Phase S: Server baseline
    labels: type: task, area: infra, priority: high
    blocked_by: S01, S02            (optional, issue keys)
    state: open                     (optional: open or closed; closed = already delivered)

    ## Context
    Markdown body...

A header line inside a ``` fence is ignored. Labels and milestones must exist in
labels.json / milestones.json; they are created in GitHub automatically.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKER = "<!-- ndc-issue-key: {key} -->"
MARKER_RE = re.compile(r"<!-- ndc-issue-key: ([A-Z0-9-]+) -->")
HEADER_RE = re.compile(r"^# \[(?P<key>[A-Z][A-Z0-9-]*)\] (?P<title>\S.*)$")
META_RE = re.compile(r"^(?P<k>[a-z_]+):\s*(?P<v>.*)$")
META_KEYS = {"milestone", "labels", "blocked_by", "state"}
BLOCKED_LABEL = "status: blocked"
MAX_BODY = 60_000  # GitHub's hard limit is 65,536 characters
MAX_TITLE = 200


class IssueError(Exception):
    """Raised for malformed issue files."""


@dataclass
class Issue:
    key: str
    title: str
    milestone: str
    labels: list[str]
    blocked_by: list[str]
    state: str
    body: str
    source: str
    number: int | None = field(default=None)


# ── Parsing ───────────────────────────────────────────────────────────────────


def parse_text(text: str, source: str = "<text>") -> list[Issue]:
    blocks: list[tuple[str, str, list[str]]] = []  # (key, title, lines)
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else HEADER_RE.match(line)
        if match:
            blocks.append((match["key"], match["title"].strip(), []))
        elif blocks:
            blocks[-1][2].append(line)

    issues: list[Issue] = []
    for key, title, lines in blocks:
        meta: dict[str, str] = {}
        index = 0
        while index < len(lines) and lines[index].strip():
            m = META_RE.match(lines[index])
            if not m or m["k"] not in META_KEYS:
                raise IssueError(f"{source}: [{key}] bad metadata line {lines[index]!r}")
            meta[m["k"]] = m["v"].strip()
            index += 1
        body = "\n".join(lines[index:]).strip()
        issues.append(
            Issue(
                key=key,
                title=title,
                milestone=meta.get("milestone", ""),
                labels=_split(meta.get("labels", "")),
                blocked_by=_split(meta.get("blocked_by", "")),
                state=meta.get("state", "open") or "open",
                body=body,
                source=source,
            )
        )
    return issues


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def load_issues(directory: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in sorted(directory.glob("*.md")):
        issues.extend(parse_text(path.read_text(encoding="utf-8"), path.name))
    return issues


# ── Validation and ordering ───────────────────────────────────────────────────


def validate(issues: list[Issue], label_names: set[str], milestone_titles: set[str]) -> list[str]:
    errors: list[str] = []
    keys = [i.key for i in issues]
    for key in {k for k in keys if keys.count(k) > 1}:
        errors.append(f"duplicate key {key}")
    titles = [i.title.lower() for i in issues]
    for issue in issues:
        where = f"{issue.source} [{issue.key}]"
        if titles.count(issue.title.lower()) > 1:
            errors.append(f"{where}: duplicate title {issue.title!r}")
        if len(issue.title) > MAX_TITLE:
            errors.append(f"{where}: title longer than {MAX_TITLE}")
        if issue.milestone not in milestone_titles:
            errors.append(f"{where}: unknown milestone {issue.milestone!r}")
        for name in issue.labels:
            if name not in label_names:
                errors.append(f"{where}: unknown label {name!r}")
        if issue.state not in {"open", "closed"}:
            errors.append(f"{where}: state must be open or closed, got {issue.state!r}")
        if len(issue.body) > MAX_BODY:
            errors.append(f"{where}: body is {len(issue.body)} characters (limit {MAX_BODY})")
        if not issue.body:
            errors.append(f"{where}: empty body")
        for blocker in issue.blocked_by:
            if blocker not in keys:
                errors.append(f"{where}: blocked_by unknown key {blocker!r}")
            if blocker == issue.key:
                errors.append(f"{where}: blocked by itself")
    if not errors:
        try:
            order(issues)
        except IssueError as exc:
            errors.append(str(exc))
    return errors


def order(issues: list[Issue]) -> list[Issue]:
    """Topological order (blockers first), keeping file order otherwise."""
    by_key = {i.key: i for i in issues}
    done: set[str] = set()
    result: list[Issue] = []
    visiting: list[str] = []

    def visit(issue: Issue) -> None:
        if issue.key in done:
            return
        if issue.key in visiting:
            cycle = " -> ".join([*visiting[visiting.index(issue.key) :], issue.key])
            raise IssueError(f"dependency cycle: {cycle}")
        visiting.append(issue.key)
        for blocker in issue.blocked_by:
            visit(by_key[blocker])
        visiting.pop()
        done.add(issue.key)
        result.append(issue)

    for issue in issues:
        visit(issue)
    return result


# ── GitHub CLI wrapper ────────────────────────────────────────────────────────


class Gh:
    def __init__(self, repo: str, binary: str = "gh") -> None:
        self.repo = repo
        self.binary = binary

    RETRIES = 4
    RATE_LIMIT_HINTS = ("rate limit", "secondary rate", "abuse detection", "try again later")

    def run(self, *args: str) -> str:
        """Run gh; retry with a growing pause when GitHub says we are going too fast."""
        for attempt in range(1, self.RETRIES + 1):
            proc = subprocess.run(  # noqa: S603 - arguments are built here, never from a shell string
                [self.binary, *args], capture_output=True, text=True, check=False
            )
            if proc.returncode == 0:
                return proc.stdout
            message = (proc.stderr.strip() or proc.stdout.strip())
            limited = any(hint in message.lower() for hint in self.RATE_LIMIT_HINTS)
            if limited and attempt < self.RETRIES:
                time.sleep(30 * attempt)
                continue
            raise RuntimeError(f"gh {' '.join(args[:3])} failed: {message}")
        raise RuntimeError("unreachable")  # pragma: no cover

    def detect_repo(self) -> str:
        return json.loads(self.run("repo", "view", "--json", "nameWithOwner"))["nameWithOwner"]

    def ensure_label(self, label: dict[str, str]) -> None:
        self.run("label", "create", label["name"], "--color", label["color"],
                 "--description", label["description"], "--force", "--repo", self.repo)

    def milestones(self) -> dict[str, int]:
        out = self.run("api", "--paginate", f"repos/{self.repo}/milestones?state=all&per_page=100",
                       "--jq", '.[] | "\\(.number)\\t\\(.title)"')
        found: dict[str, int] = {}
        for line in out.splitlines():
            number, _, title = line.partition("\t")
            found[title] = int(number)
        return found

    def create_milestone(self, title: str, description: str) -> None:
        self.run("api", f"repos/{self.repo}/milestones", "--method", "POST",
                 "-f", f"title={title}", "-f", f"description={description}")

    def existing_issues(self) -> dict[str, dict[str, object]]:
        out = self.run("issue", "list", "--repo", self.repo, "--state", "all", "--limit", "2000",
                       "--json", "number,body,state,labels")
        found: dict[str, dict[str, object]] = {}
        for item in json.loads(out or "[]"):
            match = MARKER_RE.search(item.get("body") or "")
            if match:
                found[match.group(1)] = item
        return found

    def create_issue(self, issue: Issue, body: str, labels: list[str]) -> int:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
            handle.write(body)
            path = handle.name
        args = ["issue", "create", "--repo", self.repo, "--title", f"[{issue.key}] {issue.title}",
                "--body-file", path, "--milestone", issue.milestone]
        for name in labels:
            args += ["--label", name]
        url = self.run(*args).strip().splitlines()[-1]
        match = re.search(r"/issues/(\d+)$", url)
        if not match:
            raise RuntimeError(f"could not read the issue number from {url!r}")
        return int(match.group(1))

    def edit_issue(self, number: int, issue: Issue, body: str, labels: list[str],
                   remove_labels: list[str] | None = None) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
            handle.write(body)
            path = handle.name
        args = ["issue", "edit", str(number), "--repo", self.repo, "--title", f"[{issue.key}] {issue.title}",
                "--body-file", path, "--milestone", issue.milestone]
        for name in labels:
            args += ["--add-label", name]
        for name in remove_labels or []:
            args += ["--remove-label", name]
        self.run(*args)

    def close_issue(self, number: int) -> None:
        self.run("issue", "close", str(number), "--repo", self.repo, "--reason", "completed",
                 "--comment", "Delivered before issue tracking started. See the Delivered section.")


# ── Body composition ──────────────────────────────────────────────────────────


def compose_body(issue: Issue, by_key: dict[str, Issue]) -> str:
    parts = [issue.body]
    if issue.blocked_by:
        lines = []
        for blocker_key in issue.blocked_by:
            blocker = by_key[blocker_key]
            ref = f"#{blocker.number}" if blocker.number else blocker_key
            mark = "done" if blocker.state == "closed" else "open"
            lines.append(f"- {ref} `{blocker_key}` {blocker.title} ({mark})")
        parts.append("## Blocked by\n" + "\n".join(lines))
    parts.append(f"---\nPlan key: `{issue.key}`\n{MARKER.format(key=issue.key)}")
    return "\n\n".join(parts) + "\n"


def labels_for(issue: Issue, by_key: dict[str, Issue]) -> list[str]:
    labels = list(issue.labels)
    open_blockers = [k for k in issue.blocked_by if by_key[k].state != "closed"]
    if open_blockers and issue.state != "closed" and BLOCKED_LABEL not in labels:
        labels.append(BLOCKED_LABEL)
    return labels


# ── Orchestration ─────────────────────────────────────────────────────────────


def run(
    gh: Gh | None,
    issues: list[Issue],
    labels: list[dict[str, str]],
    milestones: list[dict[str, str]],
    *,
    update: bool = False,
    only: set[str] | None = None,
    delay: float = 0.0,
    out=print,
) -> dict[str, int]:
    stats = {"created": 0, "skipped": 0, "updated": 0, "closed": 0}
    ordered = order(issues)
    by_key = {i.key: i for i in issues}
    selected = [i for i in ordered if not only or i.key in only]
    if only:  # a selected issue may need the numbers of blockers that already exist
        missing = {b for i in selected for b in i.blocked_by} - {i.key for i in selected}
    else:
        missing = set()

    if gh is None:  # dry run
        for issue in selected:
            out(f"  would create [{issue.key}] {issue.title}  ({issue.milestone}; {', '.join(issue.labels)})")
        stats["created"] = len(selected)
        return stats

    for label in labels:
        gh.ensure_label(label)
    out(f"labels: {len(labels)} ensured")
    existing_milestones = gh.milestones()
    for milestone in milestones:
        if milestone["title"] not in existing_milestones:
            gh.create_milestone(milestone["title"], milestone["description"])
            out(f"milestone created: {milestone['title']}")
    existing = gh.existing_issues()
    for key, item in existing.items():
        if key in by_key:
            by_key[key].number = int(item["number"])  # type: ignore[arg-type]
    if missing - existing.keys():
        raise RuntimeError(f"--only needs these blockers to exist first: {sorted(missing - existing.keys())}")

    for issue in selected:
        body = compose_body(issue, by_key)
        issue_labels = labels_for(issue, by_key)
        if issue.key in existing:
            if update:
                current = {label["name"] for label in existing[issue.key].get("labels", [])}  # type: ignore[union-attr]
                remove = sorted(current - set(issue_labels))
                gh.edit_issue(issue.number or 0, issue, body, issue_labels, remove)
                stats["updated"] += 1
                out(f"updated  #{issue.number} [{issue.key}]")
            else:
                stats["skipped"] += 1
                out(f"skipped  #{issue.number} [{issue.key}] (exists)")
            continue
        issue.number = gh.create_issue(issue, body, issue_labels)
        stats["created"] += 1
        out(f"created  #{issue.number} [{issue.key}] {issue.title}")
        if issue.state == "closed":
            gh.close_issue(issue.number)
            stats["closed"] += 1
        if delay:
            time.sleep(delay)  # stay clear of GitHub's secondary rate limits
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", help="OWNER/REPO (default: the repo of the current directory)")
    parser.add_argument("--dry-run", action="store_true", help="validate and print the plan; no GitHub calls")
    parser.add_argument("--update", action="store_true", help="refresh title, body, labels, milestone of existing issues")
    parser.add_argument("--only", nargs="+", metavar="KEY", help="only these issue keys")
    parser.add_argument("--delay", type=float, default=1.0, help="seconds between creations (default 1)")
    parser.add_argument("--gh", default="gh", help="path to the gh binary")
    args = parser.parse_args(argv)

    labels = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
    milestones = json.loads((HERE / "milestones.json").read_text(encoding="utf-8"))
    issues = load_issues(HERE / "issues")
    errors = validate(issues, {label["name"] for label in labels}, {m["title"] for m in milestones})
    if errors:
        print("Issue files are invalid:", *errors, sep="\n  ", file=sys.stderr)
        return 1
    print(f"{len(issues)} issues, {len(labels)} labels, {len(milestones)} milestones: files are valid")

    gh: Gh | None = None
    if not args.dry_run:
        gh = Gh(args.repo or "", args.gh)
        gh.repo = args.repo or gh.detect_repo()
        print(f"repository: {gh.repo}")
    stats = run(gh, issues, labels, milestones, update=args.update,
                only=set(args.only) if args.only else None, delay=0 if args.dry_run else args.delay)
    print("summary:", ", ".join(f"{k} {v}" for k, v in stats.items()))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # for example `... --dry-run | head`
        sys.exit(0)
