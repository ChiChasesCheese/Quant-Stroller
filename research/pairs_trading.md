# Cointegration Pairs Trading — market-neutral statistical arbitrage

*Agent run 2026-05-25. Strategy: `quant.strategy.pairs_trading.PairsTradingStrategy`
+ primitives in `quant.alpha.cointegration`. Validation harness:
`research/pairs_trading_backtest.py`. Data loaders: `research/pairs_data.py`.*

---

## 1 · Motivation — why this, and why it is not a BBReversion variant

Every strategy currently in the repo is **directional and long-biased**: SMA
crossover, Donchian trend following, cross-sectional / dual momentum, the risk-
parity family, the regime overlay, grid, and the single-asset BBReversion. They
all make money when their chosen asset goes up (or trends) and they all carry
full market beta. A book made only of these is one bet — "markets go up and
trends persist" — dressed eleven different ways.

Pairs trading is a *different bet entirely*. It is **market-neutral**: long one
asset, short a hedged amount of a second, so the common market move cancels and
the P&L comes from the **relative** value of the two converging back to its
historical equilibrium. The economic premise (Gatev–Goetzmann–Rouwenhorst 2006;
Engle–Granger 1987) is that two securities driven by the same fundamental factor
— two oil majors, two parcel carriers, two banks — are *cointegrated*: each
price is individually a random walk (I(1)) but a specific linear combination of
them, the **spread**, is stationary (I(0)) and mean-reverting. When the spread
stretches away from its mean we fade the deviation and collect the reversion.

This is **not** a Bollinger-reversion variant. BBReversion z-scores a *single
price* and trades it long-only with a trend filter; it is fully market-exposed.
PairsTrading z-scores the *cointegration residual of two prices* and trades it
long **and** short; it has ~zero market beta. The shared word "z-score" hides a
completely different risk model — which is exactly why its diversification value
(Section 6) is structural, not incidental.

## 2 · Construction (all causal)

**Step 1 — hedge ratio (Engle–Granger).** On the *training window only*, OLS of
log prices: `log P_y = α + β·log P_x + ε`. (`cointegration.hedge_ratio`.)

**Step 2 — spread.** `s_t = log P_y,t − (α + β·log P_x,t)`. By cointegration,
`s_t` is mean-reverting. (`cointegration.spread`.)

**Step 3 — z-score.** `z_t = (s_t − mean_w(s)) / std_w(s)` over a trailing
window `w` (`cointegration.rolling_zscore`; population std, NaN—not inf—on a flat
window).

**Step 4 — position state machine** (`PairsTradingStrategy`, hysteresis band):

| current | condition | action |
|---|---|---|
| flat | `z ≤ −entry_z` | go **long** spread (long y, short β·x) |
| flat | `z ≥ +entry_z` | go **short** spread |
| long | `z ≥ −exit_z` | close to flat (reverted) |
| short | `z ≤ +exit_z` | close to flat |
| long/short | `|z| ≥ stop_z` against position | hard stop (cointegration broke) |

A position decided at the close of bar *t* is executed at *t+1* (one-bar lag,
enforced in the backtester). Defaults `lookback=60, entry_z=2.0, exit_z=0.5,
stop_z=4.0` are standard textbook values chosen **a priori** — no in-sample
tuning.

**P&L model (dollar-neutral).** Long spread = `+a` in y and `−β·a` in x with
`a = 1/(1+|β|)` so gross exposure is 1. Daily strategy return
`= position · a · (r_y − β·r_x)`. Costs are charged on gross turnover: a full
0→1 rotation trades gross 1, so a round trip pays `2 × cost_bps`. Costs: **US
equities 5 bps/side, FX 2 bps/side**.

## 3 · Data (sandbox-constrained, traditional markets only)

The sandbox egress proxy allows only `raw.githubusercontent.com`; yfinance,
ccxt, Yahoo and Stooq all return `403 Host not in allowlist`. We therefore pull
daily OHLC committed as plain CSV to public GitHub repos:

- **US equities (primary):** `plotly/datasets/all_stocks_5yr.csv` — all S&P 500
  constituents, daily, **2013-02-08 → 2018-02-07** (~1259 bars/ticker). Spans the
  2014 melt-up, the 2015–16 oil-crash / China-devaluation selloff, the 2017 low-
  vol grind and the early-2018 vol spike.
