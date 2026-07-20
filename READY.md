# READY — qs-1yp.15 (local_ready)

**Status:** `local_ready` — NO push / NO PR (supervisor gate).
**Branch:** `agent/qs-1yp.15-wallets-live`
**Worktree:** `/Users/chizhang/Code/quant/.claude/worktrees/qs-1yp.15`
**Ticket:** leave **open** (note attached).

## AC

| Criterion | Evidence |
|---|---|
| `run_track` composes `Wallets.size_targets` before tick | `track.py` builds `spec.wallets.build()` and sizes targets before `LiveEngine.tick` |
| BookSpec / yaml configurable | `WalletsConfig` + `from_mapping` + `config/books/wallets_example.yaml` |
| Gross contracts, never levers up | `tests/papertrack/test_wallets_run_track.py` (spy + under-ratio cases) |

## Verify

```bash
uv run pytest tests/papertrack/test_wallets_run_track.py tests/papertrack/ -q
uv run ruff check src/quant/papertrack src/quant/execution/wallets.py tests/papertrack/test_wallets_run_track.py
uv run ruff format --check src/quant/papertrack src/quant/execution/wallets.py tests/papertrack/test_wallets_run_track.py
uv run mypy src/quant/papertrack src/quant/execution/wallets.py
```

Results (this session): **27 passed**; ruff/mypy clean on touched paths.

## Files

- `src/quant/papertrack/spec.py` — `WalletsConfig`
- `src/quant/papertrack/track.py` — compose before tick
- `config/books/wallets_example.yaml` — yaml seam example
- `tests/papertrack/test_wallets_run_track.py` — AC hermetic tests

## Notes for supervisor

- Ticket left open; merge/PR is supervisor-owned. NO_CI.
