# VRP timing on SPX + FX — REJECTED

**Selected from BACKLOG TODO P0 C2** (variance risk premium market timing).
Picked because the mechanism is the cleanest "who's on the other side" story
in the inbox, the data was fully reachable, and the repo had VIX in
fixtures but never traded on it. Failed the revised acceptance gates on
both core criteria. This note records what was built, what the numbers
look like, why the strategy lands in the same bucket as the
already-rejected vol-managed family (#28 / #45), and the narrow
conditions under which it would be worth revisiting.

Routine: `agent/research-2026-06-26-vrp-timing` (no PR opened).

## Strategy spec

VRP_t = (VIX_t / 100)^2 − RV_t, where RV_t is the trailing annualized
realized variance of S&P 500 daily log returns over a 22-day window
(Bollerslev-Tauchen-Zhou (2009) default). VRP is then z-scored over a
rolling 252-day window, and a hysteresis state machine produces a
{long, flat} state:

  - **enter long** when standardized VRP at close of bar `t-1` ≥ entry_z
  - **exit to flat** when standardized VRP at close of bar `t-1` ≤ exit_z
  - **(entry_z, exit_z)** is `(0.0, −0.5)` in the headline run; we also
    walked a parameter neighborhood (results below).

Position fires at `t+1` close — strictly causal. No short leg (a VRP
collapse signals low expected return, not negative expected return).

### Universe

Three traditional-market underlyings, each driven by the **same** VRP
signal (VRP is a global risk-regime indicator, not just an SPX-specific
signal — Brunnermeier-Nagel-Pedersen / Lustig-Roussanov-Verdelhan
justify carry/FX use). Headline is the equal-weight basket of the three
per-leg return series; **no single-ticker number was used as the headline**.

| Leg | Window | Source | Position |
|---|---|---|---|
| SPX (S&P 500 index) | 1990-01 → 2018-12 | `vijinho/sp500/master/csv/sp500.csv` | long-only on VRP-high state |
| EUR/USD (long EUR) | 1999-01 → 2018-12 | `datasets/exchange-rates` "Euro" column inverted | long-only on VRP-high state |
| AUD/USD (long AUD) | 1990-01 → 2018-12 | `datasets/exchange-rates` "Australia" column inverted | long-only on VRP-high state |

Costs: SPX 5 bps, FX 2 bps, both round-trip. 2× cost stress reported.

The SPX series ends 2018 (the only daily-OHLC US-equity-index mirror on
the sandbox allowlist), so 2020-2025 regime coverage for SPX is **not
available** with the data we can reach. The FX legs run through 2026 and
were re-tested under a VIX-level-only proxy signal as a post-2018
robustness check (separate table, explicitly flagged as a degraded
proxy).

## Headline numbers

All numbers from `research/out/vrp_timing_results.json` produced by
`research/vrp_timing_backtest.py`. Reproduce with
`uv run python research/vrp_timing_backtest.py`.

### Basket full-sample (1990-2018, ~7,351 trading days)

| Metric | Value |
|---|---:|
| Sharpe | **0.27** |
| CAGR | 1.7% |
| MaxDD | −23.4% |

For context, buy-hold SPX over the same 1990-2018 window has Sharpe 0.46
and MaxDD −57%, so the basket reduces drawdown but adds no risk-adjusted
return.

### Per-leg full sample

| Leg | Sharpe | CAGR | MaxDD | Time-in-market | Annual turnover |
|---|---:|---:|---:|---:|---:|
| SPX | 0.34 | 3.7% | −50.0% | 59% | 13.6 |
| EUR | 0.17 | 1.0% | −22.1% | 60% | 12.8 |
| AUD | **−0.14** | −1.6% | −42.8% | 59% | 13.4 |

AUD's negative full-sample Sharpe is the clearest piece of evidence that
the "global risk-on regime = long pro-cyclical FX" mapping does not hold
on every pro-cyclical leg. AUD spent 1990s-2000s in its own commodity
cycle that VRP did not capture.

### 70/30 train/test split (split 2010-04)

| Window | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| In-sample 1990-2010 | 0.38 | 2.6% | −23% |
| OOS 2010-2018 | **−0.005** | −0.3% | −15% |

OOS is flat-to-negative — the post-2010 era (QE / forward guidance /
compressed VRP) broke the signal.

### 5-fold expanding-window OOS (full table)

| Fold | OOS window | Sharpe | CAGR | MaxDD |
|---|---|---:|---:|---:|
| 1 | 1998-09 → 2002-09 | **−0.15** | −1.4% | −22% |
| 2 | 2002-09 → 2006-10 | 0.94 | 5.1% | −5% |
| 3 | 2006-10 → 2010-11 | 0.57 | 5.9% | −19% |
| 4 | 2010-11 → 2014-12 | **−0.08** | −1.0% | −12% |
| 5 | 2014-12 → 2018-12 | **−0.11** | −0.8% | −8% |

Three of five folds are negative. Worst fold = −0.15; median = −0.08.
The single strong fold (2002-2006) sits right after the dotcom
crash, when realized vol was rolling off while VIX stayed elevated — the
exact regime where the signal works. Post-2010 the wedge compresses and
the rule turns into "stay long most of the time and occasionally exit
during a panic," which adds nothing beyond buy-hold's geometry.

### 2× cost stress

| Cost level | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| 1× (5 bps SPX / 2 bps FX) | 0.27 | 1.7% | −23% |
| 2× (10 bps SPX / 4 bps FX) | 0.21 | 1.3% | −24% |

Cost edge is positive but the gross alpha is small enough that it does
not survive a real-world spread blow-up.

### Regime decomposition (basket)

| Regime | n | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|---:|
| 1990-1995 early calm | 1526 | 0.84 | 3.4% | −4% |
| 1996-1999 late-90s bull | 1017 | 0.54 | 4.2% | −16% |
| **2000-2002 dotcom crash** | 758 | **−0.95** | **−7.0%** | **−23%** |
| 2003-2007 bull | 1268 | 0.84 | 4.6% | −6% |
| 2008-2009 GFC | 508 | 0.63 | 8.0% | −19% |
| 2010-2011 EU crisis | 506 | 0.12 | 0.7% | −13% |
| 2012-2014 calm bull | 759 | −0.18 | −1.3% | −11% |
| 2015-2016 China selloff | 506 | −0.11 | −1.0% | −7% |
| 2017-2018 vol-spike bull | 503 | 0.08 | 0.3% | −8% |

The 2000-2002 dotcom is a clear failure mode: standardized VRP stays
"above its 1y mean" because the 1y mean has already adjusted to a high
baseline — so the strategy stays long and bleeds. The 2008 GFC, by
contrast, was a sharper-spike event where the z-score did go below the
exit threshold in time. The signal works on **sharp** vol regime shifts
and breaks on **slow** regime changes.

### Parameter neighborhood (basket Sharpe)

| Vary | Value | Basket Sharpe | Basket MaxDD |
|---|---|---:|---:|
| norm_window | 126 | 0.27 | −24% |
| norm_window | **252 (base)** | 0.27 | −23% |
| norm_window | 504 | 0.29 | −22% |
| entry_z | −0.25 | 0.28 | −24% |
| entry_z | **0.0 (base)** | 0.27 | −23% |
| entry_z | 0.25 | 0.27 | −23% |
| entry_z | 0.5 | 0.23 | −22% |
| exit_z | −1.0 | 0.31 | −26% |
| exit_z | **−0.5 (base)** | 0.27 | −23% |
| exit_z | −0.25 | 0.21 | −23% |

Param-stable in the sense that nothing dramatically improves — the
signal is just weak across the neighborhood.

### RV-window sensitivity (Sharpe basket)

| RV window | Basket Sharpe |
|---|---:|
| 11 | 0.18 |
| **22 (base)** | 0.27 |
| 42 | 0.30 |
| 63 | 0.31 |

Marginally better with longer RV windows; same shape, no edge.

### Correlation vs existing strategies (1990-2018 basket)

| vs | Pearson |
|---|---:|
| Buy-hold basket | **0.76** |
| SMA(20/50) crossover basket | **0.61** |
| BBReversion basket | 0.39 |

The basket is **highly correlated with buy-and-hold** — the strategy is
essentially "buy-and-hold with vol-regime de-risking", which is exactly
what `Moreira-Muir` vol-managed is (rejected in PR #45). The economic
overlap is real: VRP is dominated by IV² (since VIX > 10 always and
RV² stays moderate), so the timing rule ends up tracking VIX-regime
moves the same way naive inverse-vol scaling does. Different signal
ingredient, same in-portfolio behavior.

### Post-2018 FX extension (VIX-level proxy signal, FX legs only)

To get any read on 2020-2025 regimes (SPX series ends 2018), we replaced
the VRP signal with **VIX-level** (z-scored) on EUR + AUD 2019-2026.
This is explicitly a degraded proxy — it drops the RV subtraction.

| | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| EUR (long EUR) post-2018 | 0.27 | 1.4% | −14% |
| AUD (long AUD) post-2018 | 0.28 | 1.9% | −18% |
| Basket post-2018 | 0.31 | 1.7% | −13% |

| Regime | Sharpe |
|---|---:|
| 2019 cycle peak | 0.00 (signal stayed flat) |
| 2020-2021 COVID + reflation | 0.78 |
| **2022 inflation bear** | **−0.62** |
| 2023-2025 disinflation | 0.54 |

The 2022 inflation bear is **negative** — the failure mode where a
prolonged high-VIX regime keeps the "long carry-on" rule engaged while
both EUR and AUD bleed against USD on rate-differential repricing. Same
class of failure as 2000-2002 dotcom in the primary backtest.

## Why this is a REJECT

Against the strict-revision spec, both core criteria fail:

- **(I.1) — basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0**.
  Fails on both legs: 5-fold mean Sharpe ≈ 0.24, worst fold −0.15,
  three of five folds negative. Parameter neighborhood is flat — no
  spec exists where the basket clears the bar.
- **(I.2) — basket OOS Sharpe ≥ 0.5 AND corr < 0.4 vs existing book**.
  Fails: 70/30 OOS Sharpe ≈ 0.0; correlation vs buy-hold 0.76, vs SMA
  crossover 0.61, vs BBReversion 0.39. Marginal corr against BBReversion
  isn't enough when the **standalone Sharpe is zero**.

Gate (II) is otherwise fine — the headline is a 3-leg basket (no
single-ticker cherry-pick), 2× cost still net-positive, no blacklisted
underlyings, no parameter cherry-pick.

The structural problem is that VRP — implemented as a rolling-z
binary-state overlay on a single risk-on direction — collapses into a
near-replica of vol-managed timing (rejected in #28 / #45). The
information in the IV-vs-RV wedge that BTZ documented predicts
*monthly* equity returns at a *modest* R² (~5%), which translates to a
~0.5 Sharpe net of cost when traded actively — *before* you start
losing fold-level OOS to a regime that changed in 2010 when QE
compressed vol-of-vol. The repo's acceptance bar is tighter than that
mechanism can deliver in this implementation shape.

## What would be worth retrying (and what wouldn't)

**Worth retrying — needs new infrastructure**:

1. **Continuous sizing**, not binary. The repo's `Strategy` ABC is
   long/flat; the academic VRP literature uses *continuous* weights
   proportional to VRP. A `PortfolioStrategy` (or `Factor`-only
   integration with `PortfolioEngine` weight stages) would let the
   strategy go to small long when VRP is moderate and large long only
   when VRP is very rich. This changes the trade structure enough to
   not just be vol-managed-in-disguise.
2. **Regime classifier overlay**. The 2000-2002 and 2022 failures are
   the *slow regime* trap — long high-VIX without a slope filter. Pair
   the VRP signal with a slope filter (VIX rising for 60+ days = stand
   down even if level z-score is high) and revalidate. This may or may
   not pay off, but it directly addresses the documented failure.
3. **Options-data-driven VRP** (`SPX implied variance from option
   strips, not VIX). VIX is a noisy proxy for the integrated-variance
   forward; a cleaner risk-neutral variance from option strips (à la
   Carr-Wu) would change the signal-to-noise. **Data-gated**: option
   chain data is not on the sandbox allowlist today.

**Not worth retrying in the current spec**:

- Same binary {long, flat} state, different threshold. Param
  neighborhood already swept — no edge anywhere.
- Different lookback for RV. Already swept (11, 22, 42, 63 days) — same
  shape, marginally better at 63 but still well below acceptance.
- Adding more pro-cyclical FX legs. AUD already negative; EUR weakly
  positive. The FX channel doesn't carry the same signal cleanly.

## Build artifacts left on this branch

Code, tests, and harness are landed *because they are reusable
primitives*, not because the strategy ships:

- `src/quant/alpha/vrp.py` — `VRPFactor` and `realized_variance()`. Both
  are causal, type-checked, and unit-tested. Useful for any future
  variant (continuous sizing, regime overlay, slope-filtered VRP).
- `src/quant/strategy/vrp_timing.py` — `VRPTiming` strategy class. The
  state machine and z-score-with-hysteresis primitive can be reused by
  any other "regime timing" Strategy.
- `tests/test_vrp.py` — 17 tests covering construction, dtype, NaN
  paths, look-ahead/truncation invariance for both factor and strategy.
- `research/vrp_timing_backtest.py` — the validation harness; emits the
  full JSON used to populate this note. Reproducible end to end:
  `uv run python research/vrp_timing_backtest.py`.
- `research/data_loader.py` extended with `fetch_sp500()` and
  `fetch_fx_close()` — those reach the SP500 OHLC (1950-2018) and FX
  close (1971-2026) mirrors used by this validation. Useful for any
  future strategy targeting traditional markets in the sandbox.

A future agent that picks up "continuous-sizing VRP" or any other VRP
variant should not have to rebuild this infrastructure.
