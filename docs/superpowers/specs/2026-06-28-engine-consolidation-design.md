# Backtest-engine consolidation — two canonical engines

_2026-06-28. Status: approved (go-big), in implementation._

## Goal

Collapse the 7 overlapping "engines" into **two canonical ones behind a clean
seam**, and make Nautilus the **preferred engine for end-to-end / execution
backtests** — without weakening the research-discipline path.

## Final state

| Engine | Role | Contract |
|---|---|---|
| **`VectorEngine`** (`backtest/engine.py`) | **Research + gates** (the discovery funnel: purged-CV / DSR / PBO, cheap, run thousands of times). Gains a `session_aware` flag (absorbs IntradaySessionEngine). | `oos_returns(signal_fn, bundle, ...)` Protocol |
| **`NautilusEngine`** (`backtest/nautilus_engine.py`) | **Execution / e2e / fidelity** (real fills/slippage/commissions; the downstream confirmation gate; the *preferred* e2e engine). Instrument mapping extended to crypto / equity / fx. | `run(bars, strategy, ...)` |

**Two gates, applied as a funnel (`true AND true`):** vectorized research over the
whole sweep → the few survivors confirmed on Nautilus. They are *not* both run on
every backtest; the gates live on the vectorized stage (Nautilus has no purged-CV
and is too slow for sweeps — verified). VectorEngine and the gates are **kept**.

## Retire (fold/replace, keep tests green at each step)

- **`IntradaySessionEngine`** → `VectorEngine(session_aware=True)`. `session_returns`
  moves into `engine.py` as a module function (still importable + tested). Class removed.
- **`VBTEngine`** → removed. Single-asset CLI/dashboard backtests route to
  `NautilusEngine` (preferred e2e). Tests that asserted vectorbt mechanics are
  rewritten against the canonical engines or deleted.
- **`BTEngine`** → removed (Nautilus is the event-driven engine now). Its
  `slippage_perc` role is subsumed by NautilusEngine's `prob_slippage`.
- **`PortfolioEngine`** → removed; multi-asset weight backtests use `VectorEngine`
  (it already runs a weight panel).
- **`GridEngine`** → removed; `strategy/grid.py` runs through a canonical engine
  (grid emits entry/exit signals → NautilusEngine, or weights → VectorEngine).

## Decoupling

- `backtest/__init__.py` exports only the canonical surface: `VectorEngine`,
  `NautilusEngine`, `BacktestEngine` (Protocol), `BacktestResult`, `compute_metrics`,
  and the cost/slippage/regime helpers. The retired classes disappear from the API.
- A tiny factory `engine_for(mode)` (`"research"` → VectorEngine, `"e2e"` →
  NautilusEngine) gives one obvious entry point so "which engine?" is answered in code.

## CLI / app

- `quant backtest`: `--engine` becomes `{e2e, research}` (default **`e2e`** =
  Nautilus). `vbt`/`bt` removed. Single-asset → NautilusEngine; default realistic.
- `app/dashboard.py`: rewire its backtest call to NautilusEngine (or VectorEngine).

## Safe execution sequence (each step: full suite green, its own commit)

1. Extend `NautilusEngine` instrument mapping (crypto/equity/fx) + tests. *(no removals yet)*
2. Fold IntradaySessionEngine → `VectorEngine(session_aware=)`; update its 7 refs; remove class.
3. Rewire `strategy/grid.py` + `portfolio_engine` consumers to canonical engines; remove GridEngine/PortfolioEngine.
4. Rewire CLI + dashboard to NautilusEngine; remove VBTEngine/BTEngine; rewrite/delete their tests.
5. Tighten `backtest/__init__.py` + add `engine_for`; update docs (CLAUDE.md taxonomy, capabilities, architecture page, BACKLOG).

If a step proves disproportionately risky (e.g. grid), it is split into its own
follow-up rather than forced — the invariant is **the suite stays green and the
public surface only ever shrinks toward the two canonical engines**.

## Testing

Existing ~510 tests are the safety net. Retiring an engine = delete/rewrite the
tests that target it specifically; the behavior they protected (a strategy
backtests to a sane equity curve) is re-asserted through the canonical engine.
`mypy`/`ruff` clean throughout. Nautilus-dependent tests stay `importorskip`-guarded.

## Self-review

- No placeholder: every retired engine has a named replacement.
- Consistent with the established "two gates" architecture; does NOT touch the
  discipline layer (VectorEngine + gates kept) — directly answers the user's
  "isn't it gate AND nautilus" (yes: funnel of two stages, both kept).
- Scoped + sequenced so each commit is independently green; risky sub-steps may
  spin off rather than block.
