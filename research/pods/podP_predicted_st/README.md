# Pod P — predicted-ST exclusion filter on the zz1000 microcap sleeve (qs-2ytu.3)

**One line**: since the 2020 (and 2024) delisting-rule rewrites, whether an A-share name will be put
under 退市风险警示 (*ST) at its annual report is largely *mechanical* — a loss plus revenue under a
threshold, or negative net assets — and the inputs are public by 1 February (Q3 report + the
January 业绩预告). Institutions holding such names are forced sellers at designation. So: on the
**existing** zz1000 microcap sleeve, drop names predicted to be ST from 2/1 to 4/30 and ask whether
the filtered book's Sharpe beats the unfiltered sleeve's by more than noise.

This file is the **pre-registration**. It was committed before `eval.py` touched fornax data
(see git history); nothing below is changed after the run without being charged and flagged.

## Mechanism — who pays you

1. **Rule mechanics.** ST designation follows the annual report (deadline 4/30). The financial
   triggers are arithmetic on numbers that are mostly public by 1 Feb:
   * FY ≤ 2019 (windows 2018–2020): two consecutive annual net losses; or negative year-end net assets.
   * FY ≥ 2020 (windows 2021+, 2020 rule): net loss (扣非前后孰低) **and** revenue < 1亿; or
     negative net assets.
   * FY ≥ 2025 (window 2026, 2024 rule; first applicable year as I understand the transition):
     main board revenue threshold raised to **3亿**; ChiNext / STAR stay at 1亿.
