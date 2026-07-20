# REJECTED — 逃顶 attention/flow top-detection states as a de-risk overlay (4 markets)

**Date:** 2026-07-20   **Tickets:** qs-tpx / qs-tp0–tp3 (stack = overlay)
**Spec:** `docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md`
**Scripts:** `research/top_overlay_e2e.py` (rig), `top_issuance_supply_e2e.py`,
`top_news_elasticity_e2e.py`, `top_search_saturation_e2e.py`,
`top_funding_saturation_e2e.py`, `top_cn_issuance_e2e.py` (fornax).
**Verdict:** REJECT on every axis that could be graded, in every market. The rig
(`qs-tp0`) and the three data pipelines stay — they are what made the rejection cheap.

## What we tried

The source idea (小红书 @bitpanda88) is a checklist of five *non-technical, non-fundamental*
bull-top signals. In this repo's language they are one family — **attention / flow / supply
saturation** — and the honest question is never "do they print money" but: *treated as a
de-risk overlay on a committed book, does a top-state cut drawdown net of full costs and
**beat the naive baselines**?*

Committed book in every run: **12-1 cross-sectional momentum, long-only equal-weight
top-quartile**. Every state is a `(dates,)` scalar in [0,1] emitted contemporaneous;
`TopOverlay` applies the one-bar lag, so a top called at *t* can only act at *t+1*. Graded
through `run_experiment(stack="overlay", benchmark=<naked book>)` → the overlay net-gain
gate (ΔSharpe / ΔMaxDD vs the naked book), full `cost_profile`, per-market annualization.

| Signal | Market | Axis / data | Sample |
| --- | --- | --- | --- |
| #4 IPO 吸血 | us.stock | EDGAR form.idx S-1/424B4, 103,250 filings 1994→2026 | 2004→2026 |
| #5 利好不涨 | us.stock | EODHD news sentiment, 501 codes (fornax lake) | 2015→2026 |
| #3 搜索饱和 | us.stock | Google Trends as-of snapshot store | **0 clean days** |
| #2 情绪见顶 (crypto analog) | crypto.spot | Binance perp funding, 28 symbols | 2020→2026 |
| #4 analog | cn.stock | 4,164 A-share listing days from jqdata | 2005→2026 |

> **Correction (2026-07-20, post-forensics).** The "sample" column above is the *panel*
> span, not the graded one. `purged_embargo_split` tiles its test folds over the **back
> half** of the series by design (`splits.py:32`, `test_starts = linspace(n//2, n, …)`), so
> for the 2004→2026 US panel the OOS returns run **2015-03 → 2026 only** — which is why
> every stress table above reads `gfc_2008: n/a`. **The largest top in the sample was never
> graded.** The verdicts below are honest for 2015→2026 (COVID + 2022); see the GFC re-grade
> below for what happens when the window is moved.

## Result — every gradeable state REJECTs, most fail to move drawdown at all

ΔSharpe / ΔMaxDD are vs the **naked** book on the same folds. `derisk_1` = flatten fully
when the state reads 1.

| run | variant | verdict | Sharpe | ΔSharpe | ΔMaxDD |
| --- | --- | --- | --- | --- | --- |
| us issuance | derisk_0.5 | REJECT | +0.65 | −0.05 | **+0.0%** |
| us issuance | derisk_1 | REJECT | +0.58 | −0.12 | **+0.0%** |
| us issuance | guard_nearhigh | REJECT | +0.66 | −0.04 | +4.2% |
| us news-elasticity | derisk_0.5 | REJECT | +0.65 | −0.06 | +0.1% |
| us news-elasticity | derisk_1 | REJECT | +0.58 | −0.12 | +0.2% |
| us news-elasticity | guard_breadth | REJECT | +0.55 | −0.15 | +11.4% |
| crypto funding | derisk_0.5 | REJECT | +0.05 | −0.02 | +1.4% |
| crypto funding | derisk_1 | REJECT | +0.03 | −0.04 | +1.4% |
| cn listings | derisk_0.5 | REJECT | +0.42 | −0.01 | **−1.3%** |
| cn listings | derisk_1 | REJECT | +0.40 | −0.03 | **−2.6%** |

The naive baselines, graded identically, are the control: `base_ma200` +15.6% ΔMaxDD (us),
+30.4% (crypto); `base_voltarget` +18.1% (us), +54.7% (crypto), and it is the only construct
that PASSes in crypto and cn. **The cheap, boring baselines cut drawdown; the attention/flow
states do not.**

## Why — three distinct failure modes, worth keeping

