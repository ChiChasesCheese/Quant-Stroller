# Rejected: Cross-sectional short-term reversal on G10 FX (`xs_reversal`)

**Date:** 2026-05-25
**Status:** REJECTED — real but fragile, regime-dependent edge; does not clear the
robustness bar.
**Validation market:** G10 FX (traditional market), daily, 2009-01-01 → 2026-05-15.
**Implementation:** `research/xs_reversal_strategy.py` (`XSReversal`, a
`PortfolioStrategy`). Kept out of the production `src/quant/strategy` namespace
because it is not allocatable as-is. Backtest: `research/xs_reversal.py`.

---

## 1 · Hypothesis and why it was worth trying

Cross-sectional short-term reversal is one of the oldest documented anomalies:
the assets that have *under*-performed their peers over the last days-to-weeks
tend to bounce, and the recent out-performers give some back (Lehmann 1990;
Jegadeesh 1990; Lo & MacKinlay 1990). Mechanically it is **liquidity
provision** — leaning against uninformed flow is paid most when
volatility/dislocation is high, the opposite footprint to the repo's
procyclical book (SMA crossover, Donchian trend, cross-sectional *momentum*,
dual momentum, risk parity). So even a modest stand-alone Sharpe could, in
principle, earn a slot through diversification.

It is also a genuinely **new axis** for the library: it is the dual of
`cs_momentum` (long the losers, not the winners), it is **dollar-neutral
long/short** (no existing strategy shorts or is market-neutral), and it is
cross-sectional rather than the single-asset time-series mean reversion of
`bb_reversion`.

### Why FX, not crypto or stocks

Per the round's market-selection discipline, the anchor must be a **traditional
market**. Inside the agent sandbox only `raw.githubusercontent.com` is
reachable; yfinance/Yahoo/Stooq are 403. The one rich, daily, multi-year
traditional dataset available there is the Fed H.10 daily exchange rates
(`datasets/exchange-rates`, 1971→2026, 22 currencies). The G10 subset (Euro,
JPY, GBP, CHF, AUD, CAD, NZD, SEK, NOK) gives a 9-asset cross-section — a clean
home for a cross-sectional strategy and ≥ 2 traditional-market instruments.
A reusable loader (`research/data_loader.fetch_fx_panel`) was added so future
rounds can re-use the same pipeline.

## 2 · Construction (all causal)

On a wide (ts × currency) panel of **USD-per-foreign** prices (so a column
behaves like a long position in that currency):

1. `ret_t = close_t / close_{t-lookback} - 1` (trailing return, per currency).
2. `signal_t = -ret_t` (contrarian: high for recent losers).
3. cross-sectionally **rank** the signal each bar, **demean** the ranks (row nets
   to zero → dollar-neutral) and normalise by Σ|weight| (gross = 1.0,
   ≈ 0.5 long / 0.5 short).
4. **Holding-period gate**: rebalance every `holding_period` bars, hold weights
   in between (turnover control).

`target_weights` performs **no** internal shift; the backtest applies the
one-bar decision→fill lag (`weights.shift(1)`). Costs: **2 bps per unit of
turnover** (forex), charged on the summed absolute weight change across both
legs. Rank weighting (not a concentrated top/bottom-K bucket) is deliberate —
a tertile book on this universe is dominated by the two extreme names and
back-tests strongly **negative** (full-period Sharpe ≈ −0.65); the smooth rank
spread is the only construction with positive expectancy.

Default parameters `lookback=21` (one-month reversal, the literature standard),
`holding_period=5` (weekly) are round, non-tuned values. **The strategy has no
parameters fitted on the data**, so the 70/30 "OOS" is genuinely out-of-sample
(it is just performance over the later window), not the result of in-sample
optimisation.

## 3 · Results (net of 2 bps costs)

### Headline 70/30 split
| Window | Sharpe | MaxDD | CAGR |
|---|---|---|---|
| IS  2009-01 → 2021-02 | 0.02 | — | — |
| OOS 2021-03 → 2026-05 | **0.55** | −3.2% | +1.5% |

The in-sample Sharpe is ~0, the later window is +0.55. That is *not* an
overfit-then-decay pattern (there are no fitted parameters); it means the edge
**only showed up in the most recent third of the sample**.

### 5-fold expanding walk-forward (each block fully OOS, no refit)
| Fold | Period | Sharpe | MaxDD |
|---|---|---|---|
| 1 | 2015-12 → 2018-01 | +0.24 | −4.7% |
| 2 | 2018-01 → 2020-02 | **−0.54** | −4.1% |
| 3 | 2020-02 → 2022-03 | **−0.20** | −5.7% |
| 4 | 2022-03 → 2024-04 | +0.51 | −2.7% |
| 5 | 2024-04 → 2026-05 | +0.64 | −3.0% |
| **mean / median** | | **+0.13 / +0.24** | |

This is the decisive table. The strategy **lost money for ~4 years
(2018-2022)** and the mean OOS Sharpe across folds is 0.13. That is not a
robust alpha.

