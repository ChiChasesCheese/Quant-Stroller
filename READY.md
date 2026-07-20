# NO_CI / local_ready (supervisor 2026-07-20)

**Do not push. Do not open/update PRs.** Local commit only — hand evidence to supervisor.

## Ticket
`qs-m7l` — Nautilus/exits limit-order 不成交路径 (FillModel / prob_fill)

Status: **leave open** (note attached). Unblocks honest maker queue-risk e2e for `qs-k0v`.

## Summary
- `NautilusEngine`: `prob_fill_on_limit` + `order_type="limit"` GTC replay + `_make_fill_model()`.
- `PaperBroker`: resting LIMIT (`SUBMITTED`), touch-fill on `set_mark`, optional `limit_expire_marks` / `chase_on_expire`.
- No silent full-fill on LIMIT submit.

## Evidence
```text
uv run pytest tests/broker/test_broker_paper.py \
  tests/backtest/test_nautilus_fill_model.py \
  tests/backtest/test_nautilus_engine.py -q
# Pytest: 29 passed

uv run ruff check src/quant/broker/paper.py \
  src/quant/backtest/nautilus_engine.py \
  src/quant/backtest/execution.py \
  tests/broker/test_broker_paper.py \
  tests/backtest/test_nautilus_fill_model.py
# clean

uv run mypy src/quant/broker/paper.py \
  src/quant/backtest/nautilus_engine.py \
  src/quant/backtest/execution.py
# No issues found
```

## Branch
`agent/qs-m7l-fill-model` @ worktree `.claude/worktrees/qs-m7l`

## Suggested PR title (when CI quota recovers)
feat(backtest): Nautilus FillModel + PaperBroker resting LIMIT (qs-m7l)

## Suggested PR body
## Summary
- Wire `NautilusEngine` `FillModel(prob_fill_on_limit=...)` and `order_type="limit"` replay path (passive `limit_offset_bps`).
- `PaperBroker` resting LIMIT with optional expire/chase — no silent full-fill on submit.
- Scoped hermetic tests (FillModel mocks + optional nautilus integration).

Beads: `qs-m7l` (unblocks `qs-k0v` honest maker queue-risk e2e).

## Test plan
- [x] `uv run pytest tests/broker/test_broker_paper.py tests/backtest/test_nautilus_fill_model.py tests/backtest/test_nautilus_engine.py -q`
- [x] ruff + mypy on touched src
- [ ] CI green
- [ ] After merge: `qs-k0v` can drop `requires_fill_simulation` gate for honest e2e

local_ready=yes
ci_triggered=no


## Architecture notes (campaign re-review 2026-07-20)

**Seam deepened:** Order lifecycle aligned with qs-8ps — `SUBMITTED`=in-flight, `OPEN`=resting LIMIT.
PaperBroker cancel accepts `OPEN|PARTIAL`. No new FillModel ABC; BaseBroker remains the venue seam.
**Depth:** resting fill locality stays in PaperBroker; status vocabulary no longer leaks across tickets.

**Verification re-run:** `uv run pytest tests/broker/test_broker_paper.py tests/backtest/test_nautilus_fill_model.py -q` + ruff/mypy on touched paths