1. **The states fire in the wrong place, not too late.** US issuance intensity reads hot on
   22% of days and moves max-drawdown by **0.0%** — the supply blitzes cluster where the book
   was not going to lose anyway. The CN version is worse than useless: ΔMaxDD is *negative*
   (−1.3%/−2.6%), i.e. de-risking on the A-share listing wave made the drawdown **deeper**.
   New-issue floods happen in bull markets and keep happening into the recovery.
2. **The "market is high" confound is real and the guard caught it.** `guard_nearhigh`
   (stand down within 2% of the 12-month high) scores *better* than the issuance state in
   both US (+0.66 vs +0.65) and CN (+0.49, the only PASS there). Issuance clusters because
   the market is high — the state adds nothing over distance-from-high.
3. **Aggregation did not save sentiment.** qs-byn rejected single-name sentiment timing;
   this run built the honest aggregate version (cross-sectional news→next-day-return
   elasticity, z-scored) and it still REJECTs — and loses to a plain %-above-MA200 breadth
   baseline on drawdown (+0.1% vs +11.4%). Sentiment stays a weak cross-sectional
   diversifier, not a timer, aggregated or not.

## Forensics — what the states actually do (`research/top_state_diagnosis.py`)

Three measurements per state on the raw series, no fitting. **lift** = share of the book's
worst-decile drawdown days the state covers, over its unconditional on-rate (1.0 = no better
than random). **med_lag** = trading days from each major peak (>15% fall) to the nearest
activation; negative = fired before the top. **fwd63** = mean forward 63-day book return on
state-on vs state-off days.

| state | on% | lift | med_lag | fwd63 on / off |
| --- | --- | --- | --- | --- |
| issuance_supply (us) | 22% | **0.96** | 0 | +1.58% / +3.49% |
| news_elasticity (us) | 12% | **0.04** | **+84** | +5.69% / +2.73% |
| funding_saturation (crypto) | 7% | **0.00** | 0 | +18.52% / +6.34% |
| base_ma200 (us) | 19% | 2.45 | +8 | +2.52% / +3.19% |
| base_ddguard (us) | 9% | **7.30** | +34 | +3.15% / +3.06% |

This is the mechanism behind the ΔMaxDD≈0 rows, and it is three different diseases:

1. **Issuance fires on days that are statistically indistinguishable from random** with
   respect to the book's pain (lift 0.96). It *does* carry forward-return information —
   on-days earn less than half the off-days over 63 days — but that information does not
   live in the drawdown days, so an instrument that only cuts exposure cannot monetize it.
2. **News elasticity is not a top signal at all — it is a mid-bear coincident indicator.**
   lift 0.04 (it is essentially *absent* from the worst days) and it fires a median **84
   trading days after** the peak, by which time forward returns are *above* average. The
   z-against-trailing-window construction guarantees this: "elasticity has collapsed" is only
   detectable once the collapse is established.
3. **Crypto funding saturation is sign-inverted for this purpose.** Hot funding precedes
   *higher* forward returns (+18.5% vs +6.3% over 63d) — it is a trend-confirmation /
   crowded-momentum gauge, and shorting it is the funding-carry trade already on the ledger,
   not a top detector.

By contrast the naive baselines score lift 2.45 / 7.30 — but that is mechanical, not
insight: they are computed *from the price path*, so they overlap drawdown days by
construction. That is exactly why they are the right bar to clear and exactly why an
exogenous attention gauge struggles to clear it.

### The GFC re-grade (diagnostic, not a verdict)

Re-running the issuance state on a 2004→2012 sub-panel puts the OOS half at 2008-07, so the
GFC finally lands inside the graded window. There the state *does* cut drawdown — derisk_1
ΔSharpe +0.06, **ΔMaxDD +3.8%** — but `base_ma200` cuts it **+21.4%** and `base_voltarget`
**+29.9%** on the same folds. The ordering is unchanged. **Caveat that makes this a
diagnostic only:** in that short window *every* variant, including the raw baselines, fails
`truncation_invariance` — the sub-sample is too short for the causality gate to certify, so
no verdict is claimed and no row was written to `research/ledger`.

### Why the mean/median split matters most

Sorting forward book returns by market-level issuance-z: the **mean** is monotone
(Q1 +9.70% → Q5 +3.59% over 126 days, Spearman −0.130) but the **median is not**
(Q5 +8.45% > Q3 +4.39%). High-issuance days typically resolve fine and occasionally resolve
terribly. A linear de-risk overlay pays the median away on every on-day to dodge a tail that
shows up in a handful of episodes — a losing trade in Sharpe terms by construction. The
right instruments for a mean-but-not-median effect are convexity (tail hedging) or the
cross-section, **not** proportional exposure scaling.

Note also that |Spearman| grows with horizon (0.050 @21d → 0.083 @63d → 0.130 @126d): the
supply effect is slow, and the overlay was acting on a 21-day book.

### The issuance axis is a TAIL predictor, not a return predictor

