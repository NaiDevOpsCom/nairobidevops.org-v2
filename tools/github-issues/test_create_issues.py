"""Tests for the issue tool, and a validator for the real issue files."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import create_issues as ci

HERE = Path(__file__).resolve().parent
LABELS = json.loads((HERE / "labels.json").read_text())
MILESTONES = json.loads((HERE / "milestones.json").read_text())
LABEL_NAMES = {label["name"] for label in LABELS}
MILESTONE_TITLES = {m["title"] for m in MILESTONES}
M0 = MILESTONES[0]["title"]

SAMPLE = f"""\
# [A1] First thing
milestone: {M0}
labels: type: task, area: infra
state: closed

## Context
Done already.

```bash
# [ZZ9] not a header, inside a fence
```

# [B2] Second thing
milestone: {M0}
labels: type: task, priority: high
blocked_by: A1, C3

## Context
Needs both.

# [C3] Third thing
milestone: {M0}
labels: type: feature
blocked_by: A1

## Context
Needs A1.
"""


class FakeGh(ci.Gh):
    """In-memory GitHub: records calls, assigns issue numbers."""

    def __init__(self) -> None:
        super().__init__("owner/repo")
        self.labels: dict[str, dict[str, str]] = {}
        self.milestone_titles: dict[str, int] = {}
        self.issues: dict[int, dict] = {}
        self.calls: list[str] = []

    def ensure_label(self, label: dict[str, str]) -> None:
        self.labels[label["name"]] = label

    def milestones(self) -> dict[str, int]:
        return dict(self.milestone_titles)

    def create_milestone(self, title: str, description: str) -> None:
        self.milestone_titles[title] = len(self.milestone_titles) + 1

    def existing_issues(self) -> dict[str, dict[str, object]]:
        found = {}
        for number, item in self.issues.items():
            match = ci.MARKER_RE.search(item["body"])
            if match:
                found[match.group(1)] = {"number": number, "body": item["body"], "state": item["state"],
                                         "labels": [{"name": name} for name in item["labels"]]}
        return found

    def create_issue(self, issue: ci.Issue, body: str, labels: list[str]) -> int:
        number = 100 + len(self.issues)
        self.issues[number] = {"title": issue.title, "body": body, "labels": labels,
                               "milestone": issue.milestone, "state": "open"}
        self.calls.append(f"create {issue.key}")
        return number

    def edit_issue(self, number: int, issue: ci.Issue, body: str, labels: list[str],
                   remove_labels: list[str] | None = None) -> None:
        self.issues[number]["body"] = body
        kept = [name for name in self.issues[number]["labels"] if name not in (remove_labels or [])]
        self.issues[number]["labels"] = kept + [name for name in labels if name not in kept]
        self.calls.append(f"edit {issue.key}")

    def close_issue(self, number: int) -> None:
        self.issues[number]["state"] = "closed"
        self.calls.append(f"close {number}")


# ── Parsing ───────────────────────────────────────────────────────────────────


def test_parse_reads_metadata_body_and_ignores_headers_inside_fences() -> None:
    issues = ci.parse_text(SAMPLE)
    assert [i.key for i in issues] == ["A1", "B2", "C3"]
    a1, b2, _ = issues
    assert a1.labels == ["type: task", "area: infra"] and a1.state == "closed"
    assert b2.blocked_by == ["A1", "C3"] and b2.state == "open"
    assert "[ZZ9]" in a1.body  # the fenced fake header stayed in the body


def test_parse_rejects_unknown_metadata() -> None:
    with pytest.raises(ci.IssueError):
        ci.parse_text(f"# [A1] T\nmilestone: {M0}\nowner: me\n\nbody")


# ── Validation and ordering ───────────────────────────────────────────────────


def test_valid_sample_has_no_errors_and_orders_blockers_first() -> None:
    issues = ci.parse_text(SAMPLE)
    assert ci.validate(issues, LABEL_NAMES, MILESTONE_TITLES) == []
    assert [i.key for i in ci.order(issues)] == ["A1", "C3", "B2"]  # C3 before B2, which needs it


def test_validation_catches_the_mistakes_that_would_otherwise_reach_github() -> None:
    bad = ci.parse_text(
        f"# [A1] Same\nmilestone: nope\nlabels: type: task, area: nonsense\nblocked_by: ZZ\n\nbody\n\n"
        f"# [A1] Same\nmilestone: {M0}\nstate: maybe\n\nbody\n\n# [D4] Empty\nmilestone: {M0}\n"
    )
    errors = "\n".join(ci.validate(bad, LABEL_NAMES, MILESTONE_TITLES))
    for expected in ("duplicate key A1", "duplicate title", "unknown milestone", "unknown label",
                     "unknown key 'ZZ'", "state must be", "empty body"):
        assert expected in errors, expected


def test_dependency_cycle_is_reported() -> None:
    issues = ci.parse_text(
        f"# [A1] A\nmilestone: {M0}\nblocked_by: B2\n\nx\n\n# [B2] B\nmilestone: {M0}\nblocked_by: A1\n\nx\n"
    )
    errors = ci.validate(issues, LABEL_NAMES, MILESTONE_TITLES)
    assert any("cycle" in e for e in errors)


# ── The create flow, against a fake GitHub ────────────────────────────────────


def test_full_run_creates_in_dependency_order_with_references_and_blocked_label() -> None:
    gh, issues = FakeGh(), ci.parse_text(SAMPLE)
    stats = ci.run(gh, issues, LABELS, MILESTONES, out=lambda *_: None)
    assert stats == {"created": 3, "skipped": 0, "updated": 0, "closed": 1}
    assert len(gh.labels) == len(LABELS) and len(gh.milestone_titles) == len(MILESTONES)
    assert [c for c in gh.calls if c.startswith("create")] == ["create A1", "create C3", "create B2"]
    a1, c3, b2 = (gh.issues[n] for n in (100, 101, 102))
    assert a1["state"] == "closed"
    assert "#100" in b2["body"] and "#101" in b2["body"] and "(done)" in b2["body"] and "(open)" in b2["body"]
    assert "status: blocked" in b2["labels"]          # C3 is still open
    assert "status: blocked" not in c3["labels"]      # its only blocker (A1) is already delivered
    assert ci.MARKER.format(key="B2") in b2["body"]


def test_second_run_is_idempotent() -> None:
    gh = FakeGh()
    ci.run(gh, ci.parse_text(SAMPLE), LABELS, MILESTONES, out=lambda *_: None)
    before = len(gh.issues)
    stats = ci.run(gh, ci.parse_text(SAMPLE), LABELS, MILESTONES, out=lambda *_: None)
    assert stats["created"] == 0 and stats["skipped"] == 3 and len(gh.issues) == before


def test_update_refreshes_existing_issues_without_duplicating() -> None:
    gh = FakeGh()
    ci.run(gh, ci.parse_text(SAMPLE), LABELS, MILESTONES, out=lambda *_: None)
    changed = ci.parse_text(SAMPLE.replace("Needs A1.", "Needs A1, updated."))
    stats = ci.run(gh, changed, LABELS, MILESTONES, update=True, out=lambda *_: None)
    assert stats["updated"] == 3 and stats["created"] == 0 and len(gh.issues) == 3
    assert "updated." in gh.issues[101]["body"]


def test_update_removes_labels_that_are_no_longer_on_the_issue() -> None:
    gh = FakeGh()
    ci.run(gh, ci.parse_text(SAMPLE), LABELS, MILESTONES, out=lambda *_: None)
    assert "area: infra" in gh.issues[100]["labels"]
    changed = ci.parse_text(SAMPLE.replace("type: task, area: infra", "type: task, area: docs"))
    ci.run(gh, changed, LABELS, MILESTONES, update=True, out=lambda *_: None)
    assert "area: infra" not in gh.issues[100]["labels"]
    assert "area: docs" in gh.issues[100]["labels"]


def test_dry_run_makes_no_calls() -> None:
    lines: list[str] = []
    stats = ci.run(None, ci.parse_text(SAMPLE), LABELS, MILESTONES, out=lines.append)
    assert stats["created"] == 3 and len(lines) == 3


# ── The real issue set ────────────────────────────────────────────────────────

REAL = ci.load_issues(HERE / "issues")


def test_labels_are_well_formed() -> None:
    assert len(LABEL_NAMES) == len(LABELS)
    for label in LABELS:
        assert re.fullmatch(r"[0-9A-F]{6}", label["color"]), label
        assert label["description"] and len(label["description"]) <= 100, label
    assert len({label["color"] for label in LABELS if label["name"].startswith("priority")}) == 4


def test_real_issue_files_are_valid() -> None:
    assert ci.validate(REAL, LABEL_NAMES, MILESTONE_TITLES) == []


def test_real_issue_set_covers_every_phase_and_is_substantial() -> None:
    assert len(REAL) >= 100
    per_milestone = {m: sum(i.milestone == m for i in REAL) for m in MILESTONE_TITLES}
    assert all(count >= 3 for count in per_milestone.values()), per_milestone


def test_every_issue_is_detailed_enough_to_work_from() -> None:
    for issue in REAL:
        where = f"[{issue.key}]"
        assert "## Context" in issue.body, where
        assert len(issue.body) >= 350, f"{where} is too thin ({len(issue.body)} characters)"
        if issue.state == "closed":
            assert "## Delivered" in issue.body, where
        else:
            assert "## Tasks" in issue.body and "- [ ]" in issue.body, f"{where} needs subtasks"
            assert "## Acceptance criteria" in issue.body, where
        assert any(label.startswith("type: ") for label in issue.labels), where
        assert any(label.startswith("priority: ") for label in issue.labels) or issue.state == "closed", where


def test_decisions_and_manual_work_are_labelled() -> None:
    for issue in REAL:
        if issue.key.startswith("DEC"):
            assert "type: decision" in issue.labels, issue.key
    assert any("deadline" in i.labels for i in REAL)
    assert any("needs: maintainer" in i.labels for i in REAL)


def test_the_certificate_deadline_is_critical() -> None:
    cert = next(i for i in REAL if i.key == "S06")
    assert {"priority: critical", "deadline"} <= set(cert.labels)
    assert "19 Dec" in cert.body


# ── Real subprocess path with a stand-in `gh` ────────────────────────────────

FAKE_GH = '''#!/usr/bin/env python3
import json, sys, pathlib
state_file = pathlib.Path(sys.argv[0] + ".state.json")
state = json.loads(state_file.read_text()) if state_file.exists() else {"labels": [], "milestones": [], "issues": [], "log": []}
args = sys.argv[1:]
state["log"].append(args)
def val(flag):
    return args[args.index(flag) + 1] if flag in args else None
def vals(flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]
out = ""
if args[:2] == ["repo", "view"]:
    out = json.dumps({"nameWithOwner": "owner/repo"})
elif args[:2] == ["label", "create"]:
    state["labels"].append({"name": args[2], "color": val("--color")})
elif args[0] == "api" and "--method" not in args:
    out = "".join(f"{i + 1}\\t{t}\\n" for i, t in enumerate(state["milestones"]))
elif args[0] == "api":
    state["milestones"].append([a.split("=", 1)[1] for a in args if a.startswith("title=")][0])
elif args[:2] == ["issue", "list"]:
    out = json.dumps([{"number": i["number"], "body": i["body"], "state": i["state"]} for i in state["issues"]])
elif args[:2] == ["issue", "create"]:
    n = len(state["issues"]) + 1
    state["issues"].append({"number": n, "title": val("--title"), "body": pathlib.Path(val("--body-file")).read_text(),
                            "labels": vals("--label"), "milestone": val("--milestone"), "state": "open"})
    out = f"https://github.com/owner/repo/issues/{n}\\n"
elif args[:2] == ["issue", "close"]:
    state["issues"][int(args[2]) - 1]["state"] = "closed"
elif args[:2] == ["issue", "edit"]:
    state["issues"][int(args[2]) - 1]["body"] = pathlib.Path(val("--body-file")).read_text()
state_file.write_text(json.dumps(state))
sys.stdout.write(out)
'''


def run_cli(tmp_path: Path, *extra: str) -> tuple[int, dict]:
    fake = tmp_path / "fakegh"
    if not fake.exists():
        fake.write_text(FAKE_GH)
        fake.chmod(0o755)
    code = ci.main(["--repo", "owner/repo", "--gh", str(fake), "--delay", "0", *extra])
    return code, json.loads((tmp_path / "fakegh.state.json").read_text())


def test_cli_end_to_end_through_real_subprocess_calls(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, state = run_cli(tmp_path)
    assert code == 0
    assert len(state["labels"]) == len(LABELS) and len(state["milestones"]) == len(MILESTONES)
    assert len(state["issues"]) == len(REAL)
    closed = {i.key for i in REAL if i.state == "closed"}
    assert {i["title"][1:4] for i in state["issues"] if i["state"] == "closed"} >= {"L01", "L02"}
    assert sum(i["state"] == "closed" for i in state["issues"]) == len(closed)

    by_key = {re.match(r"\[([A-Z0-9-]+)\]", i["title"]).group(1): i for i in state["issues"]}
    s06 = by_key["S06"]
    assert "deadline" in s06["labels"] and "priority: critical" in s06["labels"]
    # S06 is blocked by the (open) www decision: label added, reference points at its real number
    assert "status: blocked" in s06["labels"]
    assert f"#{by_key['DEC-D2']['number']}" in s06["body"]
    # an issue whose blockers are all delivered is not marked blocked
    assert "status: blocked" not in by_key["L07A"]["labels"] or any(
        next(r for r in REAL if r.key == b).state == "open" for b in next(r for r in REAL if r.key == "L07A").blocked_by
    )
    # blockers were created before the issues that depend on them
    for issue in REAL:
        for blocker in issue.blocked_by:
            assert by_key[blocker]["number"] < by_key[issue.key]["number"], (issue.key, blocker)

    # second run changes nothing
    creates_before = sum(1 for c in state["log"] if c[:2] == ["issue", "create"])
    code, state = run_cli(tmp_path)
    assert code == 0
    assert sum(1 for c in state["log"] if c[:2] == ["issue", "create"]) == creates_before
    assert len(state["issues"]) == len(REAL)
    assert "skipped" in capsys.readouterr().out


def test_dry_run_cli_needs_no_gh(capsys: pytest.CaptureFixture[str]) -> None:
    assert ci.main(["--dry-run"]) == 0
    assert "files are valid" in capsys.readouterr().out


def test_rate_limit_is_retried_but_other_errors_are_not(monkeypatch: pytest.MonkeyPatch) -> None:
    class Proc:
        def __init__(self, code: int, err: str = "", out: str = "") -> None:
            self.returncode, self.stderr, self.stdout = code, err, out

    calls = {"n": 0}
    answers = [Proc(1, "You have exceeded a secondary rate limit"), Proc(0, out="ok")]
    monkeypatch.setattr(ci.subprocess, "run", lambda *a, **k: (calls.__setitem__("n", calls["n"] + 1), answers.pop(0))[1])
    monkeypatch.setattr(ci.time, "sleep", lambda s: None)
    assert ci.Gh("o/r").run("issue", "list") == "ok" and calls["n"] == 2

    monkeypatch.setattr(ci.subprocess, "run", lambda *a, **k: Proc(1, "HTTP 404: Not Found"))
    with pytest.raises(RuntimeError, match="404"):
        ci.Gh("o/r").run("issue", "list")


def test_campaign_issues_explain_how_they_will_be_tackled() -> None:
    campaign = [i for i in REAL if i.key.startswith("CAMP")]
    assert len(campaign) >= 15
    for issue in campaign:
        assert "area: campaigns" in issue.labels, issue.key
        assert "## Approach" in issue.body or issue.key == "CAMP00", f"{issue.key} needs an Approach section"
    epic = next(i for i in campaign if i.key == "CAMP00")
    assert set(epic.blocked_by) == {i.key for i in campaign if i.key != "CAMP00"}  # the epic tracks every child


def test_campaign_lanes_follow_the_agreed_phasing() -> None:
    by_key = {i.key: i for i in REAL}
    manual = ("CAMP01", "CAMP02", "CAMP03", "CAMP04", "CAMP05", "CAMP06", "CAMP07", "CAMP08", "CAMP09", "CAMP13", "CAMP14", "CAMP15")
    auto = ("CAMP10", "CAMP11", "CAMP12", "CAMP16", "CAMP17")
    assert all(by_key[k].milestone == "Phase 5: Growth" for k in manual)
    assert all(by_key[k].milestone == "Phase 6: Monetisation" for k in auto)
    assert "CAMP15" in by_key["CAMP10"].blocked_by  # no feed work before the pilot has answered


def test_dashboard_issues_follow_the_agreed_design() -> None:
    by_key = {i.key: i for i in REAL}
    dash = [i for i in REAL if i.key.startswith("DASH")]
    assert len(dash) == 22
    assert all("area: dashboard" in i.labels for i in dash)
    for issue in dash:
        if issue.state == "open" and issue.key != "DASH00":
            assert "## Approach" in issue.body, f"{issue.key} needs an Approach section"
    epic = by_key["DASH00"]
    assert set(epic.blocked_by) == {i.key for i in dash if i.key != "DASH00"}
    # phasing from the design document
    phase_l = {"DASH01", "DASH02", "DASH03", "DASH04", "DASH05", "DASH19"}
    phase_1 = {"DASH06", "DASH07", "DASH08", "DASH09", "DASH20", "DASH21"}
    assert {k for k in phase_l if by_key[k].milestone == "Phase L: Local build"} == phase_l
    assert {k for k in phase_1 if by_key[k].milestone == "Phase 1: First deploy to staging"} == phase_1
    assert all(by_key[f"DASH{n}"].milestone == "Phase 5: Growth" for n in range(10, 19))
    # the decision log is already delivered; the design document is referenced
    assert by_key["DASH01"].state == "closed"
    assert all("docs/admin-dashboard-design.md" in by_key[k].body for k in ("DASH00", "DASH01", "DASH02"))


def test_dashboard_replaces_the_old_analytics_page_and_overlaps_are_pointed_at_it() -> None:
    by_key = {i.key: i for i in REAL}
    assert "DASH10" in by_key["GR01"].blocked_by and "Analytics admin page" not in by_key["GR01"].title
    assert "DASH07" in by_key["L13B"].body


def test_critical_alert_classes_from_the_design_all_have_an_owner_issue() -> None:
    body = {i.key: i.body for i in REAL}
    assert "09:15" in body["DASH05"] and "09:15" in body["DASH06"]      # the late-digest check
    assert "48 hours" in body["DASH05"]                                    # submission waiting
    assert "certificate" in body["DASH06"].lower() and "backup" in body["DASH06"].lower()
    assert "dead" in body["DASH05"].lower()                                # dead outbox rows
