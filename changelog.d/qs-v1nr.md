## 2026-07-28 · panel_view — cadence-generic field-panel primitive (qs-v1nr,#PR_PLACEHOLDER)

- **新增**:`quant.data.panel.panel_view(bars, moments, fields, *, adjustment_scale=None)` ——
  the cadence-generic `field -> (moment x code) DataFrame` builder the cadence-invariance design
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §1.1) calls for: one
  pure, deterministic function both a batch `VectorEngine` window and an incremental
  `BookStrategy`/papertrack replay can call, with an "already-completed bar" as-of rule (§3) and
  an `adjustment_scale` parameter shaped for §2.2's later scale-lookup wiring (qs-spuj) without
  deriving the factor itself here. `ohlcv_panels`/`us_ohlcv_panels` are unchanged — a regression
  test pins `panel_view` on daily bars + a single CLOSE moment reproducing their own
  open/high/low/close/volume output bit-for-bit, and a second test pins batch-vs-incremental
  agreement at every cutoff, so the two entry points cannot silently drift apart.
