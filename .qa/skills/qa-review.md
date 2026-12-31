# QA review skill

Use when reviewing a change for test adequacy, gate integrity and regression
risk.

## Checklist

1. **Scope and intent** — Does the change match the stated task? Are unrelated
   files untouched?
2. **Test coverage** — Are new/changed behaviours covered at the right layer
   (unit, component, contract, E2E, accessibility)? Are failure paths tested,
   not only happy paths?
3. **Gate integrity** — No lowered thresholds in `frontend/vitest.config.ts`,
   no skipped tests left unexplained, no disabled lint/security rules, no
   bypassed CI checks.
4. **Determinism** — Tests do not depend on live network, real credentials,
   current clock without control, or execution order.
5. **Failure diagnostics** — Assertions identify what failed and why; error
   messages are actionable.
6. **Security handoff** — Any security-sensitive change references
   `.security/SECURITY-POLICY.md` and does not weaken scanner controls.
7. **Evidence** — The author reports actual commands and results; unavailable
   tools are stated, not glossed over.

## Output

Report findings ordered by severity (blocker / should-fix / nit), with file
paths and concrete remediation. If no issues, state what was reviewed and what
commands were run.
