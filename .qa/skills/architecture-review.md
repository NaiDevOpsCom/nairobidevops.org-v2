# Architecture review skill

Use when evaluating structural changes, new modules, dependencies or
cross-cutting concerns.

## Checklist

1. **Boundaries** — Frontend (`frontend/`), backend (`backend/`), contracts
   (`docs/`), security (`.security/`), CI (`.github/`) and QA (`.qa/`) keep clear
   responsibilities. Security policy stays in `.security/`; QA docs must not
   duplicate it.
2. **Dependency direction** — UI code depends on the API client and contracts,
   not backend internals; backend modules avoid circular dependencies; no
   unnecessary new packages.
3. **Contract stability** — Changes to `/job/api/jobs` or `/job/out/<id>` update
   `docs/jobs-api-contract.md`, frontend types and contract tests together.
4. **Data flow and failure modes** — Stale-data handling, retries, error states
   and cache behaviour are explicit; failures never masquerade as empty results.
5. **Security architecture** — Trust boundaries, authentication/authorization,
   secret handling and redirect safety; scanner coverage remains intact.
6. **Operability** — Observability, CI runtime/cost, local reproducibility and
   rollback. Prefer simple, reversible changes.
7. **Context tools** — If `graphify-out/` exists, use the graph to inspect
   relationships before editing; regenerate only through the approved workflow.

## Output

Summarise the current structure, proposed change, trade-offs, risks and a
rollback approach. Call out any decision that requires maintainer approval.
