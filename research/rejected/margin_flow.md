# REJECTED — CN margin-balance (融资融券) flow as a cross-sectional alpha

**Date:** 2026-07-18   **Ticket:** qs-0ap (stack = alpha, cn.stock long-only)
**Script:** `research/pods/podD_margin_flow/eval.py` (+ `results.json`); pod runner in alpha-fleet batch 2.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II). Net margin flow carries **no
tradeable long-only alpha**. The one genuine finding is a *mechanism* finding, not a strategy:
**margin inflow is a weak contrarian signal** — names whose margin-financing balance grows fastest
subsequently *underperform* — consistent with "retail leverage crowding → future underperformance".

## What we tried

Margin-financing balance (融资余额) is the money retail/leveraged longs borrow to buy stock — a
direct read on **leveraged bullish sentiment**. We built a cross-sectional factor from the
period-over-period *net margin flow* (standardized change in financing balance), then **residualized**
it against recent returns (trailing 20d / 60d) and size, to strip out the mechanical "margin chases
what already went up / big names carry more margin" contamination and isolate any incremental signal.

- **Universe / span:** cn.stock, 2010–2026 (margin data starts 2010). Long-only, lot-respecting
  (A-share 100-share lots), causally gated (all margin inputs lagged).
- **Cost:** 21 bps per side (cn cost_profile, includes stamp duty on sells). n_trials = 5 (pre-registered).
- **Two arms:** raw net-flow factor, and the residualized (return+size purged) factor.

## Result — negative gross, negative after residualization, pure beta

| metric (net margin-flow factor, cn long-only) | value |
|---|---|
| 5-fold OOS Sharpe — **residualized arm** | **−0.16** |
| 5-fold OOS Sharpe — raw arm | **−0.22** |
| residual minus raw increment | **+0.056** |
| worst fold Sharpe | **−0.58** |
| correlation vs market | **0.98** |
| Sharpe @ 2× cost | **−0.34** |
| 2022 bear-market Sharpe | **−1.21** |
| parameter dispersion (across lookbacks) | **1.09** (unstable) |
| rank-IC (residual) | **−0.012** (IC-IR −2.2) |
| research L/S Sharpe | **−1.86** |
| n_trials (pre-registered) | 5 |

Residualization *does* what it should — it lifts Sharpe from −0.22 (raw) to −0.16 (residual), a
**+0.056 increment**, i.e. purging return+size peels off contaminating information. But it **does not
cross zero**: the residual signal is still net negative, so there is no long-only edge to trade.

## Why — no harvestable alpha, and what we hold is beta

1. **0.98 correlation with the market.** The long-only factor portfolio is, to two decimals, the
   market. Whatever ranking margin flow imposes, the resulting book is a **beta bet**, not a
   cross-sectional alpha — it cannot diversify anything.
2. **Negative and unstable.** OOS Sharpe is −0.16, the worst fold is −0.58, 2× cost pushes it to
   −0.34, and 2022 is −1.21. Parameter dispersion of 1.09 across lookbacks says the (already negative)
   result is not even stable — there is no hidden sweet spot to rescue.
3. **The real finding is a sign, not a strategy.** Residual rank-IC is **−0.012** (IC-IR −2.2):
   margin *inflow* mildly predicts *underperformance*. Economically clean — **high margin-balance
   growth = retail leverage crowding into a name, and crowded leveraged longs subsequently lag**
   (deleveraging / eventual forced unwind pressure). But the effect is tiny and, built as a
   directional long-only factor, is simply negative rather than a usable short signal.

**Economic reading:** margin-financing flow on A-shares is a **sentiment gauge, not an alpha source**.
It is weakly *contrarian* (crowded-leverage → underperformance), but the magnitude is small, the sign
is wrong for a long book, and the book it produces is 0.98 beta.

## When it would be worth revisiting

- **As an explicit contrarian / crowding signal.** The one real finding is the negative IC. Re-test
  margin-flow *reversed* (short the fastest margin-balance growers) — but only inside a market-neutral,
  size/beta-neutralized construction where the 0.98 beta is netted out. The open question is whether,
  **after neutralization, the −0.012 IC is separable from the beta it currently rides on** — if it
  collapses under neutralization (like the insider Form-4 long arm did), there is nothing there.
- **Interaction, not level.** Margin-flow *acceleration* conditioned on a crowding/valuation regime
  (crowded leverage into already-expensive names) is a different, untested formulation.
- **Do not** re-quote the "+0.056 residual increment" as a strategy result — it is an increment from
  −0.22 to −0.16, i.e. *less negative*, still a documented non-result. A signal that residualizes
  toward zero but never crosses it is not tradeable.
