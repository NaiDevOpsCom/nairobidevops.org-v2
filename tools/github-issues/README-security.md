# Updating issues from the security review

Put `update_security_issues.py` in `tools/github-issues/`. It needs Python 3 and a logged-in GitHub CLI (`gh auth status`). Push the updated documents to `docs/` on the repository's default branch before running `apply`, because generated links always point to that branch.

From the repository root:

```bash
python3 tools/github-issues/update_security_issues.py plan    # reads GitHub, writes security-plan.json
# edit security-plan.json
python3 tools/github-issues/update_security_issues.py show    # preview, changes nothing
python3 tools/github-issues/update_security_issues.py apply   # makes the changes
```

In `security-plan.json`, set each `target` to an issue number, `"new"` or `"skip"`. Check `candidates`, which are keyword matches and may be wrong. Add your own existing label names to `labels`.

On a public repository these checklists describe open security gaps, so `apply` stops unless `ALLOW_PUBLIC=1` is set. Review `security-plan.json` carefully before explicitly opting in:

```bash
ALLOW_PUBLIC=1 python3 tools/github-issues/update_security_issues.py apply
```

What `apply` changes:

- Adds a "Security review" checklist with document links to the issue description. Existing text stays.
- Adds labels, and sets a milestone only where the issue has none.
- Leaves titles alone. A target that points at a closed issue stops `apply` before anything changes; change that target to `"new"` or `"skip"`. Running it again keeps ticked boxes.

Do not commit `security-plan.json` to a public repository.
