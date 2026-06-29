# MAX-effect / lottery anomaly on US large-cap basket — REJECTED

**Branch**: `agent/research-2026-06-29-lottery-max`
**Date**: 2026-06-29
**Verdict**: REJECT — does not clear (I)+(II) on this universe; in fact the
filter is a *negative* tilt vs equal-weight.

## What this round tried

Bali, Cakici & Whitelaw (2011) — "Maxing Out: Stocks as Lotteries and the
Cross-Section of Expected Returns" — document that stocks with the highest
trailing-month MAX daily return underperform afterwards (the "lottery"
anomaly: retail bid lottery-like names above fundamentals, then they revert).

Implementation:

* `quant.alpha.lottery.MaxReturn` — MAX over a rolling window of daily simple
  returns. Strictly causal.
* `quant.strategy.max_lottery_avoid.MaxLotteryAvoid` — long-only avoid-top-MAX
  tilt (equal-weight the bottom `keep_frac` by MAX). Long-only because (a) the
  short leg of low-vol family factors fights bull markets, per this repo's own
  A-share evidence (`research/cn_factors_e2e.py`), and (b) high-MAX names are
  often hard to borrow.
* Diagnostic L/S sleeve (long bottom-30%, short top-30%) put through
  `run_experiment` for gate rigor.

Universe: **74 single-name US large caps** committed in `market_data/us/stock/`
(SPY/QQQ/IWM/DIA/GLD/TLT/XL\* ETFs removed). 2004-01-02 → 2026-06-26, 5,656
trading days.

## Result table (5-fold OOS, 5bps, monthly rebalance)

| Metric | Long-only avoid (keep_frac=0.7, mw=21) |
|---|---|
| basket OOS Sharpe (5bps) | **+0.74** |
| basket OOS Sharpe (10bps / 2× cost) | **+0.74** |
| worst-fold Sharpe | +0.27 |
| 5 fold Sharpes | +0.83 / +1.02 / +1.00 / +0.29 / +0.73 |
| MaxDD | **−33.6%** |
| corr vs 12-1 momentum basket | **+0.87** |
| corr vs SPY | **+0.94** |
| excess vs equal-weight basket Sharpe | **−0.68** |
| excess vs equal-weight basket AnnRet | **−2.31%** |
| L/S diagnostic OOS Sharpe | **−0.64**  (run_experiment REJECT, DSR P=0.00) |
| L/S diagnostic MaxDD | −67.6% |

Param stability (5-fold OOS): all 9 (window × keep_frac) cells in
{10, 21, 42} × {0.6, 0.7, 0.8} land within 0.69 – 0.76 Sharpe. The signal is
*not* fragile — it just isn't there. The headline is essentially
equal-weight basket return.

Regime decomposition (default mw=21, keep=0.7):

| regime | Sharpe |
|---|---|
| covid_2020 | −0.30 |
| post_covid_2020_2021 | +2.25 |
| hike_2022 | **−0.43** |
| post_hike_2023_2025 | +0.91 |

(GFC 2008 not in the OOS sample — 5-fold expanding split starts later.)

## Verdict against (I)+(II)

**(I)-1 standalone alpha** — REQUIRES basket OOS Sharpe ≥ 1.0, worst fold ≥ 0,
MaxDD ≤ 30%.  → **FAIL**: Sharpe 0.74 < 1.0; MaxDD −33.6% > 30%.

**(I)-2 real diversifier** — REQUIRES basket OOS Sharpe ≥ 0.5 net of cost AND
|corr| with existing book < 0.4.  → **FAIL**: corr 0.87 with 12-1 momentum
basket and 0.94 with SPY. The strategy is a long-only equity tilt — almost
pure market beta. Per the routine's own warning (教训 #1),
"market-neutral pairs and ~80%-cash calendar strategies mechanically have low
correlation; that's not alpha." Here we don't even get the mechanical low
correlation: this *is* the beta book.

**(II) cost-robust** — PASS (Sharpe unchanged at 2× cost; rebalance is monthly
so turnover is low and cost is not the active variable).

**(II) basket headline** — PASS (we didn't pick a single-name winner).

## Why it failed (mechanism, not implementation)

The MAX premium in BCW 2011 is concentrated in:

* **Small caps** (their decile-10 MAX names are micro/mid-caps).
* **Low-priced stocks** (lottery preference is tied to share-price level).
* **Retail-heavy names** (retail is the marginal lottery buyer).

This repo's committed cross-section is the **opposite** universe: 74 mega-cap
single names (AAPL/MSFT/NVDA/AMZN/...). There are essentially no lottery
candidates in this set — even NVDA's 30% spikes are macroeconomically driven
narratives, not lottery preference. Filtering out the recent top-MAX names in
a basket of large caps means filtering out *true momentum winners* (NVDA,
META, etc. after Q-earnings beats) — which is why the excess vs equal-weight
is **negative**: we are systematically dropping the winners.

This is consistent with the L/S diagnostic result. The short-high-MAX leg
loses badly here (Sharpe −0.64) because high MAX in this universe is a
*good* sign (post-earnings momentum), not a bad one (retail-bid lottery).

## When this would be worth re-trying

* **Different universe**: small-cap or all-NYSE stocks (3000+ names) where
  the BCW effect actually lives. That requires either a multi-name OHLC
  source we don't yet have committed, or the deferred R2 archive.
* **Different signal definition**: MAX(5) instead of MAX(21) (skewness-of-
  daily-returns variant — Boyer-Mitton-Vorkink 2010), again on a wider
  universe.
* **Different formulation**: long-only "low-MAX, low-price, low-size"
  composite for retail-heavy names. Again wider universe required.

None of those are wins on this universe; revisit when the multi-stock data
layer expands beyond the committed 74 large caps.

## Artifacts

* `src/quant/alpha/lottery.py` — `MaxReturn` factor (kept; correct and
  general-purpose, ready for use on a future wider universe).
* `src/quant/strategy/max_lottery_avoid.py` — `MaxLotteryAvoid` long-only
  tilt strategy (kept; correct; just empirically inert on this universe).
* `tests/test_lottery_max.py` — 11 unit tests, all green; includes the
  truncation-invariance / no-lookahead test.
* `research/lottery_max_e2e.py` — this routine's e2e harness, reproducible.
