# REJECTED (weak-lead) — CN earnings-preannouncement (业绩预告) drift as a long-only alpha

**Date:** 2026-07-18   **Ticket:** qs-1f9 (stack = alpha, cn.stock long-only)
**Script:** `research/pods/podF_preannounce_drift/eval.py` (+ `results.json`); pod runner in alpha-fleet batch 3.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II) — but a **weak lead / the closest
near-miss of all 7 batch-2+3 pods, and the only one with a positive Sharpe that survives 2× cost.**
Preannouncement drift carries a *weak but real* positive long-only edge; it fails the gate on
magnitude, one catastrophic fold, and beta contamination — not on sign. This is a documented
non-acceptance with a specific, testable retry path, not a dead end.

## What we tried

Chinese listed companies are required to issue an **earnings preannouncement (业绩预告)** *before*
the formal report when results swing sharply — 大幅上升 / 大幅下降 / 扭亏 (turnaround) — and the
notice carries a **net-profit YoY range** (e.g. "+50% to +80%"). We take the **midpoint of that
profit_ratio range as the earnings surprise**, and bet on **post-announcement drift**: enter *after*
the preannouncement **publication date (`pub_date`, not the fiscal `end_date`)** and hold for the
drift. This is the one untested CN slow-information door flagged in the death map (analyst-expectation
/ finer-grained events) — a genuine forward-looking surprise, not a stale yoy proxy.

- **Universe / span:** cn.stock, 2014–2026 (preannouncement coverage starts ~2014). Long-only,
  lot-respecting (A-share 100-share lots), strictly PIT (all signal inputs lagged to `pub_date`).
- **Sample:** **44,408 preannouncement events**, **2,781 names**.
- **Cost:** 21 bps per side (cn cost_profile, stamp duty on sells). n_trials = 5 (pre-registered).

## Result — weak positive edge, cost-robust, but fails magnitude / worst-fold / beta

| metric (preannouncement-drift factor, cn long-only) | value |
|---|---|
| 5-fold OOS Sharpe | **0.28** |
| Sharpe @ 2× cost | **0.126** (>0 — **survives doubled cost**) |
| 70/30 train-test split Sharpe | **0.41** |
| 5-fold OOS folds | **[0.19, −0.08, −1.25, 0.62, 1.52]** |
| worst fold Sharpe | **−1.25** |
| correlation vs equal-weight basket | **0.85** |
| 2022 bear-market Sharpe | **−0.21** |
| parameter-stable | **False** |
| n_trials (pre-registered) | 5 |

The signal is **positive and cost-robust**: 0.28 OOS, still **+0.126 at 2× cost** and **+0.41** on the
70/30 split. That is the distinguishing fact — across batch-2 and batch-3, every other CN alt-data pod
(margin flow −0.16, dragon-tiger −2.20, shareholder count 0.04, VRP −0.29, index-recon 0.065) either
went negative or died at ≈0 under cost. Preannouncement drift is the **only pod that stays positive
after doubling the cost**.

## Why it still fails the gate

1. **Magnitude — 0.28 ≪ 1.0.** OOS Sharpe is a fraction of the (I-1) acceptance floor. A real but
   small edge is not a tradeable pod on its own.
2. **One catastrophic fold — −1.25.** Fold 3 (roughly 2018) is a −1.25 disaster that drags the mean
   down; the fold spread [0.19, −0.08, **−1.25**, 0.62, 1.52] is far too wide, and
   `parameter-stable = False` says there is no stable sweet spot to lean on.
3. **0.85 correlation with the equal-weight basket = mostly beta.** Much of the return is the market
   the long book carries, not surprise-specific alpha. The genuine drift signal is riding on beta and
   has not been shown to survive its removal.
4. **2022 bear −0.21.** Negative in the one regime a defensible edge would most want to hold up.

## When it would be worth revisiting — the retry path (this is a lead)

This is the pod to come back to. The edge is real and cost-robust; the failures are addressable by
**construction**, not by re-drawing windows. In priority order:

- **Beta-neutralize.** The 0.85 basket correlation is the biggest leak. Re-run inside a size/beta-
  neutralized construction and ask whether the drift edge **survives once beta is netted out** — the
  open question is whether the surprise signal is separable from the beta it currently rides on (if it
  collapses under neutralization, like the margin-flow and Form-4 arms did, there is nothing there).
- **Narrower universe.** Restrict to more liquid / larger names to cut the fold-3 tail risk and the
  transaction drag, at the cost of sample.
- **Only the extreme-surprise quantile.** Trade only the **top surprise decile** (largest 大幅上升 /
  扭亮 midpoints) rather than the full cross-section — concentrate on where the drift signal is
  strongest, where a preannouncement is genuinely news.
- **Control the fold-3 (~2018) catastrophe.** Diagnose what blew up that fold (2018 A-share drawdown /
  small-cap crash interaction) and gate it out or size against it.

**Do not** re-quote the **+0.126 @ 2× cost** as a PASS — it is a weak positive that fails the gate on
magnitude, worst-fold, and beta. But **do not bury it either**: of all the batch-2+3 CN alt-data
attempts it is the single cost-robust positive Sharpe, and the one with a concrete, un-cherry-picked
reason to run again under a neutralized / concentrated construction.

## See also

- Idea walkthrough (中文): `docs/ideas/cn-earnings-preannouncement.md`.
- Batch report: `research/pods/BATCH_REPORT.md` (batch 3 section).
- Nearest neighbours in the CN alt-data death map: `research/rejected/shareholder_count.md`,
  `research/rejected/margin_flow.md`.
