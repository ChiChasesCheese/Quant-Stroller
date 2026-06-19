# VRPFade — Variance-Risk-Premium Fade — REJECTED (research-only)

**Author**: agent/research-2026-06-19-vrp-fade
**Status**: rejected — does not clear the round's traditional-market acceptance
bar with literature-default parameters. Code + tests retained in-tree (well-
tested infrastructure), but **not** added to `src/quant/strategy/__init__.py`'s
public API.

## 1 · What was tried

A single-asset, long-only "buy the panic" strategy:

- Signal: VIX rolling z-score over `vix_window=20`, shifted by 1 for causality.
- Entry event: VIX z > `entry_z=1.5` AND close > 200-day SMA of underlying.
- Exit event: VIX z < `exit_z=0` OR position held for `max_hold=10` bars.
- State machine: standard event→state ffill + path-dependent time stop (same
  shape as `BBReversion`).
- Engine: lightweight close-to-close backtester from
  `research/bb_reversion_backtest.py`, 5 bps per leg on US equity (Reg-NMS
  + IB Tiered range), 10 bps on crypto cross-check (OKX taker+slippage).

**Economic thesis** (full citations in `src/quant/strategy/vrp_fade.py`
docstring): Bollerslev-Tauchen-Zhou 2009; Carr-Wu 2009; Bekaert-Hoerova
2014. Implied variance persistently exceeds subsequent realized variance
on equity indices. We can't sell options from this codebase, so we proxy
VRP harvesting by fading panic — buying the index after a VIX spike,
conditional on being above the long-term trend. Trend filter and time
stop are the Connors-Alvarez guard against catching a falling knife in a
genuine regime shift.

## 2 · Universe + protocol

| Market | Period | Bars | Calendar (ppy) | Fees |
|---|---|---|---|---|
| **SPY** | 2019-01-02 — 2026-03-20 | 1814 | 252 | 5 bps |
| **AAPL** | 2019-01-02 — 2026-03-20 | 1812 | 252 | 5 bps |
| **META** | 2019-01-02 — 2026-03-20 | 1812 | 252 | 5 bps |
| BTC (cross-check) | 2019-01-01 — 2026-04-30 | 2677 | 365 | 10 bps |
| ETH (cross-check) | 2019-01-01 — 2026-04-30 | 2677 | 365 | 10 bps |

Protocol matches `bb_reversion_backtest.py`: full-sample, 70/30 walk-forward,
5-fold expanding-window OOS (no parameter tuning between folds), 5×5
parameter grid (`vix_window × entry_z`), regime decomposition, and a
correlation matrix vs BBReversion + SmaCrossover + single-asset Donchian
+ Buy-and-Hold. **Crypto is a cross-check only — does not decide accept /
reject per round discipline.**

## 3 · Headline results (literature-default params)

```
Market   Full-sample          70/30 split          5-fold expanding         avg |corr| vs
         Sharpe / MaxDD       IS / OOS Sharpe      mean / median / pos      existing strategies
-----    ------------------   ------------------   ---------------------    --------------------
SPY      +0.25 / -25.27%      +0.17 / +0.20        +0.52 / +0.02 / 3/5      0.417
AAPL     +0.23 / -27.30%      +0.22 / +0.06        +0.24 / -0.19 / 2/5      0.411
META     +0.35 / -29.53%      +0.35 / -0.73        +0.17 / +0.11 / 3/5      0.399
                                                                          (BB-redundant; see §6)
BTC      +0.32 / -52.79%      +0.64 / -0.66        +0.44 / +0.03 / 3/5      0.346
ETH      +0.30 / -60.68%      +0.60 / -0.41        +0.28 / +0.21 / 3/5      0.363
```

## 4 · Acceptance criteria assessment

The round's traditional-market acceptance bar is OR over three criteria.
None is cleanly met.

1. **OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter-stable** — *FAIL*.
   OOS Sharpe is +0.06 to +0.20 on SPY/AAPL and *negative* on META in
   the 70/30 split. The expanding-window mean is +0.17 to +0.52 across
   markets, with positive folds in only 3/5 (SPY, META) or 2/5 (AAPL).
   Parameter stability is poor on SPY/AAPL (central 3×3 spread 235-280%
   of mean) and middling on META (155%); only BTC's grid is acceptably
   tight (67%). Cross-check on crypto fails harder — the 70/30 split is
   negative on both BTC and ETH because the 2025-2026 cycle-high regime
   ate the test slice whole.

