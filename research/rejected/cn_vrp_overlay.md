# REJECTED — CN index-option VRP / skew as a de-risking overlay (50/300/500)

**Date:** 2026-07-18   **Ticket:** qs-v0j (stack = overlay)
**Script:** `research/pods/podA_cn_vrp/eval.py` (+ `results.json`); pod runner in alpha-fleet batch.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II). The **VRP signal is real**
(implied vol is systematically above realized), but it does **not** translate into a tradeable
de-risking overlay: the overlay is 93% correlated with just holding the index, times its de-risking
wrong, and is negative *before* costs.

## What we tried

The variance-risk-premium (VRP) as a **regime / de-risking overlay** on Chinese broad index
exposure. For each of the three listed-option underlyings (SSE 50 / CSI 300 / CSI 500) we form
`VRP = ATM implied vol − trailing realized vol` and use it as a switch: when VRP compresses /
turns adverse, scale down index exposure; otherwise stay invested. The overlay is long-only,
lot-respecting, and causally gated (all inputs lagged).

- **Data reality:** the intended per-name ETF price files were missing, so we fell back to the raw
  index levels — `000016.SH` (SSE 50, 2768 obs), `000300.SH` (CSI 300, 1581 obs), `000905.SH`
  (CSI 500, 916 obs). ATM IV proxied from the option surface; RV from the index level.
- **Signal check (passes):** mean VRP ≈ **+0.03** across the three — i.e. implied is *systematically*
  above realized, the variance risk premium is positive, as theory predicts. The overlay is active
  (de-risks) ~**16%** of the time.

## Result — the premium exists but the overlay is not tradeable

| metric (VRP de-risking overlay on CN index, long-only) | value |
|---|---|
| 5-fold OOS Sharpe | **−0.29** |
| worst fold Sharpe | **−1.13** |
| correlation vs buy-and-hold index | **0.93** |
| Sharpe @ 2× cost | **−0.32** |
| **2022 bear-market Sharpe** | **−1.60** |
| n_trials (pre-registered) | 6 |

Mean VRP is positive (**+0.03**) — the *premium* is there — but every downstream tradeability gate
fails: OOS Sharpe is negative, the worst fold is a disaster (−1.13), and 2× cost only makes it worse.

## Why — a de-risking switch that de-risks at the wrong time, and adds nothing over buy-and-hold

1. **0.93 correlation with buy-and-hold** = the overlay is essentially *"hold the index, occasionally
   flinch"*. It provides no genuine risk reduction or diversification — you are paying turnover to
   reproduce the underlying with slightly worse timing.
2. **The de-risking is mistimed.** The whole pitch of a VRP overlay is defensive: cut exposure before
   drawdowns. But in **2022** — precisely the bear-market regime it claims to protect against — it
   scored **−1.60**, i.e. it *lost money in the regime it was supposed to defend*. That is a direct
   **falsification of the defensive claim**, not merely a weak result.
3. **Negative before costs.** OOS Sharpe is already −0.29 pre-cost; the cost model only confirms the
   verdict. There is no cost-relaxation argument that rescues it.

**Economic reading:** on Chinese *index* options, VRP is real as a *premium* but is **not
harvestable as an incremental overlay** on directional index exposure. Buying protection or scaling
exposure off the VRP signal does not beat simply holding the index — the overlay's timing is worse
than doing nothing.

## When it would be worth revisiting

- **Real variance harvesting, not an overlay.** VRP is a *sell-side* premium: it pays those who *sell*
  variance (short straddles / variance swaps), not those who use it to time a long book. Re-test as a
  genuine **short-variance sleeve** with a real option-selling venue and delta-hedging — with the full
  short-gamma tail risk modeled (2015/2016 CN vol spikes), not as a de-risking dial on a long index.
- **Minute-level ETF data.** If per-name ETF minute bars become available (the fallback to index
  levels lost the intended granularity), the RV estimate — and thus the VRP timing — would be cleaner.
  It is unlikely to flip the sign, but it would remove the data-quality caveat.
- **Skew, not just level.** We used the VRP level; a term-structure / skew formulation (risk-reversal
  as a crash-fear gauge) is a different signal and was not tested here.
- Do **not** re-quote "mean VRP +0.03" as evidence of a strategy — a positive premium that you cannot
  trade into positive OOS Sharpe is a documented non-result.
