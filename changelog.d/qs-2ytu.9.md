## 2026-10-12 · `no_trade_band` construct hook — relative no-trade band for wide CN books (qs-2ytu.9,#732)

- **New**:`quant.core.market_structure.no_trade_band(b)` — a `construct=` hook (composes with
  `limit_aware_construct` / `MarketStructure.as_construct` via `compose_constructs` or
  `run_experiment(construct=[...])`). On a rebalance row a name held on both sides whose drifted
  weight is within `b x |target|` keeps its drifted weight (no order); entries, exits and
  out-of-band names go to target, kept names never lever the book; causal, `b=0` = identity.
  Built for podS (`research/pods/podS_mincomm_band/`): 99.6% of podI2's 500-name e2e fills sat
  under the CNY 5 per-order commission floor. Companion probe `tests/probes/test_qs_qhxw.py`
  (bug qs-qhxw: `BookNautilusEngine` never charges the cn.stock `min_fee`). #732
- **Measured (podS REJECT)**: inside `BookNautilusEngine` this band does **not** save the minimum
  commission: the engine recomputes share counts from the actual whole-lot holdings by weight, so
  names kept by the band still receive one-lot stub orders (cheap500 B25: 88% of fills land on kept
  names, dragging 104 -> 91 bps/yr; the sleeve was only 4.7 bps/yr to begin with). Saving it needs a
  decision in share space at the order layer, not a weight hook.
