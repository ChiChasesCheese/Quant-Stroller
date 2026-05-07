# PairsRotation — long-only Engle-Granger pairs rotation on FX (REJECTED)

**Author**: agent/research-2026-05-07-pairs-rotation
**Status**: rejected — fails the accept bar on every traditional-market
candidate pair. Filed for the next agent to learn from rather than
silently re-attempt.

## TL;DR

Implemented and unit-tested a long-only adaptation of classical
Engle-Granger pairs trading: estimate the cointegrating slope `β`
between two log price series, compute a rolling z-score of the
spread `log p_A - β·log p_B`, then *rotate* full-position allocation
between the two legs according to which leg the spread says is "cheap"
(z < -entry_z → long A, z > +entry_z → long B, |z| < exit_z → cash).

Backtested on three FX pairs (AUD/NZD, NOK/SEK, CAD/AUD) over
2010-01-04 to 2026-04-30 with realistic costs (2 bps per side, FX). All
three deliver **negative full-sample Sharpe** with the literature-default
parameter set, parameter-grid Sharpe is centred near zero with high
spread, and walk-forward folds produce a positive Sharpe in only 2-3
out of 5 folds for any pair. The strategy clears criterion 2's literal
correlation-with-baselines threshold (`|corr|_avg ≈ 0.26-0.32 < 0.4`)
but the spirit of "diversification value" requires positive expected
return, which this strategy does not deliver. **The strategy is not
production-grade on FX as currently formulated.**

The same code on a BTC/ETH crypto cross-check posts full Sharpe +0.96
and OOS Sharpe +1.00 with a well-behaved param grid. Per the task
rules ("加密只允许作为交叉验证 / robustness 证据，不能进入接受标准"), this is
not enough to ship.

## What was built

- `src/quant/strategy/pairs_rotation.py` — `PairsRotation`
  (`PortfolioStrategy` subclass) plus `rolling_beta` helper. ~250
  lines including extensive economic and causality docstrings.
- `tests/test_pairs_rotation.py` — 12 unit tests covering parameter
  validation, rolling-beta math vs. `numpy.polyfit`, lookahead /
  truncation invariance, NaN tolerance, hysteresis-band semantics,
  and the path-dependent time-stop.
- `research/data_loader.py` — extended with `fetch_fx(symbol)` to
  retrieve FRED H.10 daily exchange rates from `raw.githubusercontent.com`
  and store them as USD-per-foreign close panels (so "long the
  symbol" means buying the foreign currency, the natural framing for
  a long-only allocation engine).
- `research/pairs_rotation_backtest.py` — full validation harness:
  walk-forward 70/30, expanding 5-fold OOS, 5×3 parameter grid,
  regime breakdown, return-correlation matrix vs `SmaCrossover` and
  `BBReversion` baselines on the leg-A series.

These artefacts compile (`uv run mypy src` clean), `ruff check` is
clean, all 76 tests pass.

## Backtest summary (literature-default parameters: β=252, z=60, entry=2.0, exit=0.5, max_hold=60)

```
                full Sharpe   OOS Sharpe   OOS MaxDD   full MaxDD   |corr|_avg
AUD/NZD            -0.10        +0.11       -12.66%     -29.07%       0.32
NOK/SEK            -0.26        +0.34       -11.20%     -45.91%       0.29
CAD/AUD            -0.17        -0.08       -13.55%     -27.76%       0.26
BTC/ETH (crypto*)  +0.96        +1.00       -36.48%     -65.96%       0.41
```
*Crypto row is not used for accept/reject; included as robustness signal.

## Acceptance criteria — none cleared

1. **OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stable.** None of the
   three FX pairs gets near Sharpe 1.0; max Sharpe across the 5×3
   grid is ≤ 0.10 (AUD/NZD) and parameter spread is several hundred
   percent of mean. CAD/AUD's full max-dd happens to be 27.76% but
   its Sharpe is negative, so the constraint is moot.
2. **Correlation < 0.4 with existing strategies.** Met by all three
   pairs (0.26-0.32) — but a strategy with persistent negative or
   near-zero Sharpe does not deliver "diversification value", it
   adds drag. Strict-letter pass; spirit-fail.