2. **Equity-curve correlation with existing strategies < 0.4** — *NEAR-MISS*.
   Average |corr| is 0.40-0.42 on SPY/AAPL/META, sitting right on the
   bar. Decomposition tells the actual story: VRPFade is genuinely
   orthogonal to the momentum/trend leg of the repo (Donchian 0.09 on
   SPY, SmaCrossover 0.34) but **highly redundant with BBReversion**
   (0.83 on SPY, 0.64 on AAPL, 0.51 on META). Both strategies buy
   weakness above a 200-DMA trend filter; their triggers cluster around
   the same panic days (March 2020, Sep 2022, Aug 2024). That overlap
   pushes the average over 0.4 and breaks the diversification thesis.

3. **Strong regime perf in 2022 bear with clean economic story** —
   *WEAK*. The strategy IS defensive in 2022 (SPY Sharpe +0.29 with
   MaxDD only -4.6% while SPY itself drew down >20%; AAPL +0.10 / -13%;
   META flat / 0 trades because the trend filter never let it enter).
   But "defensive" is not "strong" — total return on SPY in 2022 was
   +1.1%, not enough to call this a 2022-shining strategy. The 2024
   rally (SPY +1.92, AAPL +1.45, META +1.77 Sharpe) is the strategy's
   real shining sub-period, not 2022.

→ **Reject** per round discipline. The criteria are OR, but each leg is
either failed or near-missed; we will not slip a 0.2-Sharpe strategy into
the production lineup because two of three knobs landed in the
"defensible but borderline" zone.

## 5 · Parameter robustness (SPY, central 3×3 around literature defaults)

```
              z_1   z_1.25  z_1.5  z_1.75  z_2
vix_window
       10    -0.01  -0.04  -0.03  -0.03  -0.10
       15    +0.02  +0.16  +0.04  +0.09  +0.22
       20    +0.04  +0.14  +0.25  +0.27  +0.26
       25    -0.10  -0.06  +0.11  +0.06  +0.11
       30    +0.03  -0.05  +0.13  +0.20  +0.19
```

The Sharpe surface around (w=20, z=1.5) is bumpy. Picking the best cell
(w=20, z=1.75 → 0.27) over the centre (0.25) is essentially noise. None
of the literature-neighborhood configurations clear 0.3, let alone 1.0.

## 6 · Why the correlation against BBReversion is the most informative
finding

Both strategies share three design features:

  1. Long-only single-asset.
  2. Trend-filtered entry (close > 200-DMA).
  3. Mean-revert / time-stop exit.

They differ only in the *entry trigger*: BBReversion uses a Bollinger
lower-band breach on the underlying's price; VRPFade uses a z-score of
VIX. Empirically, panics big enough to spike VIX > 1.5σ are also panics
big enough to dump the underlying through its lower Bollinger band on
the same or adjacent days. So the entries cluster, and the equity curves
do too.

This is more an artefact of the *guardrails* than of the signal source.
A variant of VRPFade that:

- replaces the 200-DMA gate with a *VIX-term-structure* condition
  (VIX > VXV; signals genuine front-month panic rather than slow grind),
- uses an absolute VIX level threshold (`VIX > 30`) instead of, or
  in addition to, the rolling z-score,
- holds based on a *realized-vol confirmation* (only stay long while
  realized vol < implied vol),

would mechanically de-correlate from BBReversion — the conditioning
would no longer be "is the underlying down?" but "is the *options market*
in a specific regime?". That is the genuinely orthogonal trade.

## 7 · Regime breakdown (full sample, SPY)

```
                       sharpe  tot_ret  max_dd   n
2020 COVID & rebound   -0.526  -16.5%   -25.3%  253
2021 bull              +1.813  +16.1%    -4.0%  252
2022 bear              +0.289   +1.1%    -4.6%  251
2023 recovery          +0.639   +3.6%    -4.0%  250
2024 rally             +1.918  +16.7%    -7.4%  252
2025 cycle high        -0.396   -3.2%    -7.0%  250
2026 YTD               -0.481   -1.1%    -4.1%   54
```

