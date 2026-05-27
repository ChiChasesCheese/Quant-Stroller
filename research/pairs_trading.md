# Cointegration Pairs Trading (Engle-Granger) — US equities

**Status: ACCEPTED on traditional markets.** Dollar-neutral, market-neutral
relative-value strategy. Primary validation on S&P 500 constituents
(2013-2018, real daily OHLCV). Clears acceptance criteria #1 (OOS Sharpe
≥ 1.0, maxDD ≤ 30%), #2 (correlation < 0.4 with the existing book — strongly),
and #3 (strong in the 2015-16 stress regime, clear economic meaning).

---

## 1. Motivation

The repo's twelve existing strategies are all *long-biased* — SMA crossover,
Donchian trend-following, the momentum family (cs / dual / top-k / tilted),
the risk-parity family, regime, grid, and the regime-conditioned Bollinger
reversion. Every one of them makes money when its assets rise and loses when
markets fall together. The book has **no market-neutral sleeve**.

Cointegration pairs trading fills exactly that hole. Two securities driven by
the same economic factor (Coke/Pepsi, Goldman/Morgan Stanley, Lockheed/Northrop)
share a common stochastic trend; a specific linear combination of their log
prices — the **spread** — is stationary and mean-reverting even though each
price is a random walk (Engle & Granger 1987). Trading the spread long the
cheap leg / short the rich leg is **dollar-neutral**: its P&L depends on
relative value, not on market direction. Gatev, Goetzmann & Rouwenhorst (2006)
document that this earns positive returns *uncorrelated with the market* — the
diversification property we are after.

## 2. Method

**Strategy** (`src/quant/strategy/pairs_trading.py`):

1. **Cointegration screen + hedge ratio** — `engle_granger(a, b)` runs the
   two-step test on a *training* window: static OLS `log a = α + β·log b + ε`,
   then a Dickey-Fuller t-stat on the residual `ε`. A pair is tradeable iff the
   t-stat is below the residual-based critical value (we use −3.0). The fitted
   `(α, β)` are **frozen** and reused out-of-sample.
2. **Spread** — `build_spread(a, b, β, α)` returns the residual
   `spread_t = log a_t − (α + β·log b_t)`. With frozen coefficients each point
   depends only on its own prices → trivially causal.
3. **Signal** — `PairsTrading.signals` trades the rolling z-score of the spread,
   `z_t = (spread_t − mean_{t−1})/std_{t−1}` (rolling stats shifted one bar so
   today's spread is never inside its own judging window):
   - long the spread when `z ≤ −entry_z`, short when `z ≥ +entry_z`
   - flatten near the mean (`|z| ≤ exit_z`) or stop out on a blowout
     (`|z| ≥ stop_z`, the relationship may have broken).
   The ±1/0 position is produced by a single causal O(n) scan (same pattern as
   the Donchian state machine and the BB time-stop already in the repo).

**Why a *frozen* hedge ratio (not rolling).** An early version used a 60-day
*rolling* OLS β. It is empirically broken for cointegration: on a synthetic
pair whose true cointegrating vector is 1.0, rolling-60 returns β ≈ 0.30 and
rolling-252 only ≈ 0.65, because a short window is dominated by within-window
co-movement and cannot see the common-trend variance. The leftover
`(1−β)·common` term is a random walk, so the "spread" *trends* instead of
reverting and the z-score signal becomes anti-predictive (positions had
negative forward edge). The static full-train β recovers 0.97 (≈ true), spread
correlation with the true spread 0.995, and positions become correctly
predictive. The rolling helper was removed. (Diagnostic in the backtest
harness git history.)

**Backtest harness** (`research/pairs_trading_backtest.py`): builds a
dollar-neutral two-leg P&L (the bundled `VBTEngine` is long-only, so the
long/short book is computed here). Long the spread = long `$1/(1+β)` of A,
short `$β/(1+β)` of B (gross notional 1). Holding P&L uses **lagged** weights
(decided at t−1, earned t−1→t); turnover cost is charged when weights change.
The sleeve equal-weights capital across all selected pairs.

**Data.** `plotly/datasets/all_stocks_5yr.csv` — 505 S&P 500 names, real daily
OHLCV, 2013-02-08 → 2018-02-07, zero NaNs on the traded names. This is the only
multi-name US-equity OHLC source reachable inside the sandbox allowlist
(yfinance / ccxt / Yahoo / Alpaca / Stooq are all 403-blocked — see
`research/meta/`). Candidate universe: 30 economically-motivated, same-sector
pairs.

**Costs.** US equities **5 bps per side**, charged on both legs' turnover.

## 3. Results — PRIMARY (US equities, traditional market)

Base config `lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0` (chosen a
priori from the pairs-trading literature, **not** tuned on these data).

### 3.1 Out-of-sample (the numbers that count)

| Protocol | Sharpe | ann_ret | ann_vol | maxDD | Calmar |
|---|---|---|---|---|---|
| 70/30 split — IN-sample | +2.55 | +5.1% | 2.0% | −1.0% | +5.02 |
| **70/30 split — OUT-of-sample** | **+1.48** | **+2.8%** | 1.9% | **−1.9%** | +1.46 |
| **5-fold expanding walk-forward (OOS)** | **+1.10** | +2.3% | 2.1% | −1.9% | +1.21 |

Per walk-forward fold (each: re-fit β + re-screen cointegration on the
expanding train, trade the next ~150 days OOS): **+0.45, +0.26, +0.76, +0.98,
+2.71 — all five positive.** ⇒ **Criterion #1 met** (OOS Sharpe ≥ 1.0, maxDD far
inside 30%).

