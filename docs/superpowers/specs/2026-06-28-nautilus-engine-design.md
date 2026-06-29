# NautilusEngine — event-driven fidelity gate via NautilusTrader

_2026-06-28. Status: approved, in implementation. First deliverable of "adopt
Nautilus as the execution-fidelity engine."_

## Why

We confirmed (real probe) that NautilusTrader (1.221) **installs alongside our
`numpy<2` / vectorbt / backtrader stack** as an optional in-process extra, and a
minimal `BacktestEngine` run works end-to-end in our env (a buy-once strategy
filled at the bar close with taker commission, account report produced). And we
verified from Nautilus's own docs that it has **no** purged-CV / CPCV / DSR / PBO
— it is an execution-realistic engine only.

So the architecture is **two gates in series, each catching what the other can't**:

- **vectorized + gates** (ours): is the edge *statistically real* (no overfit /
  lookahead / multiple-testing luck)? — purged-CV + DSR + PBO.
- **NautilusEngine** (this): does the edge *survive realistic execution* (fills,
  slippage, commissions, order mechanics)?

A strategy is "confirmed" only if it clears **both** — `true AND true ⇒ true`.
This also resolves "too many engines": the two canonical engines become the
vectorized research engine + Nautilus; redundant ones (VBTEngine, the
IntradaySessionEngine class, grid, portfolio_engine) get consolidated later.

## Scope (first deliverable)

In: a `NautilusEngine` adapter that runs **one crypto symbol** through Nautilus
from our `Strategy` + bars and returns a `BacktestResult` (equity/metrics), behind
the existing engine seam; one guarded integration test; a tiny demo. Out (later
sub-projects): equity/FX instrument mapping, multi-symbol, the formal dual-gate
"promotion" workflow, retiring BTEngine, engine consolidation.

## Proven API pattern (Nautilus 1.221, from the probe)

```python
engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
engine.add_venue(Venue("BINANCE"), oms_type=OmsType.NETTING, account_type=AccountType.CASH,
                 base_currency=None, starting_balances=[Money(1_000_000, USDT)])
instr = TestInstrumentProvider.btcusdt_binance(); engine.add_instrument(instr)
bar_type = BarType.from_str(f"{instr.id}-1-MINUTE-LAST-EXTERNAL")
bars = BarDataWrangler(bar_type, instr).process(df)  # df: open/high/low/close/volume, DatetimeIndex
engine.add_data(bars); engine.add_strategy(<Strategy>); engine.run()
acct = engine.trader.generate_account_report(venue)   # balance over time -> equity
```

## Components

### 1. `[nautilus]` extra (done)

`nautilus_trader>=1.220` in `pyproject` optional-deps. Core install untouched;
tests guard with `importorskip("nautilus_trader")` so the suite stays green
without it.

### 2. Signal-replay bridge (`backtest/nautilus_engine.py`)

We do **not** rewrite strategies for Nautilus. Instead:

- Precompute our signal once: `sig = strategy.signals(bars)` (entries/exits) — our
  existing `Strategy` contract, unchanged, causality preserved.
- A generic `_SignalReplayStrategy(nautilus Strategy)` holds the precomputed
  entry/exit booleans keyed by bar timestamp; `on_bar` submits a market BUY on an
  entry when flat and CLOSE (market SELL) on an exit when long. (Long/flat first;
  short is a follow-up.) One position at a time.
- This keeps Nautilus as a pure *execution simulator* of our signal — exactly the
  fidelity check we want (it adds real fills/slippage/commission to the same
  signal the vectorized engine scored).

### 3. `NautilusEngine`

`NautilusEngine(commission=..., slippage=..., starting_balance=...).run(bars,
strategy, *, periods_per_year=...) -> BacktestResult`:

- Map symbol → a Nautilus instrument (first deliverable: crypto via
  `TestInstrumentProvider.btcusdt_binance()`; a small mapper, extended later).
- Wrangle bars, wire venue/instrument/data/strategy, run.
- Extract the account balance series → equity → `compute_metrics` → `BacktestResult`
  (the same result type the other engines return, so reports/regime/benchmark all
  work unchanged).

Note it is **not** the `oos_returns` Protocol (that's the vectorized seam); it's a
`.run(bars, strategy)` engine like VBTEngine/BTEngine — the event-driven family.

## Testing (TDD; guarded — skips without the extra)

- `test_nautilus_engine`: a deterministic strategy (e.g. buy-and-hold or SMA
  crossover) on a small synthetic rising series → asserts the engine runs, a fill
  occurs, equity rises, and a higher `commission`/`slippage` reduces final equity
  (the fidelity knob works). `importorskip("nautilus_trader")` so the core suite
  is unaffected.
- Bars→Nautilus wrangling helper unit-tested (shape/timestamps) where it's pure.

`mypy`/`ruff` clean (nautilus is untyped → a targeted `# type: ignore[import-untyped]`
on its imports, consistent with the repo's requests handling).

## Self-review

- Feasibility is *proven*, not assumed (the probe ran). The spec captures the
  exact working API, so implementation isn't guessing Nautilus internals.
- Low coupling: NautilusEngine sits behind the engine seam; strategies are
  unchanged (signal-replay). It adds a gate, removes nothing yet.
- Scoped to one crypto symbol; equity/FX/multi-symbol/dual-gate-workflow/engine-
  consolidation are explicit follow-ups, each its own spec.
