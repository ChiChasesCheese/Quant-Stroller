# Intraday capability — Phase 2: backtest + slippage

> **历史标注(2026-07-11)**:本 spec 中的 `IntradaySessionEngine` 与 `BTEngine(slippage_perc=)` 均已随引擎收敛退役——前者被 `VectorEngine(session_aware=True)` 吸收,后者随 backtrader 删除(见 2026-06-28-engine-consolidation-design.md)。本文其余内容(session_returns 口径、intraday_cost_bps)仍是现役实现的设计依据。

_2026-06-28. Status: approved, in implementation. Builds on Phase 1 (data layer)._

## Why

Phase 1 made the framework able to *fetch and store* 1m/5m/1h bars. But every
backtest path is still daily: `VectorEngine` does `close.pct_change()` (which
bridges the overnight gap as if it were a return) and `run_experiment` /
`VBTEngine` / `BTEngine` default to `periods_per_year=252`. Feeding 1m bars into
that produces nonsense (fake overnight "returns", wrong annualization, no
realistic intraday cost). Phase 2 makes the backtest **intraday-correct and
slippage-aware**, on both backtest paths the user asked for.

## Scope

In: a session-aware vectorized engine that doesn't bridge non-trading gaps; an
intraday slippage/cost panel (reusing `costs.py`); correct annualization via
`clock.bars_per_year`; an event-driven (backtrader) slippage cross-check; unit
tests + a live smoke. Out: any actual intraday alpha (Phase 3); R2.

## Components

### 1. Intraday slippage cost (`backtest/slippage.py`)

`intraday_cost_bps(bundle, *, aum, slippage_floor_bps, spread_window, adv_window)
-> DataFrame` — a per-(bar, asset) one-way cost in bps, reusing
`costs.realistic_cost_bps` (Corwin-Schultz half-spread from each bar's high/low +
square-root impact from bar dollar-volume) with **intraday-appropriate windows**
(in *bars*, not days) and a configurable `slippage_floor_bps` (from the market
yaml `slippage_bps`). The bundle must carry `high`/`low`/`close`/`volume` panels.
Output feeds `run_experiment(fee_bps=...)` so the gated pipeline charges it. No
new cost math — intraday spread *is* the dominant cost, and `costs.py` already
models it; this just wires it at bar resolution with a floor.

### 2. Session-aware engine (`backtest/intraday_engine.py`)

`IntradaySessionEngine(BacktestEngine)` mirrors `VectorEngine.oos_returns` but
**masks returns that bridge a non-trading gap**: it infers the modal bar interval
from the index (`median(diff)`) and zeroes any return whose timestamp gap exceeds
`1.5 ×` that interval. This is market-agnostic by construction:

- crypto (24/7): consecutive bars are always one interval apart → nothing masked.
- US equity RTH: the overnight/weekend gap is far larger than one bar → the first
  bar of each session has its return masked, so the book never books an overnight
  jump it could not have traded.

Everything else (purged/embargo folds, `weights.shift(1)` causal execution,
turnover × fee) is identical to `VectorEngine`, so intraday strategies still run
through `run_experiment` and clear the same gates (truncation / DSR / PBO). Pass
it via the existing `engine=` seam; pass `periods_per_year=bars_per_year(cal,tf)`.

### 3. Event-driven cross-check (extend `BTEngine`)

Add a `slippage_perc` constructor arg to `BTEngine` → `cerebro.broker.
set_slippage_perc(perc)` (backtrader's percentage slippage on fills, applied at
next-bar execution). This is the fidelity cross-check the user wants alongside the
vectorized path: run the same single-symbol 1m signal through both and confirm the
net results are in the same ballpark (vectorized for research+gates, event-driven
for fill realism).

## Testing (TDD; network never hit in tests)

- `test_intraday_slippage`: `intraday_cost_bps` returns a finite per-bar bps panel
  ≥ floor; reuses costs.py; respects the floor.
- `test_intraday_engine`: gap-masking zeroes the cross-session return for an
  equity-like index (a 1m series with an overnight jump) but masks nothing for a
  continuous crypto-like index; OOS returns match `VectorEngine` when there are no
  gaps; causal (no lookahead — truncation-style check).
- `test_bt_engine_slippage`: `BTEngine(slippage_perc=...)` wires set_slippage_perc
  and a higher slippage reduces net return vs zero slippage on the same bars.

`mypy --strict` 0, `ruff` 0, existing suite green.

## Smoke validation (real network, not committed)

Fetch BTC/USDT 1m (Phase 1), run a trivial intraday signal (e.g. 1-bar momentum)
through `run_experiment(engine=IntradaySessionEngine(), fee_bps=intraday_cost_bps
(...), periods_per_year=bars_per_year("24x7","1m"))`; confirm it runs, gates
apply, and the gap-masking vs the naive `VectorEngine` differs ~0 for crypto
(continuous) — then note it *would* matter for equity. Cross-check the single
symbol on the event-driven `BTEngine` with slippage.

## Self-review notes

- No placeholders. Reuses `costs.py` and `clock.bars_per_year`/`session_mask`
  (Phase 1) rather than re-deriving — consistent with the codebase.
- The gap-mask-by-modal-interval is deliberately market-agnostic so one engine
  serves crypto and equity (matches the "market-agnostic, crypto first" decision).
- Single cycle: slippage + engine + bt extension + tests is one coherent unit;
  the intraday alpha hunt is the separate Phase 3.
