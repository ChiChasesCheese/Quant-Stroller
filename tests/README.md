# tests/ layout

Flat `tests/test_*.py` files were reorganized by **`src/quant` module** so agents can
scope work (`pytest tests/data -q`) and hand off without a 260-file dump.

## Layout

| Directory | Mirrors | Notes |
| --- | --- | --- |
| `tests/alpha/` | `quant.alpha` | factors, providers, formulaic, smallcap… |
| `tests/app/` | `quant.app` / reports UI | Streamlit/dashboard views |
| `tests/architecture/` | repo import contracts | `.importlinter` / `lint-imports` (qs-gkh) |
| `tests/backtest/` | `quant.backtest` | Vector/Nautilus engines, costs, metrics |
| `tests/broker/` | `quant.broker` | |
| `tests/cli/` | `quant.cli` | includes `baseline_data` marked tests |
| `tests/core/` | `quant.core` + `config` | clock, symbols, market_structure |
| `tests/data/` | `quant.data` | sources, storage, panels, fundamentals, COT… |
| `tests/docsgov/` | `quant.docsgov` | |
| `tests/execution/` | `quant.execution` | |
| `tests/experiment/` | `quant.experiment` | gates, ledger, promote, scoreboard |
| `tests/factortiming/` | `quant.factortiming` | |
| `tests/integration/` | cross-module e2e | golden pipeline, misuse invariants |
| `tests/macro/` | `quant.macro` + macro data | |
| `tests/model/` | `quant.model` | |
| `tests/notify/` | `quant.notify` | |
| `tests/papertrack/` | `quant.papertrack` | |
| `tests/portfolio/` | `quant.portfolio` | allocation, sizing, book |
| `tests/risk/` | `quant.risk` | |
| `tests/review/` | `quant.review` | Cloud Review Loop / Bugbot coord |
| `tests/scheduler/` | `quant.scheduler` | |
| `tests/scout/` | `quant.scout` | |
| `tests/sentiment/` | `quant.data.sentiment` | indicators merged into `quant.macro.indicators` (qs-6yyk.13) |
| `tests/strategy/` | `quant.strategy` | exits, protections, adapters |
| `tests/vault/` | `quant.vault` | |
| `tests/web/` | `quant.web` | already packaged (unchanged) |
| `tests/fixtures/` | shared fixtures | not tests |
| `tests/conftest.py` | suite-wide | still applies to all subdirs |

## Live/dry-run engine test plan (v0.6, qs-lve.16)

The P0 correctness gates are tested per-gate, then COMPOSED — the v0.5 book-drill lesson
is that each-green gates can still fail together, so an integration loop guards it.

| File | Gate | Covers |
| --- | --- | --- |
| `tests/execution/test_live_arming.py` | qs-lve.6 | live-arming guardrails, fail-closed (arm flag + sandbox smoke) |
| `tests/execution/test_broker_factory.py` | qs-lve.2 | `venue_mode` paper/sandbox/live resolution, key-gating |
| `tests/execution/test_boot_reconcile.py` | qs-lve.3 | startup venue↔local drift → halt |
| `tests/execution/test_risk_trading_state.py` | qs-lve.4 | kill-switch / reduce-only / breaker / limits / rate |
| `tests/execution/test_trade_db.py` | qs-lve.5 | monotonic order state machine + idempotent replay |
| `tests/backtest/test_nautilus_engine.py` | qs-lve.7 | backtest↔live parity (`incremental` vs `precompute`) |
| `tests/data/feed/` | qs-lve.10 | live L1 feed: TICK_COLS/LOB_COLS round-trip, out-of-order/duplicate drop policy, staleness + sequence gaps, disconnect→backoff→resubscribe→gap marker, stale-mark refusal, and a `ReplayFeed`→marks→`LiveHeartbeat`→paper-broker e2e |
| **`tests/execution/test_live_dry_run_e2e.py`** | **qs-lve.16** | **the above COMPOSED**: hermetic paper closed loop + kill-switch + a network-guarded sandbox e2e scaffold (skips without testnet creds — no CI network dependency) |

The sandbox test runs only when `OKX_API_KEY`/`ALPACA_API_KEY` are set; wiring a real
`TradingNode` socket round-trip is the follow-up qs-lve.17.

## Path lookup (old → new)

Old docs/backlog often say `tests/test_foo.py`. Resolve with:

```bash
# from repo root
find tests -name 'test_foo.py'
# or
python -c "from pathlib import Path; print(next(Path('tests').rglob('test_foo.py')))"
```

Committed map: [`LAYOUT.tsv`](LAYOUT.tsv) (`package<TAB>filename`).

## Agent commands

```bash
uv run pytest tests/data -q                 # one module
uv run pytest tests/cli/test_cli.py -q      # one file
uv run pytest tests/cli/test_cli.py -q -m baseline_data
uv run pytest -q                            # full suite (~3min)
```

## Deprecated / legacy test files

Audit (2026-07-16 reorg): **no all-skipped or “deprecated test file” markers** under
`tests/`. Mentions of “legacy” inside tests assert **backward-compat production
behavior** (e.g. ledger rows without `stack`, old parquet shapes) — keep those.

If you find a test for a deleted API: delete the test in the same PR that removed
the API; do not leave `pytest.mark.skip` tombs.

## Handoff

When finishing test work, note: package dir, files touched, `uv run pytest <path> -q`
exit code. Next agent should prefer `tests/<module>/` over repo-wide search.
