# Grinold-Kahn alpha pipeline on real data — end-to-end empirical proof

Script: `research/grinold_pipeline_e2e.py` (`uv run python -m research.grinold_pipeline_e2e`).
Companion to `citadel_book_e2e.py` (which proves the *pod book*): this runs the *alpha* pipeline
on the committed `market_data/` US-equity baseline (25 names, 2008-01-02 → 2022-12-30,
**no network**), through the package front doors only.

## Pipeline exercised

cross-sectional momentum score → `information_coefficient` (skill) → `grinold_forecast`
(`alpha = vol · IC · score`) → causal long/short book (demeaned forecast, lag-1) →
`fit_factor_risk_model` + `factor_risk_decomposition` (systematic vs idiosyncratic) → the
**honesty battery** (`lo_annualized_sharpe`, `probabilistic_sharpe_ratio`,
`minimum_track_record_length`, `haircut_sharpe`, `ulcer_index`/`martin_ratio`) →
`amihud_illiquidity` (tradeability).

## The result — the honesty battery correctly REJECTS a weak edge

```
momentum IC (daily):            +0.0136          (weak positive skill)
book factor risk:               0.9% systematic / 99.1% idiosyncratic   (market-neutral worked)

--- is this edge real? ---
annualized Sharpe:              naive +0.17  vs  Lo serial-corr-corrected +0.15
PSR P(SR>0):                    0.743                          (< 0.95)
MinTRL @95%:                    95.0 yr needed vs 15.0 observed -> NOT yet significant
Harvey-Liu haircut:             100% cut at 20 trials -> surviving Sharpe +0.00
Amihud illiquidity:             most liquid MSFT, least liquid AMD
```

This is the framework working **exactly as designed**. A naive cross-sectional momentum book on
15 years of real data shows a weak positive IC, but every honesty check independently says the
edge is **not proven**: the Probabilistic Sharpe is below 95%, the Minimum Track Record Length
demands ~95 years (we have 15), and a Harvey-Liu haircut for 20 trials erases the Sharpe
entirely. The Grinold construction *did* deliver a near-perfectly market-neutral book (99%
idiosyncratic) — the alpha itself is just too weak to survive multiple testing.

**The point: an honest REJECT on a real, plausible-looking strategy is the deliverable, not a
flattering PASS.** "A framework that won't let you fool yourself," demonstrated end to end on
real data. The new alpha pipeline composes cleanly on the committed baseline (no real-data
defects surfaced building this proof).