Following the mean/median split to its conclusion — sorting *forward tail* statistics by the
same market-level issuance-z (full sample, descriptive):

| issuance-z quintile | worst day ahead (126d) | worst drawdown ahead (126d) | **5th pct of fwd 126d return** |
| --- | --- | --- | --- |
| Q1 (supply cold) | −3.81% | −9.79% | −1.92% |
| Q3 | −2.80% | −8.33% | −2.92% |
| **Q5 (supply hot)** | **−3.90%** | **−13.05%** | **−34.94%** |

Spearman(z, worst-drawdown-ahead) = **−0.185** @63d, **−0.155** @126d. The left tail of the
forward return distribution is an order of magnitude worse after hot issuance (−34.9% vs
−2.9% at the 5th percentile) while the median is unchanged. Q1 is also mildly bad — low
issuance happens *during* crashes — so the relation is U-shaped, but the Q5 tail is
unambiguous on every measure.

**This is why the overlay lost, stated precisely:** the signal carries information about the
*fifth percentile*, and a proportional exposure cut charges that insurance premium against
the *median* every single on-day. The instrument was mismatched to the moment.

*Honesty bounds on this table:* full-sample and descriptive, with heavily overlapping
rolling windows — the effective sample is far smaller than the row count and no p-value
should be read off the Spearman. It is a hypothesis generator for the next experiment, not
a graded result, and it has not been through `run_experiment`.

## Where this points next

1. **Convexity, not exposure** — a tail predictor belongs in tail-hedge sizing or a
   CVaR-aware allocator, not a linear de-risk multiplier. Note the de-risk-overlay slot is
   already occupied by something that works: the VRP overlays on the ledger PASS
   (`e2e_vrp_mh_ewma` Sharpe +1.00, `e2e_vrp_vrpgt0` +0.82). Any new de-risk overlay's real
   bar is VRP, not the naked book.
2. **The cross-section** — the per-firm dilution effect the literature documents was never
   built here (grep confirms: no NSI/dilution/buyback factor anywhere in `src/`). That is the
   follow-up actually taken: `src/quant/alpha/net_share_issuance.py` +
   `research/nsi_dilution_e2e.py`, graded as `stack="alpha"` under the deflated-Sharpe gate.
3. **Do not revive news_elasticity as a top signal.** Its median 84-day lag after the peak is
   structural, not a tuning problem: a z-score against a trailing window cannot detect a
   collapse until the collapse is the trailing norm.

## Data-honesty outcomes (not results, but deliverables)

- **Signal #3 (搜索饱和) is DATA-BLOCKED, not rejected.** Google Trends re-normalizes on
  every pull, so `TrendStore` snapshots as-of and `read_as_of` refuses to serve history it
  never captured — verified: a read at 2020-01-01 returns empty. PIT-clean depth today is
  **0 days**. The e2e runs the state only as a look-ahead-contaminated diagnostic into a
  *quarantined* scratch ledger, never `research/ledger`. Route: forward paper-track;
  schedule `scripts/trends_archive.py` (two baskets registered) and re-grade once as-of
  depth covers a full top episode.
- **Signals #1/#2 (KOL 粉丝 / 社媒情绪) have no PIT-clean history at all** — unchanged from
  the spec, forward-collection only, never backfilled. The crypto funding state above is
  their one *measurable* analog and it also REJECTs.
- **A CN data trap, now documented:** every jqdata per-code parquet carries the full dataset
  calendar with NaN padding before listing, so "first row" is 2005-01-04 for all 5,511 codes.
  The first run silently produced a state ≡ 0. Listing day = **first non-NaN close**, and the
  cohort already trading on day one is left-censored and must be dropped
  (`research/top_cn_issuance_e2e.py:cn_listing_records`).

## What stays

- `src/quant/strategy/top_overlay.py` + `research/top_overlay_e2e.py` — the reusable rig:
  any future `(dates,)` [0,1] state plugs in and gets graded against the same naive trio in
  one call. Proven with an oracle step-state (look-ahead by construction, upper bound only:
  ΔSharpe +0.31, ΔMaxDD +16.0%) — so the rig *can* see a top-timing edge when one exists.
  That the real states land at ΔMaxDD ≈ 0 is a measurement, not a rig failure.
- `src/quant/alpha/top_states/` — three honest states (issuance supply, news elasticity,
  funding saturation), tests-as-spec including PIT-death-line and causality assertions.
- The three data pipelines (`quant.data.issuance` / `trends` / EODHD sentiment) merged
  earlier this week; the EDGAR archive (1994→2026) is now built locally.

**Standing verdict for the family:** attention/flow/supply saturation is not a drawdown tool
for a momentum book in any of the four markets tested. If revisited, the burden is to beat
`base_voltarget` — not the naked book.
