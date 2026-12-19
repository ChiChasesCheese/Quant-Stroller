## 2026-08-02 · Cost tiers no longer masquerade as sampling noise; sa5e turns out to have no code defect (qs-pg3r / qs-sa5e, #629)

- **Fix (qs-pg3r)**: `cost_scenario` is now written into the ledger row with the verdict (before,
  it was just a parameter and **was not recorded at all**, so dispersion did not even have the
  information to tell cost tiers apart), and `_realized_dispersion` now **estimates per tier**.
- **Why**: the Sharpe spread produced by running the same strategy at five cost tiers is
  **deterministic**, not sampling noise. `overnight_etf_truecost_e2e` is perfectly monotonic tier by
  tier (+1.167 -> -0.002 -> -3.486), and that spread, entering `sr_std`, lifts the family bar to
  about **5.7**, which no real strategy can pass. The intent of the charging gate is "don't be too
  lenient", but here it became **being penalised for recording more completely**, the wrong way
  round.
- **Never loosening is by construction**: taking the `max` across tiers rather than `min` or a
  pooled value means nobody can buy a lower bar by **adding another tier**; `gates.py` still holds
  the whole thing above the analytic null (`max(analytic_null, realized)`), so the per-tier estimate
  can never push the bar below "no history at all". With fewer than 3 rows per tier it falls back to
  the pooled value rather than inventing a smaller number.
- **qs-sa5e: no code defect found, ticket closed**. Measured: the shape of those four rows (overlay
  + PASS + no `benchmark_sharpe`) is **already reported by the existing `unreviewable_passes` as
  `no benchmark`**, so the leaderboard was not silently counting them as wins. A `no control arm`
  criterion I briefly added was **refuted on the spot by an existing test**: a row that declares a
  benchmark is reviewable even without a control arm, so that criterion would raise false alarms.
  The remaining "rerun to get an honest verdict" is a research task, split off as qs-hbo7.