2. **Forced sellers.** Many institutional mandates prohibit holding ST/*ST names; CSI index
   methodology drops them at the next review. Designation also halves the daily limit to ±5%, so
   exits after the event come through a sequence of limit-down days.
3. **Who loses.** Holders who do not do the arithmetic (passive/retail microcap holders, and a
   naive quant sleeve such as ours) carry the name into designation and absorb the forced selling.
   The filter's claim is *avoidance*, not alpha: it can only remove names, never add a bet.

Why it might not work: the arithmetic is public, so the price may already reflect it by 1 Feb
(the market has had the Q3 report since October); the zz1000 sleeve may hold very few such names
(CSI1000 constituents are larger and better than the ST pool, and the sleeve's score may already
avoid distress); and the number of Feb–Apr windows the frozen score covers is small (2018–2026 ⇒ 9).

## The sleeve (control) — not re-mined

The frozen zz1000 microcap sleeve exactly as `research/zz1000_futures_hedge_e2e.py::stock_leg`
and `research/paper_track_zz1000.py` build it: `research/data_cache/cn_zoo_score_zz1000.parquet`
(fornax), PIT zz1000 membership, top `FRAC=0.1` by score, equal weight × `GROSS=0.95`, rebalanced
every `HOLD=21` sessions on a fixed modulo grid. Ledger family **`cn_zz1000_futures_hedge`**
(5 rows, max effective trials **10**) is that sleeve's family — its `long_only` row is this book.

Construction applied **identically to both arms**:
* weights floored to whole **100-share lots** on each rebalance day at a **$0.5M** book
  (3.6M CNY at 7.2), using that day's raw (unadjusted) close — the propshop lot constraint;
* `construct=limit_aware_construct("cn.stock")` (podI): MarketStructure enforcement plus jqdata's own
  `high_limit`/`low_limit` freeze (no fill at a limit — matters for ±5% ST names);
* `cost_scenario="central"` (cn.stock measured central single-side cost), `market="cn.stock"`.

## The single filter arm (pre-registered)

`predST_filter`: for each year Y, compute the predicted set `P_Y` **once**, from filings with
`pubDate/pub_date < Y-02-01` only:

* `neg_equity`: latest balance sheet (statDate ≥ (Y-1)-09-30, i.e. the Q3 report) has
  `equities_parent_company_owners < 0`;
* `forecast_loss`: a 四季度预告 for FY Y-1 published before 2/1 with `profit_max < 0` or `type` in
  {业绩预亏, 预计减亏, 大幅减亏};
* `low_revenue`: Q1+Q2+Q3 single-quarter `operating_revenue` of FY Y-1 × 4/3 < threshold
  (1亿; 3亿 for main-board names when FY ≥ 2025);
* `prior_loss`: FY Y-2 annual net profit (sum of four single quarters, all published by 4/30 Y-1) < 0.

`P_Y = neg_equity ∪ (forecast_loss ∩ low_revenue)` for FY ≥ 2020, and
`P_Y = neg_equity ∪ (forecast_loss ∩ prior_loss)` for FY ≤ 2019.

Filter: on every session in [first session ≥ Y-02-01, last session ≤ Y-04-30], names in `P_Y`
are removed from the score before ranking (so a rebalance inside the window picks the next-ranked
name instead), and any `P_Y` name still held from a pre-window rebalance is **sold to cash** on the
first window session (proceeds sit in cash until the next scheduled rebalance — no renormalising,
so no new bet is introduced). Outside the window the filter is off.

**Actual ST designations are labels only** (`is_st` axis): used to score the predictor
(precision / recall), never as an input to `P_Y` or to the weights.

## Trial accounting

Inherited: `cn_zz1000_futures_hedge` max effective trials = **10** (ledger snapshot, read-only).
New this pod: **1** (the `predST_filter` arm). Cumulative charge passed to every
`run_experiment` call: **n_trials = 11**, `use_ledger_trials=False` (podL's pattern — the explicit
count already embeds the family history). Re-evaluations that add **no** trials: the unfiltered
sleeve reproduction (it is the family's existing `long_only` config), the overlay-stack rerun of
the same filtered book against the unfiltered benchmark, and both 2× cost reruns.
Reference: `breakeven_sharpe(12, 10y) = 1.047` — the sleeve alone does not clear it, so the
verdict is on the **difference**, not the level.

## Pass criteria (all must hold, else REJECT)

Primary statistic: `ΔSR = SR(filtered OOS) − SR(unfiltered OOS)`, both from `run_experiment`
(5 purged folds, central cost, same dates).

* **P1 — beats noise.** `ΔSR > 0` and the 95% paired circular-block-bootstrap CI of `ΔSR`
  (block 63 sessions, 5000 resamples, seed 20261012) has lower bound > 0.
* **P2 — harness overlay gate.** The filtered book rerun as `stack="overlay"` with
  `benchmark=<unfiltered OOS>` at `n_trials=11`: `overlay_net_gain` gate severity `ok`
  (ΔSharpe ≥ 0 **and** the excess stream survives the 11-trial DSR haircut).
* **P3 — not one lucky fold.** `ΔSR ≥ 0` in ≥ 4 of 5 folds.
* **P4 — cost.** `ΔSR` at 2× central cost > 0.
* **P5 — the mechanism is real.** Predictor precision for *new* ST designations (labels: ST at
  any session 2/1–5/31 Y, not ST the session before 2/1) among zz1000 members ≥ **0.5**, and the
  predicted zz1000 names' mean 2/1→4/30 return is below the zz1000 equal-weight mean.

Reported regardless (not criteria): the filtered arm's own alpha-stack gates at n=11, per-fold ΔSR
and worst fold, per-window (per-year) Δreturn, pre-2021 vs 2021+ (old vs new rule) split, number of
names actually removed from the book per year, and universe-wide precision / recall.

Death causes named in advance: *no exposure* (the sleeve almost never holds predicted names →
ΔSR ≈ 0 by construction); *priced in* (predicted names do not underperform after 2/1);
*noise* (ΔSR > 0 but CI straddles 0 with 9 windows).

## Run

```bash
# local offline smoke (synthetic panel with an embedded ST crash — a positive control)
uv run python research/pods/podP_predicted_st/eval.py --synthetic

# fornax (data lives there; score cache symlinked into the run worktree's research/data_cache)
FORNAX_DIR=workspace/zc/pods-run-podP_predicted_st scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podP_predicted_st scripts/pod_fleet.sh run podP_predicted_st
```

## Result (post-run, 2026-10-12 — appended; nothing above was changed)

**REJECT** — P1–P5 all fail. `results_zz1000.json` (fornax run @ f3eaafb7). ΔSR −0.0001 (95% CI
[−0.0064, +0.0048]), 2× cost ΔSR −0.0003, folds ≥ 0: 3/5 (worst fold 2023, −0.0073), overlay gate
`fail`. The harness's expanding walk-forward puts OOS at 2022-04→2026-07 (5 windows, all 2020-rule);
13 of the 17 book names the filter removes fall in the 2018–2021 training span. Predictor precision
on zz1000 0.45 (< 0.5), recall 0.26; predicted zz1000 names −8.2% vs EW to 4/30 (n=49, t −1.74).
Formal death cause: weak predictor (P5). Economic: no exposure (diff-series TE 0.16%/yr).
