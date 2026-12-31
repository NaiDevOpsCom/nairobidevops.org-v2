# Code review skill

Use when reviewing a diff for correctness, maintainability and risk.

## Review order

1. **Correctness** — Does the change do what it claims? Handle edge cases,
   errors, empty states and concurrency where relevant?
2. **Security** — Input validation, output encoding, auth/authz, secrets,
   redirects, file handling and dependency changes. Consult
   `.security/SECURITY-POLICY.md`; never approve weakening a security gate.
3. **Types and contracts** — TypeScript strictness, Python type hints, API
   contract compatibility (`docs/jobs-api-contract.md`).
4. **Tests** — Adequate coverage of behaviour and failure paths; deterministic
   and maintainable.
5. **Readability and patterns** — Consistent with surrounding code, no dead
   code or unnecessary dependencies, clear naming.
6. **Operations** — Logging without sensitive data, performance impact, CI
   workflow correctness, rollback path.

## Feedback format

- Group by severity: **blocker**, **should-fix**, **nit**, **question**.
- Cite file paths and lines; explain impact and suggest a concrete fix.
- Distinguish facts from preferences.
- Acknowledge what was verified and what could not be executed locally.
