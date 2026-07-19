# REJECTED — CN shareholder-count change (股东户数) as a chip-concentration alpha

**Date:** 2026-07-18   **Ticket:** qs-h4s (stack = alpha, cn.stock long-only)
**Script:** `research/pods/podG_shareholder_count/eval.py` (+ `results.json`); pod runner in alpha-fleet batch 3.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II). The change in a stock's registered
shareholder count carries **no tradeable cross-sectional alpha** — the signal is essentially zero, and
what little the long book returns is beta.

## What we tried

Listed A-share companies periodically disclose their **number of registered shareholders**
(股东户数, `share_holders`). The economic read is **chip dispersion**: many holders = chips widely
spread (retail-crowded); few holders = chips **concentrated** in fewer (presumably stronger / informed)
hands. The classic A-share retail belief is that **chip concentration precedes a rally** — when the
shareholder count *falls*, the float is being accumulated, and the stock subsequently outperforms.

We built a cross-sectional factor from the **quarter-over-quarter Δlog(shareholder count)** (lagged to
the disclosure `pub_date`, strictly PIT), signed so that **falling count (concentration) bets on future
positive returns**, then **residualized** it against recent returns and size to strip the mechanical
"count follows price / big names have more holders" contamination and isolate any incremental signal.

- **Universe / span:** cn.stock, 2005–2026. Long-only, lot-respecting (A-share 100-share lots),
  causally gated (all shareholder-count inputs lagged to `pub_date`).
- **Sample:** **364,253 disclosure events**, **3,555 names**.
- **Cost:** 21 bps per side (cn cost_profile, stamp duty on sells). n_trials = 6 (pre-registered).

## Result — zero signal, residualization lifts it a hair but not across zero, pure beta

| metric (shareholder-count factor, cn long-only) | value |
|---|---|
| 5-fold OOS Sharpe — **residualized arm** | **0.04** (≈ zero) |
| 5-fold OOS Sharpe — raw arm | **−0.01** |
| residual minus raw increment | **+0.055** |
| 5-fold OOS folds | **[−0.48, −0.20, 0.24, −0.15, 0.77]** |
| worst fold Sharpe | **−0.48** |
| correlation vs market (corr_vs_beta) | **0.98** |
| Sharpe @ 2× cost | **−0.02** |
| 2022 bear-market Sharpe | **−0.87** |
| parameter dispersion (across lookbacks) | **0.39** (unstable) |
| n_trials (pre-registered) | 6 |

Residualization does what it should — it lifts Sharpe from −0.01 (raw) to 0.04 (residual), a **+0.055
increment**, i.e. purging return+size peels off a sliver of off-price information. But the result sits
**on top of zero**: 0.04 OOS is statistical noise, 2× cost pushes it to −0.02, and the fold spread
[−0.48, −0.20, 0.24, −0.15, 0.77] straddles zero with a −0.48 worst fold.

## Why — no harvestable signal, and the book is beta

1. **The chip-concentration signal is ≈ zero.** OOS 0.04 is indistinguishable from nothing; it does
   not survive doubling the cost (−0.02). Whatever information the shareholder count carries about
   accumulation is either too slow, too noisy, or already in price by disclosure.
2. **0.98 correlation with the market.** The long-only factor portfolio is, to two decimals, the
   market — a **beta bet**, not a cross-sectional alpha. It cannot diversify anything.
3. **Residualization confirms the diagnosis without rescuing it.** The +0.055 residual-over-raw
   increment says there *is* a faint scrap of off-price information under the return/size contamination
   — but it is a lift from −0.01 to 0.04, i.e. *from just-below to just-above zero*, not across a
   tradeable threshold. 2022 is −0.87 and parameter dispersion of 0.39 says even this near-zero result
   is not stable.

**Economic reading:** registered-shareholder-count change on A-shares is, at best, an extremely faint
chip-dispersion gauge — **not an alpha source**. Built as a directional long-only factor it is
indistinguishable from holding the market (0.98 beta), and the residual scrap it contains never clears
zero net of cost.

## When it would be worth revisiting

- **Only under beta/size neutralization, and only if the residual scrap is separable.** The one real
  observation is the +0.055 residual increment. Re-test inside a market-neutral, size/beta-neutralized
  construction and ask whether that scrap survives once the 0.98 beta is netted out. Given it barely
  crosses zero *before* neutralization, the prior is that it collapses — but that is the only clean
  test left.
- **Interaction, not level.** Shareholder-count *acceleration* conditioned on a valuation / float
  regime (concentration into already-cheap small floats) is a different, untested formulation.
- **Do not** re-quote the "+0.055 residual increment" as a strategy result — it is a lift from −0.01 to
  0.04, i.e. from below to just above zero, still a documented non-result. A signal that residualizes
  to zero is not tradeable.

## See also

- Idea walkthrough (中文): `docs/ideas/cn-shareholder-count.md`.
- Batch report: `research/pods/BATCH_REPORT.md` (batch 3 section).
- Nearest neighbours in the CN alt-data death map: `research/rejected/earnings_preannouncement.md`
  (the batch-3 weak lead), `research/rejected/margin_flow.md`.
