## 2026-08-30 · CPCV path Sharpe: flat paths are no longer reported as 0.0 (qs-bzon, #712)

- **Fix**: for zero-variance paths, `quant.experiment.overfitting._series_sharpe` now returns `-inf`
  instead of `0.0`, aligning with `_col_sharpe` in the same module (qs-pbbj / #555 already made the
  same correction on the column side, for the same reason: filling an undefined Sharpe with 0 ranks
  "cash" **above every genuinely losing configuration**). `path_sharpe` is a paths x configs table,
  and for anyone who sorts by it, `0.0` puts an inert configuration that never takes risk at the
  top.
- **Why `-inf` and not `NaN`**: `NaN` is **silently skipped** by `.mean()` / `.max()`, so the inert
  path vanishes from the ranking, which is the **lenient** direction. `-inf` is the conservative
  direction here, and it gives "undefined Sharpe" a single meaning inside this module.
- **Blast radius (checked)**: `path_sharpe` **goes only into reports, not into selection**. Both
  research consumers (`zz1000_futures_hedge_e2e.py:331`, `scout_gate_c7_readjudicate.py:446`)
  explicitly **exclude** it from the JSON they write to disk; `cpcv_pbo`'s `pbo` is computed by the
  `_col_sharpe` leg and does not pass through this function. **No already-recorded number changes.**
  Non-degenerate paths are bit-for-bit unchanged (pinned by a positive control).
- **Probe**: `tests/probes/test_qs_bzon.py` goes through the public API `cpcv_pbo`, with three
  genuinely losing configurations plus one zero-variance "cash" column. Before the fix: 1 red, 3
  green; after: 4 green.
