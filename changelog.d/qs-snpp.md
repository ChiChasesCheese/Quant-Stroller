## 2026-07-29 · book_e2e 风控归属裁决:venue 帽豁免,spec 风控可选接入(qs-snpp,#601)

- **裁决**: `BookNautilusEngine`(`src/quant/backtest/book_engine.py`)/`book_e2e_check`
  (`src/quant/experiment/book_e2e.py`)此前对 Nautilus `RiskEngine` 和本仓
  `RiskManager` 两套风控**都不接**——qs-p8js 的两壳表把这记成"`ib_node.py` /
  `book_e2e.py` 都没建过一个"，本票把这半条残留裁清楚，按机制分别裁决而不是一刀切:
  - **IB TradingNode 壳的 `$125k` fat-finger 名义帽**（`settings().
    ib_max_notional_per_order_usd`，qs-9d0t）**显式豁免**：这是单一 venue（IB）的
    兜底常数，book_e2e 要跑遍本仓支持的每个市场（cn.stock/crypto/fx/...），多数根本
    不碰 IB——把一个 venue 的常数焊进 market-agnostic 的执行闸，正是 CLAUDE.md 警告
    的平行 API 问题。
  - 本仓自家 `RiskManager` 的 **`max_position_pct`/`max_gross_exposure`（spec 级仓位
    风控）改为可选接入**：`BookNautilusEngine(risk=...)` /
    `book_e2e_check(..., risk=...)`，默认 `risk=None`（不改变任何既有调用行为）。
    取证发现这两个 cap **不是**烘进 `target_weights()` 输出的（没有任何 book 的权重
    函数按自己 spec 的 cap 做过 clip）——`RiskManager.check()` 是唯一真正执行它们的
    地方，而且 `run_track` 的实盘路径每单都过这一关。不给 book_e2e 接的话，这道闸会
    放行一个实盘会被部分拒单的决策，静默测量一个根本不会真正部署的场景。
  - 传入方式：结构化 `RiskGate` Protocol（`quant.backtest.book_engine.RiskGate`），
    不是具体 import——`quant.execution.policy` 已经反向 import
    `quant.backtest.execution`，真正 import `RiskManager` 会闭合
    `quant-acyclic-siblings`（`.importlinter`）禁止的兄弟包环。调用方传一个真正的
    `RiskManager` 实例即满足该 Protocol。拒单记录进 `BookBacktestResult.skipped`，
    `reason="risk_denied"`，与既有的 `"lot"`/`"price_limit"` 审计记录同一套约定。
  - `BookStrategy._market()`（`src/quant/strategy/book_strategy.py`）归属一并写死：
    这条路径是 Nautilus-native，风控完全委托给它注册的那个
    TradingNode/BacktestEngine 自带的 Nautilus RiskEngine（当前唯一调用方
    `scripts/ib_overnight_node.py` 用的是 `build_ib_node_config` 的
    `LiveRiskEngineConfig`），从不直调 `RiskManager`——docstring 指向
    `ib_node.py` 的三壳表。
- 完整裁决理由写进 `ib_node.py` 模块 docstring 的三壳表（LiveEngine/BrokerRouter、
  Nautilus TradingNode、BookNautilusEngine 各一行）+
  `BookNautilusEngine`/`book_e2e_check` 的类/函数 docstring。
- 新增测试：`tests/backtest/test_book_engine.py::TestRiskGate`（默认 `risk=None` 不变、
  宽松 cap 不失真、`max_position_pct` 拒单并审计、IB 名义帽豁免的守卫测试）、
  `tests/experiment/test_book_e2e.py::TestRiskGateThreading`（`risk=` 接进默认引擎、
  `engine=` 显式传入时 `risk` 被忽略）。见 `bd show qs-snpp`。
