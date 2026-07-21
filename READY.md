# Formal deployment review — qs-80r

- decision: **REVIEW_READY**
- reviewed_at: `2026-07-20`
- baseline: `origin/main@a910507ba1dbe5b80cf0b7eb03c99970d6c576b5`
- branch/head: `agent/qs-80r-import-mermaid@a971f337549c`
- publication: local-only; no PR; rebased onto baseline
- inventory: 8 files, +402/-87; no data assets
- scope: deterministic AST import graph injected into docs at mkdocs build time
- architecture: one generator is the graph SoT; import-linter remains the separate enforcement mechanism
- review_fix: removed a brittle test that required known dependency cycles to remain forever
- correctness/security/performance: stdlib-only bounded repository scan; deterministic rendering; missing markers fail closed
- verification: 10 pytest passed; scoped ruff/format passed; `uv run --extra docs mkdocs build --strict` exited 0
- deployment: requires normal PR/CI when publishing
- blockers: none in implementation
- next_action: publish through the normal review path
