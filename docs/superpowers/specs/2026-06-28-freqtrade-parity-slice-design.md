# Freqtrade-parity vertical slice (crypto) — design

_2026-06-28. Status: approved, in implementation. First sub-project of the
"run freqtrade-style strategies in our framework" effort._

## Why

The framework can port a freqtrade strategy's *signal*, but not its *exit
management* (`minimal_roi` time-based take-profit, `stoploss`, `trailing_stop`) —
which is where strategies like ichiV1 get most of their behavior. This slice
closes that gap end-to-end on crypto (24/7, so no overnight/T+1/price-limit
market-structure to worry about yet) and proves it by porting ichiV1 faithfully.

Part of a larger, decomposed effort (each its own spec): ① indicators, ②
declarative exit management, ③ multi-symbol per-symbol lifecycle, ④ market-
structure layer (US extended-hours, China A-share T+1/price-limits — deferred).
This spec delivers ①+②+a thin ③ on crypto; ④ is a later sub-project.

## Decisions already taken

- **Use the real indicator libs, don't reimplement.** Add `ta-lib` (0.6.x) and
  `technical` (1.6, freqtrade's companion) as an **optional `[ta]` extra**. The
  TA-Lib C library is already present (brew), and `uv` resolves both cleanly;
  `pandas-ta` is rejected (conflicts with the repo's `numpy<2` pin). Strategies
  then `import talib.abstract as ta` / `import technical.indicators as ftt`, so
  ichiV1 ports near-verbatim. Core install stays C-lib-free (extra isolates it);
  document `brew install ta-lib` as the prerequisite.
- **Crypto only this slice** — 24/7 means the market-structure layer (④) isn't on
  the critical path. China A-shares deferred entirely.

## Components (low-coupling seams)

### 1. Indicator deps (`[ta]` extra)

`ta-lib` + `technical` in `pyproject.toml` under `[project.optional-dependencies]
.ta`. No `quant/indicators/` reimplementation — strategies use talib/technical
directly. `qtpylib.heikinashi` (used by ichiV1) is replaced by a 4-line
`heikin_ashi(df)` helper in the port (or `technical`'s equivalent) — we do **not**
add the unmaintained standalone `qtpylib`.

### 2. Declarative exit management (`quant/strategy/exits.py`) — the core

`ExitPolicy` dataclass mirroring freqtrade's fields:
`minimal_roi: dict[int, float]` (minutes-held → min profit to take), `stoploss:
float` (negative, e.g. −0.275), `trailing_stop: bool` + `trailing_offset` /
`trailing_only_offset_reached`, `use_exit_signal: bool`.

`simulate_exits(entries, exits, bars, policy, *, bar_minutes) -> Trades` — an
event loop over bars: when flat and an entry fires, open at the next bar; each
held bar, exit at the **first** trigger of {ROI(elapsed) reached, stoploss hit,
trailing stop hit, exit signal}. Returns a per-trade frame (entry/exit ts, bars
held, return) **and** a position series for P&L. Strictly causal: an exit at bar
`t` is decided from bar `t`'s OHLC under documented fill rules (stop/ROI checked
against the bar's high/low; conservative — stop fills before ROI on an ambiguous
bar). Pure, engine-agnostic, fully unit-tested. This is the reusable freqtrade-
parity primitive; it knows nothing about indicators or market structure.

### 3. Backtest wiring (`quant/backtest/exit_backtest.py` or a function)

`backtest_with_exits(signal, bars, policy, *, cost_bps, periods_per_year) ->
BacktestResult`: run the strategy's entries/exits through `simulate_exits`, turn
the position series into a return series net of `cost_bps` on turnover, and reuse
`compute_metrics`. Optional later: route through `run_experiment` for the gates.

### 4. Thin multi-symbol runner

`run_universe(strategy, {symbol: bars}, policy, *, cost_bps) -> aggregated equity`
— run the per-symbol path **independently** per symbol (freqtrade's model: each
pair its own trade lifecycle), equal capital, aggregate the equity curves.
Minimal; per-symbol lifecycle hardening is sub-project ③.

### 5. Proof: ichiV1 port

`research/ichiV1_port.py` (or a `strategy/` class): ichiV1's indicators
(Ichimoku, EMA fan, Heikin-Ashi, fan magnitude) + buy/sell conditions + its
`minimal_roi`/`stoploss`, backtested on BTC (+ a couple pairs) 5m via the above,
net of realistic crypto cost. Honest verdict (cost may bite; report it straight).

## Testing (TDD; network never hit in tests)

- `test_exits`: ROI exit, stoploss exit, trailing exit, exit-signal exit, the
  first-trigger-wins ordering, no-trade-when-flat, causality (perturbing a future
  bar can't change a past trade's exit). The bulk of the work.
- `test_exit_backtest`: position→return wiring nets cost; matches a hand-computed
  small case.
- `test_run_universe`: independent per-symbol aggregation.
- Indicators: a smoke that talib/technical import and produce finite Ichimoku on
  sample bars (guarded to skip if the `[ta]` extra isn't installed, so the core
  suite stays green without the C lib).

`mypy --strict` 0, `ruff` 0, existing suite green.

## Scope / YAGNI

In: ta-lib/technical deps, exit-management simulator, backtest wiring, thin multi-
symbol, ichiV1 port. Out: DCA/partial-fill/leverage/custom-price callbacks; the
market-structure layer (US ETH, China T+1/price-limits — sub-project ④); routing
exits through the full gated harness (a follow-up once the primitive is proven).

## Self-review notes

- No placeholders. The `[ta]` extra + skip-if-absent indicator test keeps the
  core suite installable and green without the TA-Lib C lib.
- Low coupling: exits (transform on signals) ⟂ indicators (talib/technical) ⟂
  market structure (deferred) ⟂ multi-symbol (orchestration) — each testable
  alone, matching the repo's seam philosophy.
- Single cycle: deps + exits + wiring + thin universe + one port is coherent;
  market-structure and lifecycle-hardening are explicitly separate sub-projects.
