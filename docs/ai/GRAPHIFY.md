# Graphify Setup

[Graphify](https://github.com/Graphify-Labs/graphify) builds a persistent knowledge graph from code, docs, and images. It is an **optional, Claude Code-specific** tool — not a project dependency. Contributors using other editors are unaffected.

## What is shared vs local

| Path | Tracked? | Purpose |
|---|---|---|
| `.graphifyignore` | Yes | Shared list of paths excluded from every contributor's graph |
| `graphify-out/` | No | Generated graph, report, and cache; regenerate locally |

Generated output is gitignored because it goes stale quickly and can contain absolute local paths. Do not commit it.

## One-time install

Requires Python 3.10+ and Claude Code. `uv` is the recommended installer; `pipx install graphifyy` also works if `uv` is unavailable.

```bash
uv tool install graphifyy
graphify install          # installs the /graphify Claude Code skill under ~/.claude
graphify hook install     # local hooks: post-commit, post-checkout, post-merge, post-rewrite

graphify hook status      # verify
```

If `graphify` is not found after install, restart your shell or add `~/.local/bin` to `PATH`.

## Usage

Run these from Claude Code in the repository root:

```text
/graphify .                         # full build
/graphify . --update                # incremental refresh
/graphify query "question about codebase"
/graphify path "fileA" "fileB"
/graphify explain "concept name"
```

The local hooks rebuild the graph from code only (AST extraction, no LLM) after commits with changed code, branch switches, merges, and rebases. Docs, papers, and images are not handled by the hooks; run `/graphify . --update` manually for those. That step uses Claude tokens and may incur cost. Use `GRAPHIFY_SKIP_HOOK=1 git <command>` to skip one Git operation. Rebuild logs go to `~/.cache/graphify-rebuild.log`.

Graphify can register a local merge driver for `graphify-out/graph.json`; it is intentionally not used here because the graph is not committed.

To remove the hooks locally: `graphify hook uninstall`.

## Related docs

- [AI Workspace README](README.md)
- [Maintenance](MAINTENANCE.md)
- [Architecture](ARCHITECTURE.md)