### Regime breakdown
| Regime | Sharpe | MaxDD | AnnRet |
|---|---|---|---|
| 2020-2021 (covid/bull) | −0.24 | −5.9% | −0.9% |
| 2022 (hikes/bear)      | +0.46 | −3.1% | +1.8% |
| 2023-2025 (recovery)   | +0.80 | −3.2% | +2.1% |

Positive when expected (2022 stress, 2023-25), negative through the low-vol
2020-21 melt-up — directionally consistent with the liquidity-provision thesis,
but too weak in 2022 (0.46) to call "strong".

### Parameter stability (OOS Sharpe, 30% test block)
`lookback ∈ {15,21,30} × holding ∈ {3,5,10}` spans **0.17 → 0.57**. The
`holding=10` variants (0.17, 0.29) fall well outside a ±30% band around the
default (0.53). Stability is only marginal.

### Leave-one-currency-out (OOS Sharpe)
Ranges 0.23 (drop JPY) → 0.70 (drop AUD); base 0.53. No single currency *makes*
the strategy, but dropping JPY roughly halves it — a thin, concentrated edge.

### Correlation vs existing book (daily returns, common dates)
| vs | corr |
|---|---|
| long-all-FX (beta proxy) | +0.055 |
| FX momentum (the dual)   | **−0.849** |
| `cs_momentum` (crypto)   | +0.038 |
| `trend_following` (crypto) | +0.003 |

Near-zero against the actual (crypto) repo strategies — but that is mostly the
trivial consequence of a different asset class. The −0.85 against an FX-momentum
book shows the "diversification" is really just *the short side of momentum*,
not an independent return stream.

### Crypto cross-check (footnote, not part of accept/reject)
On a 7-coin daily panel (10 bps), OOS Sharpe **−1.28**, MaxDD −60%. Reversal is
the wrong sign in crypto (a momentum/trend market). No cross-asset robustness.

## 4 · Why it was rejected

Against the round's acceptance criteria (OR; traditional market is the anchor):

1. **OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, stable** — *Fail.* Headline OOS 0.55,
   walk-forward mean 0.13; only marginal parameter stability.
2. **Correlation < 0.4 with existing strategies** — technically met
   (≈ 0 vs the crypto book), but it is the short side of momentum (−0.85), and
   accepting on this alone for a strategy whose walk-forward mean Sharpe is 0.13
   would be "凑达标" — buying a diversification slot with a non-robust signal.
   That is exactly the path the round brief forbids.
3. **Strong in a specific regime (esp. 2022)** — *Partial.* Positive in 2022
   (0.46) and 2023-25 (0.80) with a clean economic story, but negative in
   2020-21 and across two walk-forward folds. "Strong" is a stretch.

Two further marks against robustness:
- **Data-hygiene sensitivity.** Whether ~185 country-holiday rows (one currency
  stale, forward-filled) are kept or dropped swings the OOS Sharpe from **0.52
  to 0.75**. An edge that moves that much on a bookkeeping choice is fragile.
- **No cross-asset survival** (crypto −1.28).

The implementation itself is correct and causal (production class and the
exploration pipeline agree at 99.5% return correlation; truncation-invariance
holds). The problem is the *alpha*, not the code.

## 5 · Conditions under which it is worth retrying

- **Volatility/dislocation regime filter.** The edge is concentrated in
  high-vol periods (2022+, the liquidity-provision thesis predicts exactly
  this). Gating the book to days when realised FX vol or VIX is elevated may
  rescue the 2018-2021 dead zone — but it must be tuned on a held-out split, not
  the windows already inspected here, or it just curve-fits the good folds.
- **Richer / deeper cross-section.** 9 currencies is a thin panel for a
  cross-sectional bet. Adding EM FX, or porting to a US-sector-ETF or
  single-stock universe (needs an equity-OHLC data source the sandbox does not
  currently reach — see `research/meta/2026-05-07-bottlenecks.md`), would give
  the rank spread more breadth and likely a steadier Sharpe.
- **Intraday horizon.** Classic short-term reversal is strongest at the
  daily-to-weekly *open*; the effect on close-to-close daily bars is the weak
  tail of it. Intraday (e.g. overnight-gap reversal) is the natural next probe
  if intraday data becomes available.
- **Transaction-cost realism.** At 2 bps the book is positive; reversal is
  turnover-heavy, so a higher/again-realistic cost or a turnover-banded
  rebalance should be stress-tested before any allocation.

## 6 · Artifacts

- `research/xs_reversal_strategy.py` — the `XSReversal` implementation (kept for
  a future retry; **not** in the production strategy library).
- `research/xs_reversal.py` — full validation harness; reproduces every number
  above (`uv run python research/xs_reversal.py`).
- `research/data_loader.py::fetch_fx_panel` — reusable G10 FX loader (net-new,
  reusable infrastructure regardless of this strategy's fate).
