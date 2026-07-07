# REJECTED — Conditional bond-duration sleeve (yield-curve slope timing on TLT + IEF)

**Date:** 2026-07-07   **Script:** `research/bond_slope_e2e.py`   **Module:** `src/quant/alpha/bond_slope.py`
**Verdict:** REJECT on both (I.1) independent alpha and (I.2) true diversifier paths.

## What we tried

The P1 TODO in `research/BACKLOG.md` — "债券 carry / term premium sleeve" — targeted an
entirely new asset class (repo has ~zero fixed-income alpha exposure). Mechanism was
Fama-Bliss / Cochrane-Piazzesi: the ``10y − 3m`` term spread forecasts positive
excess returns on long-duration Treasuries. Higher spread = more term premium on
offer = a better time to hold duration.

Two ingredients:
- **Slope signal**: rolling z-score of `UST10Y − UST3M` over a 5-year window, clipped to
  `[-1, +1]`. Causal (uses only trailing data), decisions transact at t+1.
- **Yield-level guardrail** (optional): when the long yield sits below its trailing 30/50th
  percentile, positive weights are zeroed. This was engineered to avoid the 2020-2021
  all-time-low setup that ate anyone long duration in 2022.
- **Basket**: TLT (~19y duration) + IEF (~7y). Same signal broadcast to both — no
  single-name cherry-pick, headline is the pair-averaged Sharpe.

Committed data: `market_data/macro/UST10Y.csv` + `UST3M.csv` and `market_data/us/stock/TLT`.
IEF was fetched on the first run via YahooChartSource and cached (2004-01-02 → 2025-12-31,
5,535 rows).

## Result — no edge, at any parameter setting

### Headline (5-fold OOS, 5 bps roundtrip)

| metric | value |
|---|---|
| basket OOS Sharpe (5-fold, primary lookback 5y, no gate) | **−0.074** |
| worst-fold Sharpe | −0.413 |
| positive folds | 2 / 5 |
| MaxDD @ full | −59.4% |
| DSR probability | 0.039 |
| 70/30 train Sharpe | +0.258 |
| 70/30 test Sharpe (2019-05 → 2025-12) | **−0.170** |

### 2× cost stress

Gets **worse**, not just marginally so:

| cost | mean-fold Sharpe | worst-fold Sharpe |
|---|---|---|
| 5 bps (baseline) | −0.080 | −0.413 |
| 10 bps (2×) | −0.117 | −0.449 |

### Parameter stability (3 lookbacks × 3 guardrails = 9 configs)

Every mean-fold Sharpe sits within ±0.14 of zero; no configuration is close to the 0.5
diversifier bar. Max deviation across the grid is **~100%** of the primary — the routine
wants ≤30%, so this is far outside the stability tolerance.

|lookback|gate|mean_sharpe|worst_sharpe|
|---|---|---|---|
|3y|none|−0.061|−0.436|
|3y|p30|−0.100|−0.655|
|3y|p50|−0.069|−0.834|
|5y|**none (primary)**|**−0.080**|**−0.413**|
|5y|p30|+0.001|−0.367|
|5y|p50|−0.062|−0.569|
|7y|none|−0.060|−0.408|
|7y|p30|−0.080|−0.531|
|7y|p50|−0.061|−0.531|

### Regime decomposition (OOS window covers 2015-2025)

|regime|Sharpe|total_return|MaxDD|
|---|---|---|---|
|COVID 2020|−0.797|−8.2%|−23.8%|
|Hike 2022|−0.511|−16.7%|−37.7%|
|full OOS|−0.074|−27.8%|−59.4%|

The 5-fold split means OOS starts 2014-12, so we cannot observe 2008-2009. That
alone is a data limitation, but the two crises we CAN see — COVID and the 2022 hikes — are
sharply negative, not the "flight-to-quality overlay" the mechanism is supposed to be.

### Correlation with equity book

`corr(bond_slope, SPY) = +0.145` over the OOS window. The corr < 0.4 hurdle is passed —
so this is not a hidden equity-beta trade. But the standalone Sharpe (−0.08) forbids
claiming the "true diversifier" acceptance path (I.2), which requires standalone Sharpe ≥ 0.5.

## Why the mechanism fails on this data

1. **Signal is chronically LATE**. Term spread moves slowly relative to bond prices. In 2022,
   the spread inverted around **July**, but TLT had already fallen ~20% year-to-date by then.
   The slope z-score never gets meaningfully positive OR negative in time to catch the
   directional move; it just amplifies losses on both sides of the pivot.
2. **Post-2015 term premium collapse**. QE globally compressed term premia toward zero.
   Empirically the Fama-Bliss forecast R² on 2015-2025 data is near zero (well documented in
   the fixed-income literature; Cochrane 2011 "Discount Rates" flagged this). The signal
   remains an academic fact about a regime that has ended.
3. **The yield-level guardrail helps a little, not much**. The best config on the grid is
   5y-lookback + p30 gate at mean-fold Sharpe **+0.001** — a nothingburger. Even the best
   possible ex-post choice from a 9-way grid is unrewardable.
4. **In the 2× cost stress every configuration deteriorates further**. The signal is close
   enough to zero that even modest transaction friction wipes it out.

## What would let this be revisited

The strategy is not deployable in this form. It could be reconsidered **only** with:
- **Cross-currency duration** (US 10y vs Bund / JGB / Gilt long bonds) — a real relative-value
  trade instead of directional duration. Currently data-gated (repo has no foreign-bond ETF
  data source; BACKLOG lists it as gated).
- **Corporate-credit carry**: `HYG − LQD` (or OAS if a paid source lands) — a genuinely
  different premium (credit) with historical Sharpes far above pure duration.
- **A macro-conditioned duration trade** that uses growth or inflation surprises instead of
  slope (Cochrane-Piazzesi's tent-shape is one direction; PMI-conditioned duration another).

## Related work in this repo

- `research/bond_carry_e2e.py` — an earlier unfinished draft (single-name TLT, no fold-by-fold
  reporting, no 2× cost stress). This round supersedes it: same headline verdict, but the
  analysis is complete and the negative result is now anchored by 9-config grid + per-fold
  reporting + regime decomposition.
- Tests in `tests/test_bond_slope.py` pin the causality contract for the module — a real bug
  the TDD caught was the interaction between `duration_signal`'s shift and the engine's shift,
  which would have double-lagged decisions by a day (the shift now lives only in the engine).

## Ledger

`research/ledger` records this run as `exp_id=bond_slope_primary family=bond_slope` with
`verdict=REJECT`, `n_trials=9` (3 lookback × 3 guardrail), and `dsr_prob=0.039`.
