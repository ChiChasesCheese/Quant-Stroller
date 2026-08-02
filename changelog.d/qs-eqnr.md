## 2026-08-01 · fill 日志现在能读回它自己写出去的东西(qs-eqnr,#626)

- **修复**:`fill_log._decode` 尊重 `arrival_price: float | None`。
  `None` 是**只在实盘出现**的值 —— 引擎在场馆不戳到达价时刻意保留它
  (`engine.py`:"Do NOT fall back to decision_price"),而只有 paper broker 会戳。
  编码端写成 JSON `null`(正确),解码端却做 `float(...)` ⇒ **`TypeError`**,
  而 `load_fills` 的 guard 只捕 `(JSONDecodeError, KeyError, ValueError)`。
- **后果**:`fills.jsonl` 是 append-only 且无修复路径,`daily_flow` 无条件调 `load_fills`
  ⇒ **一笔实盘成交写进去,此后每次 daily flow 都崩,不可逆。** 已端到端复现,修复后正常读回。
- **没有选择放宽 guard**:那会**静默丢掉**这笔成交。一条没有 arrival 的实盘成交仍然是一笔成交,
  丢掉它会低估成交数并污染 TCA 样本量。guard 的职责是「最后一行写坏了别把整段历史带走」,
  不是「解码写错了就假装没这条」。
- **领域层本来就是对的**:`FillTCA` 标注 `float | None`,且 `arrival_known` / `delay_bps` /
  `trading_bps` / `is_bps` 四个属性全部显式处理 None —— 缺 arrival 时 delay **不可测**(报 0 并标
  unknown,不是「零延迟」),而 IS 依然可信。只有解码端违反了它自己的类型。
- **根因记档**:唯一的 broker fake 是 `PaperBroker`,而它拥有真实 adapter 没有的能力
  (`set_mark`/`charge_fee`/瞬时 arrival)。所以「只在实盘出现的形状」从未被测试触达。
  新测试显式构造**实盘形状**,而不是又一次用 paper 的形状。
