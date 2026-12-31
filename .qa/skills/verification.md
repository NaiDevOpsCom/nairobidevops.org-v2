# Verification skill

Use before declaring a task complete.

## Steps

1. **Identify affected checks** from `AGENTS.md` and `docs/quality-gates.md`.
2. **Check tool availability** with `command -v` / `--version`; do not assume.
3. **Run the narrowest meaningful checks first**, then the full relevant gate.
4. **Record exact evidence**: command, exit status, pass/fail counts and key
   output. Keep secrets out of logs.
5. **State what did not run and why** (for example missing MySQL 8, Playwright
   browsers, or pinned security tool). Never imply a skipped check passed.
6. **Confirm scope**: `git status --short` shows only intended changes; existing
   security configs and thresholds were not weakened.
7. **Verify generated artifacts** where relevant (build output exists, JSON/XML
   parses, report file is non-empty).
8. **Provide rollback** for each change group.

## Reporting template

```text
Implemented:
- <file/change>

Verification:
- `<command>` → exit <code>; <result summary>
- `<command>` → not run (<reason>)

Not changed / preserved:
- <security controls, thresholds, paths>

Risks / manual follow-up:
- <items>

Rollback:
- <steps>
```
