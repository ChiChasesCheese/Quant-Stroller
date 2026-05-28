# Rejected: Cointegration Pairs Trading (z-score stat-arb)

**Date:** 2026-05-28
**Verdict:** REJECTED on traditional markets. No out-of-sample edge.
**Branch:** `agent/research-2026-05-28-pairs-trading`

---

## What was tried

A classic market-neutral statistical-arbitrage strategy: for an economically
related pair (same industry), estimate a rolling hedge ratio `beta` by OLS of
`log(Y)` on `log(X)`, form the residual spread `s = log(Y) - beta*log(X)`,
standardise it to a rolling z-score, and trade reversion:

- `z <= -entry` → long spread (long Y, short beta·X)
- `z >= +entry` → short spread (short Y, long beta·X)
- exit when `|z| <= exit`; hard stop at `|z| >= stop`; time-stop at `max_hold`.

Positions are constructed dollar-neutral (`w_y + w_x = 1`), so the common
factor cancels and only the idiosyncratic convergence is left. Motivation:
Gatev–Goetzmann–Rouwenhorst (2006), Engle–Granger (1987), Avellaneda–Lee
(2010). The intended role was an **uncorrelated diversifying sleeve** — every
strategy already on `main` (SMA crossover, Donchian trend, cross-sectional /
dual / risk-parity momentum, Bollinger reversion) is net-long-directional, so
a dollar-neutral pair would, in principle, earn its slot via low correlation
even at a modest stand-alone Sharpe.

### Implementation (kept, parked — not promoted to the book)

- `src/quant/strategy/pairs_trading.py` — `PairsTrading(Strategy)`, fully
  causal (beta and z-score bands shifted one bar; only today's spread touches
  today's prices), uses the full long/short `Signal` (all four event series).
- `tests/test_pairs_trading.py` — 12 tests: arg validation, shape/dtype,
  empty/short/NaN inputs, beta recovery on a known ratio, entries fire at the
  z-extremes on the correct side, every position closes, `max_hold` flush, a
  **truncation-invariance (no-lookahead)** test, and an end-to-end
  dollar-neutral P&L that is **positive on a synthetic mean-reverting spread**
  (guards the long/short sign). All pass; the strategy is correct.
- `research/pairs_trading_backtest.py` — reproducible OOS backtest.

The code is left in the tree precisely because the implementation is validated
and the failure is regime/era-specific, not a bug — see "When to retry".

## Data

The only daily *individual-equity* panel reachable from the sandbox allowlist
(`raw.githubusercontent.com` only; yfinance/stooq/Yahoo API all return proxy
403) is `plotly/datasets/all_stocks_5yr.csv`: **505 S&P 500 constituents,
daily OHLCV, 2013-02-08 → 2018-02-07** (Yahoo-sourced, MIT). ~5 years, 1259
trading days, 473 names with full history. Loader added:
`research/data_loader.fetch_sp500_5yr` / `sp500_close_panel`.

14 pre-registered same-industry pairs (no all-pairs mining): KO/PEP, V/MA,
HD/LOW, XOM/CVX, GS/MS, DUK/SO, C/BAC, USB/PNC, WMT/TGT, UPS/FDX, CME/ICE,
PG/CL, SLB/HAL, MET/PRU.

Costs: **5 bps** per unit gross traded (US equity, round-trip-esque).

## Why it failed

Equal-weight portfolio of all 14 pairs, full sample:

| | Sharpe | total return |
|---|---:|---:|
| **gross (0 bps)** | **−0.29** | −2.3% |
| net (5 bps) | −0.81 | −6.2% |

The decisive number is the **gross** Sharpe of −0.29: the raw signal has no
edge *before* costs. This is not a transaction-cost problem — costs merely
turn a no-edge signal into a clear loser. Only 5 of 14 pairs have a positive
gross full-sample Sharpe.

**70/30 train→test OOS** (test = 2016-08 … 2018-02): the equal-weight
portfolio of the 11 train-selected pairs returns **OOS Sharpe −2.15**, total
−4.7%. The train-window half-life screen is worse than useless — it *excluded*
WMT/TGT (half-life 77d) which scored OOS +0.94, and *kept* CME/ICE which scored
OOS −1.94. The selection criterion does not predict OOS performance.

**Walk-forward** (5 expanding OOS folds, net): Sharpe −0.96, −1.40, +0.46,
−0.45, −1.54. Four of five folds negative; the one positive fold spans the
Aug-2015/Jan-2016 vol spike, the only window where reversion briefly paid.

**Parameter stability:** stably bad. Full-sample net Sharpe is −1.53, −0.81,
−0.61 at `entry_z = 1.5, 2.0, 2.5`. Tightening to fewer, more extreme trades
only makes it less negative — there is no peak to be near.

**Market-neutrality (the one property that worked):** corr with the
equal-weight market = **−0.29** — genuinely low, as designed. But an
uncorrelated sleeve only diversifies if it at least breaks even; a sleeve with
negative expected return subtracts from the book regardless of its
correlation. So acceptance criterion #2 (diversification) cannot rescue it,
and #1 (OOS Sharpe ≥ 1.0) and #3 (regime strength) fail outright.

### Economic interpretation (this is an expected result)

The simple distance/z-score pairs edge documented by Gatev et al. on 1962-2002
data **decayed to nothing after ~2003**, as the trade crowded and execution
costs fell — exactly what Do & Faff (2010), *"Does Simple Pairs Trading Still
Work?"* report (profitability collapses, net returns marginal-to-negative for
2003-2009). 2013-2018 was additionally a low-volatility, persistently-trending
bull regime, the worst environment for convergence: large-cap pairs that
"should" mean-revert instead *drift apart* on idiosyncratic fundamentals
(V outran MA, HD/LOW re-rated, energy names decoupled on the 2014-16 oil
crash). The spreads were not stationary over the holding horizon. The strategy
faithfully reproduces a known, published negative result.

## Compliance with the market-selection discipline

The verdict is decided **entirely on US equities**. Crypto was deliberately
**not** used to manufacture a pass — a funding-style or BTC/ETH spread might
well look better on a 10×-rocketship sample, but that would be exactly the
survivorship-on-a-rocketship trap the mandate forbids, and a crypto-only edge
cannot be cross-validated on the traditional markets where this sleeve was
supposed to live. So no crypto appendix is attached.

## When to retry (and what would have to change)

Worth revisiting **only** with materially different inputs, not parameter
fiddling on this universe:

1. **A crisis / high-dispersion regime.** Pairs convergence pays when
   correlations spike and spreads are forced wide then snap back — 2008-2009,
   Mar-2020, or any high-VIX window. The current data has none. Getting
   post-2019 daily equity data past the sandbox proxy (Tiingo/Yahoo/stooq
   allowlist, or a maintained GitHub mirror covering 2020-2025) is the single
   highest-value unblock; logged in `research/meta/`.
2. **A harder-to-arbitrage universe** — mid/small-caps, ADR-vs-ordinary,
   dual-listed share classes, or closed-end-fund/NAV pairs — where the
   convergence is mechanically enforced rather than statistical, and crowding
   is lower.
3. **A real cointegration test** (Engle-Granger ADF / Johansen via statsmodels,
   not currently a dependency) for selection, plus a Kalman time-varying beta.
   These improve selection and hedging but **will not** create an edge that the
   gross-of-cost result shows is simply absent in liquid large-caps post-2003.

Until then: an honest negative. The implementation is sound and parked; the
alpha is not there in the only traditional data we can currently reach.
