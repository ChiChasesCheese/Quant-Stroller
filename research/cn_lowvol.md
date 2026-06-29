# A-share long-only low-volatility — and the strict data handling it forced

**Date:** 2026-06-29   **Script:** `research/cn_lowvol_e2e.py`   **Verdict:** REJECT (but the data-handling work is the keeper)

## The real deliverable: correct A-share data handling

The brief was "build an A-share strategy, strictly ensure correct data handling." The data
handling turned out to matter more than the strategy. Two concrete bugs were found and fixed,
and one is demonstrated to flip the result:

1. **Returns must use `close / pre_close − 1`, not `close.pct_change()`.** The jqdata price
   parquet has `factor == 1.0` for every name — prices are **raw / unadjusted**. There are
   **841 ex-dividend / split events across 335k sample trading days** (≈0.25% of days), with a
   **max single-day adjustment gap of 75%**. `close.pct_change()` books those distributions as
   spurious −X% crashes, which especially poisons a *volatility* factor (a dividend-payer looks
   wildly volatile). `pre_close` is jqdata's corporate-action-adjusted previous close, so
   `close/pre_close − 1` is the true total return. We rebuild a clean back-adjusted index from it.
   **Impact (same strategy, only the return definition changes):**

   | low-vol long-only | OOS Sharpe | CAGR | MaxDD |
   |---|---|---|---|
   | naive raw `close.pct_change()` | **0.09** | 0.1% | −40.1% |
   | correct `close/pre_close` | **0.32** | 4.0% | −32.3% |

   A 3.5× swing in Sharpe purely from getting the adjustment right.

2. **`cn_stock.yaml` stamp duty was 10× too high** (`stamp_tax_bps: 50`, but its own comment says
   "0.05% = 5bps"; 50bps = 0.5% was the pre-2008 rate). Fixed to 5.

Also applied (all causal, all verified by the gates): survivorship-free PIT HS300+ZZ500 universe,
`paused` days dropped, `MarketStructure(cn.stock)` frictions (no-short / ±10% price-limit / T+1),
XSHG-calendar annualization (**242/yr**, not 252), first-of-month (causal) rebalance so the
truncation-invariance gate passes, and the `trade_mode` gate confirming the book is long-only.

## The strategy result (honest)

Hold the lowest-60d-vol quintile, equal weight, monthly, long-only (retail can't short A-shares).

| 2005→2026, A-share cost ~10bps | Sharpe | CAGR | MaxDD |
|---|---|---|---|
| Buy & hold equal-weight index (adj) | **0.56** | 12.6% | −72.4% |
| Low-vol long-only | 0.32 | 4.0% | −32.3% |

REJECT: DSR P=0.66 (<0.95), and it **does not beat buy-and-hold on Sharpe** (0.32 < 0.56). Its
only edge is halving the drawdown (−32% vs −72%) — a genuinely more *holdable* book, but lower
return and lower risk-adjusted return. Regime: weak in COVID (−0.64) and the 2022 hike (−0.52).

## Why / takeaway

Equal-weight A-share buy-and-hold has a strong small-cap tilt that carried the full sample; a
long-only low-vol tilt gives that up for stability. Consistent with the earlier finding: **A-share
long-only single factors don't beat buy-and-hold risk-adjusted — the cross-sectional alpha needs a
short leg the market forbids.** A real long-only edge would need a multi-signal composite that adds
return (not just cuts risk), or a different mechanism. The lasting value here is the verified
data-handling recipe, now reusable for every A-share study.
