## 2026-10-12 · `no_trade_band` construct hook — relative no-trade band for wide CN books (qs-2ytu.9,#732)

- **新增**:`quant.core.market_structure.no_trade_band(b)` — a `construct=` hook (composes with
  `limit_aware_construct` / `MarketStructure.as_construct` via `compose_constructs` or
  `run_experiment(construct=[...])`). On a rebalance row a name held on both sides whose drifted
  weight is within `b x |target|` keeps its drifted weight (no order); entries, exits and
  out-of-band names go to target, kept names never lever the book; causal, `b=0` = identity.
  Built for podS (`research/pods/podS_mincomm_band/`): 99.6% of podI2's 500-name e2e fills sat
  under the CNY 5 per-order commission floor. Companion probe `tests/probes/test_qs_qhxw.py`
  (bug qs-qhxw: `BookNautilusEngine` never charges the cn.stock `min_fee`). #732
- **实测(podS REJECT)**:在 `BookNautilusEngine` 里这条带**没有**省下最低佣金——引擎按权重对真实的
  整手持仓重算股数,被带留住的名字仍收到一手的残单(cheap500 B25:88% 成交落在留住的名字上,
  拖累 104 → 91 bps/年;sleeve 本来只有 4.7 bps/年)。要省需在下单层按股数判断,不是权重 hook。
