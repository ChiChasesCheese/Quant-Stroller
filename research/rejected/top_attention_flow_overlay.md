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
