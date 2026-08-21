# REJECTED — VIX as the *asset*: predict the index, trade the ETF (VIXY) with macro / vol-surface features

**Date:** 2026-08-20   **Family:** `vix_etn_timing` (new; first time the repo trades the VIX complex
instead of using VIX to time SPX)
**Script:** `research/vix_predictability_e2e.py` (deterministic; re-run hash-identical)
**Data:** committed macro store `market_data/macro` (VIX / VIX9D / VIX3M / VIX6M / VVIX / SPX / HYG /
LQD / UST10Y / UST3M / DXY) + VIXY daily close via yfinance (opt-in vendor, 2011-01-04 → 2026-08-20,
4187 days). No options chain, no futures curve — the cheapest VIX trade the repo can express today.
**Verdict:** REJECT, 14/14 (7 rules × 2 cost tiers) fail `deflated_sharpe` with honest `n_trials=7`.

## The one-line finding

**The VIX index is highly predictable; the thing you can actually hold is not.** Our features explain
13% of the 21-day forward change in the VIX *index* out of sample (rank IC 0.43, hit 65%) — and
**≤ 0% of VIXY** (OOS R² −0.017, IC 0.03, hit 53%). The whole forecast is already priced into the
futures term structure: what looks like "VIX will mean-revert down from 30" is exactly the roll
yield VIXY pays you every day anyway; what looks like "VIX will drift up from 12" is the contango
you bleed holding it. Predicting the index adds **nothing** beyond the unconditional carry.

## A. Predictability — index vs tradable proxy

Expanding-window ridge (all 14 features, monthly refit, embargo = horizon), scored 2016-01 → 2026-08
(2801 OOS days; 2011-2015 warm-up):

| target | OOS R² (all) | OOS R² (mean-rev only) | OOS R² (term-struct only) | OOS rank IC | hit |
|---|---|---|---|---|---|
| VIX index fwd 1d  | +0.017 | +0.010 | +0.019 | 0.19 | 0.525 |
| **VIXY fwd 1d**   | −0.000 | −0.001 | −0.000 | 0.02 | 0.501 |
| VIX index fwd 5d  | +0.059 | +0.047 | +0.070 | 0.32 | 0.604 |
| **VIXY fwd 5d**   | −0.009 | −0.005 | −0.003 | 0.03 | 0.545 |
| VIX index fwd 21d | **+0.134** | +0.097 | **+0.145** | **0.43** | 0.648 |
| **VIXY fwd 21d**  | **−0.017** | −0.006 | −0.003 | 0.03 | 0.531 |

Full-sample Spearman IC, feature @ t vs forward log change (2011-2026):

| feature | VIX 21d | VIXY 21d | reading |
|---|---|---|---|
| `ts_3m` (VIX3M/VIX − 1, contango) | **+0.45** | +0.12 | contango ⇒ index drifts *up* toward the curve (not tradable: that drift *is* the roll) |
| `ts_6m3m` | +0.41 | +0.14 | same, back of the curve |
| `spx_dd252` (SPX drawdown) | +0.42 | **+0.23** | the only feature with any ETF signal: deep SPX drawdown → long vol still pays (crisis persistence) |
| `vix_z252` (log-VIX z-score) | −0.40 | −0.11 | mean reversion of the *index* |
| `vvix_ratio` (VVIX/VIX) | +0.37 | +0.21 | vol-of-vol rich vs vol → vol rises |
| `ts_9d` (VIX9D/VIX − 1) | −0.33 | −0.11 | inverted short end → index falls |
| `etf_mom21` | −0.34 | −0.11 | — |
| `spx_mom21` | +0.32 | +0.16 | — |
| `vrp` (implied − realized var) | −0.16 | −0.09 | weak |
| `credit_21` (HYG/LQD) | +0.09 | −0.00 | nothing |
| `ust_slope`, `dxy_mom21` | ≈0 | ≈0 | macro rates/FX: **nothing** |

Index-IC 0.3–0.45 collapsing to ETF-IC 0.1–0.2 is the same pattern on every line: the futures
curve already embeds the forecast. Macro (rates, dollar, credit) has **zero** incremental content.

## B. Tradability — seven rules on VIXY through `run_experiment`

