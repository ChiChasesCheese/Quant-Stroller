## 2026-08-17 · 均价 upsert 收敛为一份 helper,删掉常驻持仓 keeper(qs-6yyk.16,#697)

- **新增**:`quant.broker._position_math.apply_fill` —— 加权平均 / 减仓保留 / 反手贴成交价
  三格逻辑,原来在 `PaperBroker._upsert_position`、`PaperOptionsBroker._upsert`、
  `execution.positions.PositionState.apply` 里逐字拷贝了三份(qs-9f45 原话「逐字拷贝」)。
  两个 paper broker 改为调用同一份 helper,行为不变——`tests/probes/test_qs_7hjy.py` /
  `test_qs_9f45.py` 全绿,`tests/broker/test_position_math.py` 用原版 `PositionState.apply`
  生成的数字把语义钉死。(#697)
- **移除**:`src/quant/execution/positions.py`(1,229 LOC,`PositionKeeper` /
  `LivePositionMonitor` / `PositionState` / `ReconcileReport` / `PositionBreak`)+ 它的
  测试(`tests/execution/test_positions*.py`,1,116 LOC)。审计 T3/T4:生产构造点为 0
  (`rg 'PositionKeeper\(|LivePositionMonitor\('  src` 只命中 docstring),持仓 SoT 归
  broker 账本 + Nautilus `Position`(ADR-0010)。两条 bug 探针(`test_qs_7hjy.py` /
  `test_qs_9f45.py`)拿 `PositionState.apply` 当参照实现的那半改指向
  `_position_math.apply_fill`,`quant.execution.boot_reconcile`(常驻对账留下的那一半)
  不受影响。(#697)
- **跳过 step 2**(`PaperOptionsBroker` 继承 `PaperBroker`):15 个同名方法逐一读下来,
  真正字节相同的只有 `_require`/`get_order`/`positions()` 三个(共 ~10 LOC);其余
  (`submit`/`_submit_limit`/`_submit_market`/`acknowledge`/`_process_resting`/`_fill_at`/
  `set_mark`/`cancel`/`open_orders`)同名但实现结构性不同——spot 侧是单一 `mark` +
  滑点/排队近似模型,期权侧是双边 `bid`/`ask` 报价 + 保证金检查 + 结算币种换算 +
  到期结算,连 `_fill_at` 的签名都不一样(多一个 `taker: bool`,现金闸的失败语义也不同:
  "premium 付现金" vs "notional 超现金拒单")。继承进来要么把这些方法几乎全部 override
  (拿不到 200 LOC 的净删除,只多一层用不上的父类状态如 `slippage`/`queue_ahead_multiple`),
  要么强行共享两个经济模型不同的实现,埋隐患。step 1 已经把两者真正共享的那一份逻辑
  (均价 upsert)收敛掉了;剩下的重名不是重复,是两个 `BaseBroker` 兄弟实现各自领域的
  必然结构。(#697)
- **新增**:`tests/probes/test_qs_6yyk_16.py`(ADR-0012 任务探针)—— AST 指纹钉住「均价
  upsert 只剩一份实现」,`find_spec` 钉住模块存在/退休状态,五条阳性对照覆盖
  boot_reconcile / 两个 paper broker / qs-9f45 探针本身仍然是绿的。(#697)
- **文档**:`docs/architecture/live-and-event-driven.md` §2.5 三行 + §2.7b 整节、
  `docs/reference/capabilities.md` 的 `execution.positions` 行标记为「已退休,SoT =
  broker 账本 + Nautilus Position」;`docs/interview/08-market-microstructure.md` 的
  crash-recovery 叙事改成过去式;`broker/paper.py` / `broker/paper_options.py` /
  `execution/trade_db.py` / `tests/execution/test_trade_db.py` 里指向
  `quant.execution.positions` 的注释改指向新 helper 或标注已退休。`bd qs-lve.14` 收口
  留痕。(#697)