- **FX majors (cross-check):** `ejtraderLabs/historical-data` — EURUSD, GBPUSD,
  USDJPY, AUDUSD, USDCAD, daily, 2012 → 2022-03.

Both are *traditional* markets, satisfying the ≥2-traditional-symbol mandate
with no crypto in the acceptance path. (Limitation: data ends 2018/2022, so the
2020 COVID and deep-2022 bear regimes are out of reach — see §8.)

## 4 · Cointegration screen (training window, in-sample)

Ten **economically-linked** pairs were specified up front. The screen is run on
the first 70 % of each series; `coint? = YES` iff the Engle–Granger ADF
t-statistic on the spread is below the ~5 % level (`−3.0`). This is the
strategy's *premise*, applied as an a-priori filter — not a tuned knob.

| pair | β | corr | ADF-t | half-life (d) | coint? |
|---|---|---|---|---|---|
| XOM/CVX | 0.53 | 0.89 | −2.73 | 38 | no |
| **KO/PEP** | 0.42 | 0.78 | **−3.48** | 23 | **YES** |
| JPM/GS | 0.64 | 0.72 | −1.52 | 98 | no |
| DUK/SO | 0.82 | 0.81 | −2.19 | 63 | no |
| MA/V | 0.84 | 0.95 | −2.38 | 53 | no |
| HD/LOW | 0.91 | 0.97 | −2.36 | 52 | no |
| **UPS/FDX** | 0.35 | 0.87 | **−3.06** | 33 | **YES** |
| **WFC/USB** | 1.44 | 0.96 | **−3.95** | 21 | **YES** |
| CAT/DE | 1.42 | 0.63 | −1.99 | 74 | no |
| MCD/YUM | 0.27 | 0.24 | −1.18 | 188 | no |

Three pairs pass: **KO/PEP, UPS/FDX, WFC/USB** — beverages, parcel logistics,
commercial banks. High correlation alone is *not* enough (MA/V and HD/LOW are
0.95/0.97 correlated but fail the stationarity test — they drift apart), which is
exactly the discipline cointegration adds over naive "trade correlated names".

## 5 · Main results — US equities (OOS, after 5 bps/side costs)

The deliverable is a **portfolio of the cointegration-passing pairs**
(equal-weight), which is how a real stat-arb desk runs the strategy. Single
pairs are noisy; the portfolio diversifies idiosyncratic blow-ups (e.g. MCD/YUM,
MA/V lose money and are correctly excluded by the filter).

| portfolio | 70/30 split OOS | 5-fold expanding WF |
|---|---|---|
| all 10 pairs (no filter) | Sharpe −0.05, DD −2.1% | Sharpe +0.88, DD −2.6% |
| **cointegration-filtered (3 pairs)** | **Sharpe +1.13**, Sortino 1.84, CAGR 3.5%, DD **−2.2%** | **Sharpe +1.12**, Sortino 1.73, CAGR 3.3%, DD −2.2%, TotRet +10.4% |

The 70/30 split is fully causal (β and pair-selection fit on the first 70 %,
traded on the held-out 30 %). The 5-fold expanding window re-fits β on each
growing train block and stitches the OOS test blocks; it agrees closely
(1.12 vs 1.13), which is the cross-validation we want. **Criterion 1 is met:
OOS Sharpe ≥ 1.0 with max drawdown of just 2.2 % (≪ 30 %).**

The filter matters: trading *all* pairs gives a ~0 split-OOS Sharpe, because the
non-cointegrated pairs (which the premise says should not be traded) add noise.
Trading only what the thesis sanctions doubles the risk-adjusted return.

## 6 · Diversification — the decisive result (Criterion 2)

Daily-return correlation of the filtered equity OOS stream against long-biased
strategies run on an equal-weight index of the same leg stocks:

| | pairs OOS | buy&hold index | SMA 20/50 | BBReversion |
|---|---|---|---|---|
| **pairs OOS** | 1.000 | **0.030** | **−0.056** | **−0.001** |
| buy&hold index | 0.030 | 1.000 | 0.747 | 0.175 |
| SMA 20/50 | −0.056 | 0.747 | 1.000 | 0.196 |
| BBReversion | −0.001 | 0.175 | 0.196 | 1.000 |

