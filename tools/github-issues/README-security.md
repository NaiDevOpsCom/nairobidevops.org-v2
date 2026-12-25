# Updating issues from the security review

Put `update_security_issues.py` in `tools/github-issues/`. It needs Python 3 and a logged-in GitHub CLI (`gh auth status`). Commit the updated documents to `docs/` first.

From the repository root:

```bash
python3 tools/github-issues/update_security_issues.py plan    # reads GitHub, writes security-plan.json
# edit security-plan.json
python3 tools/github-issues/update_security_issues.py show    # preview, changes nothing
python3 tools/github-issues/update_security_issues.py apply   # makes the changes
```

In `security-plan.json`, set each `target` to an issue number, `"new"` or `"skip"`. Check `candidates`, which are keyword matches and may be wrong. Add your own existing label names to `labels`.

What `apply` changes:

- Adds a "Security review" checklist with document links to the issue description. Existing text stays.
- Adds labels, and sets a milestone only where the issue has none.
- Leaves titles and closed issues alone. Running it again keeps ticked boxes.

Do not commit `security-plan.json` to a public repository.