The full-sample -25% drawdown is concentrated in Q1 2020. The strategy
entered on VIX-spikes from 20→40, then again 40→80 as the COVID crash
unfolded — bought repeated tops of the panic with max_hold=10 holding
through continued losses. This is the classic VRP-fade pathology in a
regime shift. The 2021/2024 numbers (Sharpe +1.8 to +1.9) are what
"normal-times VRP harvesting" looks like; the 2020/2025-26 numbers are
what regime-shift exposure looks like.

## 8 · What didn't work, and what would be worth retrying

**Didn't work** (not pursued, listed as anti-fixes):

- Lowering `entry_z` to 1.0 to capture more spikes: more trades, more
  costs, worse Sharpe across all markets (see grid §5).
- Raising it to 2.0 to be pickier: marginal Sharpe lift, but small trade
  count makes the result statistically thin.
- Dropping the trend filter: more entries in downtrends, worse drawdowns
  (the trend filter is correctly oriented; it's just too coarse).

**Worth retrying in a future round** (each is a *principled* refinement
with prior literature support, not an in-sample-tuned knob):

1. **VIX-term-structure conditioning** (VIX/VXV > 1 OR VXX backwardation).
   Term structure is a much sharper "fear is overpriced" signal than the
   level — Donninger 2014, Whaley 2009. Would need VXV/VXX series in the
   sandbox allowlist (not available 2026-06).

2. **Realized-vol confirmation**: enter only when `RV_20d < VIX/2 - k`
   (premium is high in *both* level and gap). Filters out "implied vol
   spiked because realized vol spiked just as much" — i.e., genuine
   crisis vs panic. Bollerslev-Tauchen-Zhou's VRP signal is the gap, not
   the VIX level itself.

3. **Hard percentage stop-loss** on the underlying (e.g., -3% intra-trade
   from entry close). Specifically tested in Connors-Alvarez. Should cap
   the COVID-style tail that's driving the full-sample MaxDD.

4. **Position sizing scaled by 1/VIX** instead of binary on/off. Vol-
   targeted size shrinks naturally when VIX is extreme — partial
   overlap with the absolute-VIX-threshold idea but smoother.

5. **Cross-sectional version**: VIX spike → buy the lowest-beta, highest-
   recent-revenue-growth stocks. Adds a quality tilt to the panic
   purchase. Requires fundamentals data not in the sandbox allowlist.

A genuinely new run-the-experiment-again version of this strategy should
combine #1 + #2 + #3; #4 is engine-side; #5 is a different strategy
entirely.

## 9 · Bottlenecks observed this round (for the meta-report)

- **No VXV / VVIX in `raw.githubusercontent.com`**: blocks the cleanest
  VRP refinement (#1 above). Allowlist for at least one volatility-
  surface dataset (CBOE direct, Tiingo) would unblock several future
  research lines.
- **Existing repo lacks a `walkforward` utility**: every research script
  re-implements `walk_forward_oos` + `expanding_walk_forward`. We re-used
  ours from `research/bb_reversion_backtest.py` verbatim. The prior
  meta-report (`research/meta/2026-05-07-bottlenecks.md` §3) already
  flagged this; still unaddressed.
- **No portfolio-vs-portfolio correlation utility**: had to inline a
  `returns_corr_matrix` helper. Tiny code, but every research script
  needs it — belongs in `quant.backtest`.

## 10 · Files in this branch

```
src/quant/strategy/vrp_fade.py       # the strategy class (with "research-only" header)
src/quant/alpha/price_vol.py         # adds VIXSpikeZ factor (clean, reusable)
tests/test_vrp_fade.py               # 14 tests, all passing (causality, NaN, state machine)
research/data_loader.py              # extended with fetch_us_etf_spy + fetch_us_stock
research/vrp_fade_backtest.py        # validation harness — re-run to reproduce §3-§7
research/rejected/vrp_fade.md        # this file
```

Reproduce: `uv run python research/vrp_fade_backtest.py`. ~90 seconds end-
to-end. Output is the literal source of §3-§7 above.