### 3.2 Parameter stability (70/30 OOS Sharpe over a 3×3 grid)

| lookback \ entry_z | 1.5 | 2.0 | 2.5 |
|---|---|---|---|
| **40** | +1.00 | +1.21 | +1.18 |
| **60** | +1.07 | **+1.48** (base) | +1.76 |
| **90** | +0.60 | +0.53 | +1.05 |

Stable across `entry_z` and short/medium lookback (1.00–1.76); the only soft
spot is `lookback=90`, which is economically sensible — a 90-day z-score window
is too slow to flag a stretched spread whose mean-reversion half-life is a few
weeks. 6 of 9 cells clear Sharpe 1.0; the base vs its immediate entry_z
neighbours moves −28%/+19%.

### 3.3 Regime breakdown (full-sample cointegrated set, descriptive)

| Regime | Sharpe | ann_ret | maxDD |
|---|---|---|---|
| Full 2013-2018 | +1.69 | +4.4% | −2.7% |
| 2013-2014 low-vol bull | +2.11 | +5.8% | −1.3% |
| **2015H2-2016Q1 China/oil stress** | **+2.91** | **+8.6%** | −1.1% |
| 2016-2017 melt-up | +0.93 | +2.1% | −2.7% |
| 2018 vol spike (tail, ~1 mo) | +5.59 | +19.3% | −0.4% |

The strategy is **strongest precisely in the high-volatility / high-dispersion
stress windows** (China devaluation + oil crash of 2015-16; the Feb-2018 vol
spike) and weakest in the 2016-17 low-dispersion melt-up. This is the classic
signature of relative-value mean reversion: dispersion is the fuel — spreads
have to move to revert. ⇒ **Criterion #3 met**, with clear economic meaning.
(Regime table uses full-sample β and is *descriptive*; OOS validity rests on
§3.1, which fits β on train only.)

### 3.4 Correlation with the existing (long-biased) book

Daily-return correlation of the pairs sleeve vs representative long-only
strategies on the same universe:

| vs | corr |
|---|---|
| equal-weight market (buy & hold) | **+0.11** |
| SMA crossover (20/50) | **+0.01** |
| BB reversion (regime-filtered) | **+0.09** |

All far below 0.4, as expected from a dollar-neutral construction. Combined
with a positive stand-alone Sharpe, this is genuine diversification value. ⇒
**Criterion #2 met.**

## 4. Results — SUPPLEMENTARY (crypto, NOT part of acceptance)

BTC/ETH, coinmetrics daily, 2018→2026, 10 bps/side. Reported only as a
robustness check and because it reaches the recent regimes the 2013-2018 equity
sample cannot.

| | result |
|---|---|
| train cointegration DF t-stat | **−1.67** (above −3.34 → **NOT cointegrated**) |
| OOS Sharpe (10 bps) | −0.23 |
| 2022 bear regime Sharpe | −0.24 |

**This is a feature, not a failure.** BTC/ETH were not reliably cointegrated
over this window (ETH had its own idiosyncratic regimes — DeFi summer, the
Merge), the screen correctly flags it as un-tradeable (t-stat above threshold),
and the trade duly loses money. The cointegration gate is doing real work: the
edge exists only where genuine cointegration exists. We did **not** cherry-pick
a crypto pair to manufacture a pass; the equity result stands on its own.

## 5. Limitations & honest caveats

- **Low absolute vol (~2%/yr unlevered).** The sleeve is lightly deployed
  (pairs are flat much of the time) and diversified across ~10 pairs. The
  *Sharpe* is leverage-invariant; a real market-neutral book would target,
  say, 10% vol (≈ 5× here) → ≈ 14% ann_ret with ≈ 10% maxDD. We report
  **unlevered** numbers as primary to avoid flattering the headline return.
- **Sample period.** 2013-2018 is the only multi-name US-equity OHLC reachable
  in-sandbox. It does **not** include 2020/2022; those regimes are only touched
  via the (un-cointegrated, hence losing) crypto appendix. A sandbox allowlist
  extension for one equity vendor would let the next run validate on 2020-2025.
- **Survivorship.** `all_stocks_5yr.csv` is today's S&P 500 membership; the
  traded names are mega-caps that survived, a mild positive bias on the long
  legs. Dollar-neutrality dampens but does not eliminate it.
- **Daily close fills.** No intrabar; entries/exits assumed at next close. The
  causal lag (lagged weights) is conservative on this point.
- **Parameter `lookback=90` degrades** (§3.2). Keep `lookback` in [40, 60].
- **`exit_z` / `stop_z` not swept** here; only `lookback` × `entry_z`. A fuller
  4-D sweep is left for next round.

## 6. Next steps

1. Sweep `exit_z ∈ {0.25, 0.5, 1.0}`, `stop_z ∈ {3, 4, ∞}` on the walk-forward.
2. Multivariate cointegration (Johansen) for triples/baskets (e.g. XLE vs a
   basket of its constituents).
3. Half-life-adaptive `lookback` (set the z-score window from the residual's
   estimated OU half-life rather than a fixed 60).
4. Once an equity vendor is allow-listed, re-validate on 2019-2025 incl. the
   2022 bear market — the regime where a market-neutral sleeve should shine.

## References

- Engle & Granger (1987), "Co-integration and Error Correction".
- Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of a
  Relative-Value Arbitrage Rule", *RFS*.
- Vidyamurthy (2004), *Pairs Trading: Quantitative Methods and Analysis*.

*Reproduce:* `uv run python research/pairs_trading_backtest.py`
