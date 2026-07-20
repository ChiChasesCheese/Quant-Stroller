# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.

## Title
docs: build-time AST import mermaid for module-graph (qs-80r)

## Body
## Summary
- Add `quant.docsgov.module_graph` (stdlib AST) to collect top-level `src/quant` import edges and render deterministic mermaid.
- `mkdocs_hooks/module_graph.py` injects edges into `docs/architecture/module-graph.md` on every `mkdocs build` (AUTOGEN markers). **Generated edges are SoT**; DeepWiki/LLM diagrams are narrative only.
- Drift guard: `tests/docsgov/test_module_graph.py`. Independent of `qs-gkh` (import-linter); conceptual sibling only.
- Changelog + web-console-benchmarks 子项目 C pointer updated.

Closes beads ticket `qs-80r` (parent epic `qs-9i7`).

## Test plan
- [x] `uv run pytest tests/docsgov/test_module_graph.py tests/docsgov/test_docsgov_module.py -q` → **10 passed**
- [x] `uv run ruff check` + `ruff format --check` + `mypy` on `src/quant/docsgov/module_graph.py` (+ hook/test paths) → clean
- [x] `uv run --extra docs mkdocs build --strict` → exit 0; `site/architecture/module-graph/index.html` embeds injected mermaid (`flowchart TB`, **89 edges** including `strategy --> backtest`, `experiment --> data`, `web --> reports`)

## mkdocs evidence (local, re-verified)
```
INFO  - Documentation built in 26.59 seconds
site/architecture/module-graph/index.html contains AUTOGEN markers + flowchart TB
HTML-escaped edges include: strategy --> backtest, experiment --> data, web --> reports
collect_edges(src/quant) = 89 edges; inject_into_markdown simulation OK
```

## Local state
- Branch: `agent/qs-80r-import-mermaid` @ `.claude/worktrees/qs-80r`
- Commits: `2c7baa6` (+ READY evidence refresh below)
- **NO push / NO PR** (NO_CI)
- Beads: leave open until merge

Made with [Cursor](https://cursor.com)


## Architecture notes (campaign re-review 2026-07-20)

Inventory-reviewed. Cross-cutting deepenings landed in Strong clusters (C1 core sinks, B1 OpenBB registry, Cost lifecycle, overlay_eval). This ticket: no additional code deepen this round unless listed in HTML report.

**Deepened this round?** inventory-only.
