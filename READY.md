# READY — qs-1yp.14 (local_ready)

**Status:** `local_ready` — NO push / NO PR (supervisor gate).
**Branch:** `agent/qs-1yp.14-prefect-live-recon`
**Worktree:** `/Users/chizhang/Code/quant/.claude/worktrees/qs-1yp.14`
**Ticket:** leave **open** (note attached).

## AC

| Criterion | Evidence |
|---|---|
| `daily_flow` → BookSpec / target weights via `LiveEngine.tick` | `book_engine` / `rebalance_book` / `place_book_orders` / `_run_book_path`; `daily_flow(book=...)` |
| SMA demo non-prod | `sma_demo=True` or symbols-only fallback; both log `NON-PROD`; `__main__` uses `sma_demo=True` |
| Hermetic vs papertrack same weights | `tests/scheduler/test_daily_book_live.py::test_rebalance_book_matches_papertrack_same_weights` |

## Verify

```bash
uv sync --extra dev --extra app --extra backtest
uv run python -m pytest tests/scheduler/test_daily_book_live.py tests/scheduler/test_daily_flow.py tests/risk/test_risk_gateway.py -q
uv run ruff check src/quant/scheduler/flows/daily.py tests/scheduler/test_daily_book_live.py
uv run ruff format --check src/quant/scheduler/flows/daily.py tests/scheduler/test_daily_book_live.py
uv run mypy src/quant/scheduler/flows/daily.py
```

Results (this session): **41 passed** (book+flow+risk); ruff/mypy clean on touched paths.

## Files

- `src/quant/scheduler/flows/daily.py` — production BookSpec path; SMA marked NON-PROD
- `tests/scheduler/test_daily_book_live.py` — hermetic LiveEngine ↔ papertrack twin

## Notes for supervisor

- Prefect flow params `book`/`panel`/`asof`/`now` typed `Any` so JSON schema does not choke on `WeightFn` Callable.
- Ticket left open per worker instructions; merge/PR is supervisor-owned.