3. **Strong regime, especially 2022 bear.** AUD/NZD posts +0.35
   Sharpe in 2022 (mildly OK), NOK/SEK posts -0.80 (BAD), CAD/AUD
   ≈ 0 (flat). Not a "strong" regime in any of them.

## Why it didn't work — five-line synthesis

1. **The long-only adaptation captures the wrong half of pairs alpha.**
   Classical pairs P&L is from *convergence*: long the cheap leg AND
   short the rich leg, profit on the spread closing regardless of
   absolute direction. A long-only allocation gets only the leg-A
   side; the absolute direction of that leg dominates the
   spread-mean-reversion signal because both legs are 70-83%
   correlated with each other (FX-bloc co-movement).
2. **Post-2010 FX cointegration is fragile.** AUD-NZD have had
   structurally distinct policy paths (RBA vs RBNZ), commodity-mix
   shifts (iron ore vs dairy), and China-demand divergence. NOK-SEK
   diverged on energy exposure in 2014 and again 2022. These
   regime breaks invalidate the constant-β assumption and the
   rolling β estimator chases the break instead of correcting it.
3. **Rolling β over 252 days is too short** to be stable in FX (β
   for AUD vs NZD wanders between 0.7 and 1.3 across the sample),
   yet **too long** to adapt to genuine regime breaks. The
   stationary, constant-β regime that pairs trading textbooks
   assume isn't really there in this universe.
4. **No cointegration-test gate.** We trade z-scores
   unconditionally; a proper Engle-Granger workflow tests the
   residuals for stationarity (ADF) before trading. Adding the
   gate would silence many false signals but at the cost of two
   more parameters (test lag-length, p-value cutoff) — it's
   plausible the strategy works *as a gated system* even where
   it fails as a brute-force one. Not done in this round; flagged
   for v2.
5. **The 2 bps cost assumption is generous on FX cash spot.** True
   retail FX spread (even at the major-bank level) on AUD vs NZD
   is closer to 5-10 bps round-trip on size, more on Nordic minors.
   Doubling fees would push Sharpe further negative.

## What would justify a retry

- **Replace the long-only rotation with a true long-short engine**.
  This is the natural home for pairs trading. The repo's
  `PortfolioEngine` is long-only by design; adding a long-short
  variant (signed weights, short-borrow cost configurable) is a
  larger infrastructural change.
- **Use ETF pairs with stronger cointegration** (KO/PEP, XLF/JPM,
  GLD/SLV, XLE/USO). These are documented to have cleaner
  Engle-Granger residuals than commodity-bloc FX, and the long-only
  rotation may earn its keep there. We do not have daily OHLC for
  US ETFs inside the sandbox allowlist (see `research/meta/`); add
  data access first.
- **Gate trading on a recursive Engle-Granger / Johansen test**
  (statsmodels.tsa.stattools.coint, lag-length AIC-selected,
  p-value < 0.05 in the trailing window). This may rescue the
  signal on the few sub-periods where it was positive.
- **Three-or-more-leg basket** (Johansen). The two-leg
  formulation is fragile to single-currency idiosyncratic moves; a
  basket of {AUD, NZD, CAD} or {NOK, SEK, EUR} with the leading
  cointegrating vector spreads the idiosyncratic noise across
  three names.

## Relation to the existing repo

`PairsRotation` is genuinely the only relative-value strategy in
the repo (every other strategy is directional / momentum /
mean-reversion-on-a-single-asset). The mathematical machinery
(`rolling_beta`, `spread_zscore`) is reusable for any future
pairs-trading work and is fully unit-tested. **The code is not
removed** — it is left in `src/quant/strategy/pairs_rotation.py`
for future agents to either rescue (per "What would justify a
retry" above) or repurpose. This research note documents that the
strategy is not approved for production until those issues are
resolved.

## Reproduction

```
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_pairs_rotation.py -q   # 12 / 12 green
uv run python research/pairs_rotation_backtest.py
```

The backtest script produces ~150 lines of console output with full
walk-forward, parameter, regime, and correlation tables for each pair.
