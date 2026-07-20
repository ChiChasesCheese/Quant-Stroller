# READY — qs-5aq

**Branch:** `agent/qs-5aq-gate-result`  
**Worktree:** `/Users/chizhang/Code/quant/.claude/worktrees/qs-5aq`  
**Decision:** **local_ready** — GateResult(+Severity) sunk to `quant.core.audit`.  
**PR/push:** none (local commit only, per supervisor).  
**Ticket:** leave **open** + note (supervisor merge / qs-gkh ignore removal).

# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.

## Title
refactor(core): sink GateResult+Severity to core.audit (qs-5aq)

## Body
## Summary
- Move `Severity` + `GateResult` into `quant.core.audit` so data and experiment share a foundation audit vocabulary.
- Break `data.fundamentals.quality → experiment.gates` (data↔experiment cycle); keep legacy re-exports from `data.quality` / `experiment.gates`.
- Update module-graph (drop `data -.-> experiment`) + changelog + AST import-discipline tests.

Closes nothing — beads ticket **qs-5aq** left open for supervisor merge.

## Coordinate — qs-gkh
After this lands on main, **qs-gkh must remove** (shrink-only) every
`quant.data.fundamentals.quality -> quant.experiment.gates` entry from `.importlinter`:
- `module-graph-tiers` ignore_imports
- `forbid-data-to-experiment` ignore_imports
- `quant-acyclic-siblings` ignore_imports

Do **not** grow the ignore list.

## Test plan
- [x] `uv run pytest tests/core/test_audit_contracts.py tests/data/test_fundamentals_quality.py tests/experiment/test_experiment_gates.py tests/risk/test_capacity.py -q` (29 passed)
- [x] `uv run ruff check` + `ruff format --check` on touched paths
- [x] `uv run mypy` on touched src paths
- [ ] CI green on this PR (blocked — NO_CI)
- [ ] Changelog PR link `#NNN` filled when PR opens

Made with [Cursor](https://cursor.com)