Weights ∈ {−1, 0, +1} on VIXY, engine-lagged one bar, 5-fold purged CV (2094 scored days),
`n_trials = 7`, one-way cost 10 bps / 25 bps. Short VIXY = daily-rebalanced −1× (pre-2018 SVXY);
borrow fee (~1-3%/yr on VIXY) **not** charged — add it and every number below gets worse.

| rule | Sharpe @10 | Sharpe @25 | MaxDD | ann ret | COVID-2020 | 2022 | verdict |
|---|---|---|---|---|---|---|---|
| `short_always` (naive carry) | 0.48 | 0.48 | **−89%** | +34% | **−77%** | −15% | REJECT |
| `contango_short` (short iff VIX3M > VIX) | **0.57** | 0.54 | −61% | +34% | −8% | −22% | REJECT |
| `contango_ls` (short contango / long backwardation) | 0.48 | 0.43 | −77% | +35% | +108% | −31% | REJECT |
| `vrp_short` (short iff VRP > 0) | 0.47 | 0.45 | −78% | +31% | −67% | −18% | REJECT (+beta-dominated) |
| `vix_z_ls` (long spike z>1.5 / short calm z<0.5) | 0.12 | 0.06 | −85% | +8% | +113% | −52% | REJECT |
| `composite4` (4-vote calm/stress) | −0.02 | −0.23 | −87% | −1% | +149% | −42% | REJECT |
| `ridge_fwd5` (sign of the part-A 5d forecast) | 0.16 | 0.10 | −91% | +12% | −77% | −19% | REJECT (+beta-dominated, crowding) |

What the table says:

1. **All the Sharpe is the carry.** Every rule that earns anything earns ≈ +34%/yr at Sharpe ≈ 0.5 —
   the same as unconditionally shorting. Conditioning (contango, VRP) redistributes *when* the
   −60…−90% drawdown happens; it never removes it and never raises the Sharpe past the mid-0.5s.
   The deployment bar is net Sharpe 0.46 (project_research_campaign_2026_07) — these sit on it,
   with a drawdown profile no propshop book survives.
2. **The forecast model is worse than the naive carry** (0.16 vs 0.48): the index predictability
   in part A is *negatively* useful once you act on it through the ETF — it flips you long into
   calm tape (index "should" rise from 12) where the roll bleeds you.
3. **Long-vol rules "win" COVID (+108…+149%) and lose the other fourteen years.** The ETF is a
   lottery ticket with a −30%/yr premium; timing the ticket with 14 features does not pay for it.
4. Cost tier barely matters (10 → 25 bps moves Sharpe 0.03–0.05): these are slow rules; the loss
   is structural, not frictional.

## Why this closes the question (and what would reopen it)

* This is *not* "we lack data": index, full term structure (9D/1M/3M/6M), VVIX, credit, rates,
  dollar, 15.6 years of the tradable instrument were all present and the OOS machinery is the
  repo's standard. The finding is the textbook one (Johnson 2017 "Risk premia and the VIX term
  structure"; Simon & Campasano 2014): the information is in the curve and the curve is the
  price.
* Consistent with the repo's prior line: `vrp_timing` / `vrp_term_structure` PASS at ~0.8 only
  because the *underlying* is SPX (93% corr with buy-and-hold — it's equity beta with a crisis
  cut-out), and `cn_vrp_overlay` REJECT for the same reason in CN.
* **What would reopen it:** a *different instrument*, not a different signal —
  (a) VIX futures calendar spreads / VIX3M-vs-VIX1M relative value (curve-shape trade, hedged
  carry, needs CBOE VX contract history, free from cdn.cboe.com per-contract CSVs but not stitched
  here); (b) SPX options variance harvest with delta hedge (the sell-vol pod direction — needs OPRA
  data the repo does not have, see `reference_ibkr_data_capabilities`). Neither is "predict VIX".
* The one feature with residual ETF content, `spx_dd252` (+0.23 IC at 21d on VIXY), is crisis
  persistence — worth a look only as a *tail-hedge sizing* input for an existing equity book, not as
  a standalone trade.

## Reproduce

```bash
uv run python research/vix_predictability_e2e.py \
  --cache research/data_cache/vix_etn --ledger research/ledger --out research/logs/vix_predictability
```
(first run downloads VIXY via yfinance; ledger/out dirs are gitignored.)
