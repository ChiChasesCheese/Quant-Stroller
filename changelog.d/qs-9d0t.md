## 2026-07-28 · IB TradingNode 壳补 max_notional_per_order fat-finger 帽(qs-9d0t,#593)

- **修复**: `build_ib_node_config`(`src/quant/execution/ib_node.py`)现在给 Nautilus
  `RiskEngineConfig.max_notional_per_order` 显式赋值——qs-p8js 取证发现 IB
  TradingNode 壳(真钱路径,IBKR)此前从未传 `risk_engine=`,库默认的空 `{}` 等于
  **无上限**,而 BrokerRouter 壳至少还有 `RiskManager.max_order_notional` 兜底;
  两壳风控覆盖不对称,不对称的一半正是真钱壳。新增
  `default_ib_max_notional_per_order(load_ids, cap_usd=...)`:按 `load_ids`(节点实际
  加载的 instrument id 集合)逐标的给同一个扁平美元帽,不在本模块里硬编码
  `us_diversified` 25 标的名单第二份拷贝——节点为哪个 book 建就自动覆盖哪个 book 的
  全部标的,不会因为忘记同步而漏保。默认值 `Settings.ib_max_notional_per_order_usd
  = 125_000`(USD,整数,对齐 Nautilus 自己 `RiskEngineConfig.max_notional_per_order`
  的 `dict[str, int]` 类型):propshop AUM 上限 <$0.5M(`CLAUDE.md`「资金规模」)×
  `flow_production_risk_manager()` 在 BrokerRouter 壳上已经在用的
  `max_symbol_position_pct=0.25`(`quant.scheduler.flows.daily`)——借用一个已经过审
  的比例,而不是另挑一个不相关的数字。
- **Fail-closed**: `orders_enabled=True` 时若 `max_notional_per_order` 解析结果为空
  (显式传 `{}`,或 `load_ids` 为空/未传导致默认也是空),`build_ib_node_config` 抛
  `LiveBrokerConfigError` 拒绝构建——不区分 paper/live,与模块里
  `read_only_api` 默认关闭同一套"宁可拒绝启动,不默默无帽运行"姿态。仅
  `orders_enabled=False`(只读观察节点)才允许空帽,因为观察节点本就不下单,无帽
  不构成风险。
- 模块 docstring 补了 qs-p8js 取证的"两壳风控覆盖对照表"(Nautilus `RiskEngine` vs
  自家 `RiskManager`,各覆盖哪个壳),免得下次又要重新读源码取证一遍。不把两套风控
  合并——qs-df69 的裁决维持,超出本票范围。
  `tests/execution/test_ib_node.py` 新增 5 条(默认值来自 `load_ids`、覆盖
  `us_diversified` 25 标的、显式空帽 fail-closed、空 `load_ids` fail-closed、只读节点
  允许空帽)。见 `bd show qs-9d0t`。
