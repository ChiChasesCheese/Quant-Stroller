## 2026-07-29 · shadow 并跑:新旧路径同消费实时流,新路径只记录不下单(qs-x7u0,#602)

- **新增**: `quant.strategy.shadow_recorder.ShadowRecorder` —
  `BookStrategy`(qs-wnok)的记录模式变体:每个 moment 照常算 `target_weights`,但
  `_rebalance` 被**替换**(不是 `if shadow: skip`)成只转发给注入的 `on_decision`
  回调,`_market` 额外兜底 raise——结构上不可能下单,不是"记得别下"。`BookStrategy`
  自身新增 `_on_decision` 钩子(每次评估的决策,含 warm-up `None`,都会调用一次;
  `BookStrategy` 本身是 no-op),是这个变体的唯一侵入点。
- **新增**: `quant.experiment.replay_decisions.DecisionRecorder` /
  `diff_shadow_replay` / `ShadowDiffReport` —
  录制格式复用 `Decision`(同一词汇,`SHADOW_PANEL_FINGERPRINT` 哨兵值让误用
  `diff_sequences`(qs-x8s7,同路径重构等价,`atol=0`)立刻报错指向正确工具);新比对器
  按 `(moment_utc, mark_field)` 键比对(默认 `weight_atol=1e-9`),报分歧率而不是
  真假判据——诚实划界:shadow 只证明跑过的那段行情上一致,不证明所有情形(spec §5)。
- **新增**: `quant.execution.trading_node.build_sandbox_node` 扩 `live_strategies=`
  参数(不新起平行函数)——接一个已构造的 Nautilus `Strategy` 对象(而非声明式
  `ImportableStrategyConfig`),`node.trader.add_strategy(...)` 是
  `scripts/ib_overnight_node.py` 已用的同一机制。`quant.papertrack.shadow.
  build_shadow_node(book, venue=...)` 是并跑组装:`BOOK_REGISTRY` 证书 + `ShadowRecorder`
  + `DecisionRecorder` + `build_sandbox_node`,一步到位;真连接的手动 runbook 在其模块
  docstring。
- **新增**: `quant shadow-diff --shadow <jsonl> --replay <jsonl>` CLI(#602)——**从不非零
  退出**(与 `replay-decisions` 的硬闸相反),打印分歧率报告给人读。
- hermetic 测试全绿:`tests/strategy/test_shadow_recorder.py` /
  `tests/strategy/test_book_strategy.py::TestOnDecisionHook` /
  `tests/experiment/test_replay_decisions.py::TestDecisionRecorder`/
  `TestDiffShadowReplay` / `tests/execution/test_trading_node.py::TestLiveStrategies` /
  `tests/papertrack/test_shadow.py` / `tests/cli/test_shadow_diff_cli.py`——全部 mock 数据流,
  不需要真沙盒连接。
