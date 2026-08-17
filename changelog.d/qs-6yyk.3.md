## 2026-08-16 · experiment 零消费者清理:删 alpha_league / research_loop+CLI 组 / tracking / xref / 玩具命令,三模块下沉,两 Protocol 收回(qs-6yyk.3,#686)

- **变更(收缩,epic qs-6yyk)**:每一项先探针(`rg -w` 扫 src/tests/research/scripts/docs/routine/.claude/.github),
  探针 `tests/probes/test_qs_6yyk_3.py` 先红后绿。净 −2.1k LOC([#686](https://github.com/ChiChasesCheese/Quant-Stroller/pull/686))。
- **删除** `quant.experiment.alpha_league`(仅 façade 再导出、零消费者)、`research_loop` + CLI `research-loop` 组
  (默认 checkpoint 从未存在;ADR-0007 标 superseded,qs-fgat 随之 moot)、`tracking` + `Settings.tracking_backend`
  + `harness` 里的 `emit_tracking` 调用点(mlflow/wandb 不在任何 extra,旁路永远 no-op)、`xref`(`check_xref`
  零 src 消费者;`family_aliases` 保留)、`quant experiment` / `quant book` 玩具命令(硬编码信号写
  `cli_momentum` / `cli_book`,tempfile ledger)。
- **下沉**:`events.py` → `research/events.py`、`causal_audit.py` → `research/causal_audit.py`(消费者全是 research 脚本,
  兄弟模块 import)、`qlib_gate_loop.py` → `scripts/qlib_gate_loop_lib.py`(跟消费者 `scripts/qlib_gate_loop.py` 走)。
- **收回一适配器 Protocol**:`DeskProjection` → 直接用 `FileDeskProjection`(`web/routers/desk.py` 模块属性
  `_projection` 仍可被测试替换),`DecayMonitor` → `DefaultDecayMonitor`。
- CLI help golden 重生:根条目 38→35、screen 44→37。**未动**:batch 四模块(qs-6yyk.21)、`experiment/__init__` 其余
  façade(qs-6yyk.20)、`test_ledger_integrity` / `check-ledger-charges` / `ledger_sync` / `quant.probes`。