The pairs book is **essentially uncorrelated** (|ρ| ≤ 0.06) with buy-and-hold,
trend-following and single-asset reversion — far below the 0.4 bar. This is the
textbook signature of a market-neutral strategy and the strongest reason to add
it: a positive-Sharpe, ~zero-beta return stream is pure diversification for a
book otherwise dominated by long-biased momentum/trend bets.

## 7 · Robustness

**Parameter stability** — filtered-portfolio 70/30 OOS Sharpe across neighbours:

| lookback \ entry_z | 1.5 | 2.0 | 2.5 |
|---|---|---|---|
| 40 | 0.20 | 0.40 | 1.19 |
| **60** | 0.83 | **1.13** | 1.40 |
| 90 | 0.95 | 0.46 | 0.89 |

**All nine settings are positive** (sign-stable, 0.20–1.40). The `entry_z` axis
at `lookback=60` is stable (0.83 / 1.13 / 1.40). The `lookback` axis is the more
sensitive one (0.40 at 40, 0.46 at 90 vs 1.13 at 60) — so the headline magnitude
is not invariant to lookback, though the strategy never loses money OOS on any
neighbour. Disclosed honestly as the main fragility.

**Regime breakdown** (filtered-portfolio WF OOS net returns):

| regime | days | ann. return | Sharpe | max DD |
|---|---|---|---|---|
| 2015 selloff / oil crash | 266 | +4.0 % | **1.51** | −1.6 % |
| 2016 recovery | 213 | −0.1 % | 0.07 | −2.2 % |
| 2017 low-vol melt-up | 251 | +2.7 % | 0.96 | −1.5 % |
| 2018 vol spike (partial) | 26 | +37 % | 4.38 | −1.0 % |

Strongest in **high-dispersion stress** (2015 selloff, 2018 vol spike) and only
flat in the calm 2016 grind — economically coherent: relative-value convergence
accelerates when dispersion widens, which is precisely when long-biased momentum
strategies whipsaw. (Criterion 3; the 2018 figure is a 26-day small sample.)

## 8 · FX cross-check (appendix, 2 bps/side, traditional market)

| | screen | 70/30 OOS | 5-fold WF |
|---|---|---|---|
| EURUSD/GBPUSD | ADF −1.55 (no) | Sharpe +0.43 | +0.84 |
| AUDUSD/USDCAD | ADF −3.44 (YES) | Sharpe +0.64 | +0.74 |
| all-pairs portfolio | — | Sharpe +0.70, DD −1.4% | **+1.08**, DD −1.5% |

The same machinery, untouched, produces positive risk-adjusted OOS returns on a
second, independent traditional market (the commodity-dollar pair AUD/CAD is the
cleanly-cointegrated one). This corroborates that the edge is the *method*, not a
single lucky equity pair.

## 9 · Verdict, limitations, next steps

**Accepted** on traditional markets. Criterion 1 (filtered equity portfolio OOS
Sharpe 1.12–1.13, DD 2.2 %) **and** Criterion 2 (correlation ≈ 0 with existing
long-biased strategies) are met; Criterion 3 (stress-regime strength) is
supported. The honest framing: **modest standalone return, exceptional
diversification.** Deploy small, sized for its low volatility, as a market-
neutral sleeve in a multi-strategy book — not as a standalone return driver.

**Limitations.**
1. Data ends 2018 (equities) / 2022-03 (FX) due to the sandbox allowlist, so the
   2020 COVID crash and deep-2022 bear are untested. Re-validate when post-2018
   equity OHLC becomes reachable.
2. `lookback` sensitivity (§7) — magnitude, not sign, is fragile.
3. β is re-fit only at fold boundaries; a continuously-rolling (Kalman) hedge
   ratio would track drift better and is the obvious upgrade.
4. The 5-fold WF applies the pair-selection threshold from the 70 % screen, a
   mild selection look-ahead for early folds; the 70/30 split (the headline) is
   fully clean and agrees.
5. Daily bars + no borrow/short-fee modelling — large-cap shorts are cheap to
   borrow, so this is a minor omission here but matters for smaller names.

**Next steps.** Kalman-filter hedge ratio; widen the equity universe and let the
ADF filter pick pairs dynamically each fold; add a half-life-based holding cap;
optionally add a crypto cross-check (BTC/ETH, ETH/SOL) purely as supplementary
robustness, never in the acceptance path.

## Reproduce

```bash
uv run pytest tests/test_pairs_trading.py -q      # 19 unit tests
uv run python research/pairs_trading_backtest.py  # full validation battery
```
