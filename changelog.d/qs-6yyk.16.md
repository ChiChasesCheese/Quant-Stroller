## 2026-08-17 · 均价 upsert 收敛为一份 helper(qs-6yyk.16 step 1,#697)

- **新增**:`quant.broker._position_math.apply_fill` —— 加权平均 / 减仓保留 / 反手贴成交价
  三格逻辑,原来在 `PaperBroker._upsert_position`、`PaperOptionsBroker._upsert`、
  `execution.positions.PositionState.apply` 里逐字拷贝了三份(qs-9f45 原话「逐字拷贝」)。
  两个 paper broker 改为调用同一份 helper,行为不变——`tests/probes/test_qs_7hjy.py` /
  `test_qs_9f45.py` 全绿,`tests/broker/test_position_math.py` 用原版
  `PositionState.apply` 生成的数字把语义钉死。(#697)
- **新增**:`tests/probes/test_qs_6yyk_16.py`(ADR-0012 任务探针,先红后绿)——钉住
  `execution/positions.py` 最终退休后的样子:AST 指纹确认均价 upsert 只剩一份实现、
  `find_spec` 确认模块存在/退休状态,阳性对照覆盖 boot_reconcile / 两个 paper broker /
  qs-9f45 探针本身仍然是绿的。本次提交只完成 step 1(收敛 helper),探针仍红,留给
  step 3(删 `execution/positions.py`)转绿。(#697)
