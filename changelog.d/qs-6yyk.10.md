## 2026-08-16 · backtest/execution 零调用收缩:costs 五适配器折叠(两个真收缩)、exit 回测迁 research(qs-6yyk.10,#683)

- **2026-08-18 用户规则收窄(narrowed)**:静态"0 importers"≠未用 —— agent 也会临时 import 工具
  模块,shrink 只能删 RETIRED / OUTDATED / DUPLICATE,能力模块(capability)留下。据此复核并**恢复**
  原提交里被误判为零调用的一组:`quant.execution.policy`(`ExecutionPolicy`/`OrderIntent`)、
  `quant.execution.optimal_execution`(Almgren-Chriss `optimal_execution_trajectory`)、
  `LiveEngine` 的 `policy`/`ac_batch` 分支、`costs.ExecutionStyleCost`(执行风格是能力,不是
  Nautilus `ExecAlgorithm` 在我们 `LiveEngine` 路径里的重复实现)、`strategy/event_window.py`
  (qs-lve.13 batch-vs-bar-by-bar parity prover)、`sizing.scale_to_gross`。(#683)
- **变更(backtest.costs,确认收缩)**:`ProfileCost` / `RealisticCost` 与 `FlatCost(bps)` /
  `PanelCost(realistic_cost_bps(...))` 数值同构(`np.array_equal` 全 True,us/cn/crypto x
  aggressive/central/conservative)——真重复,折叠为 `profile_cost(market, scenario, cadence=)`
  工厂;`ExecutionStyleCost` 因为是能力而非重复,单独保留为类。
  `tests/backtest/test_cost_model_protocol.py` 以 `check_exact=True`(atol=0)逐字复刻旧类公式作
  回归守卫。`corwin_schultz_spread_bps` / `sqrt_impact_bps` / `realistic_cost_bps`(cost_profile
  测量管线出处)保留。(#683)
- **变更(research,确认收缩)**:`backtest/exit_backtest.py` + `backtest/xs_exits.py` `git mv` →
  `research/`(`ExitBacktest`/`run_universe`/`apply_exit_overlay` 全仓只剩
  `research/ichiV1_port.py` 一个消费者;声明式 `quant.strategy.exits` 不动);测试随迁改 import。(#683)
- **删除(小件,确认收缩)**:`backtest/slippage.py`(`intraday_cost_bps` 内联进唯一调用方
  `research/intraday_smoke_e2e.py`)、`turnover.portfolio_turnover`(真零调用重复,`cost_drag`
  保留);`broker/alpaca.py` 的 `AlpacaPosition` 由字符串 cast 改为运行时引用(vulture 误报)。(#683)
- **保留并说明**(审计误判,ADR-0012 探针后留下):`sizing.cap_position`/`max_positions`
  (`research/ipo_first_month_model_e2e.py` #677 与 `research/sizing_e2e.py` 在用)、
  `sizing.LotAllocation`(`lot_allocate` 的返回类型,`research/zz1000_positions.py` 在用)、
  `live_arming.record_sandbox_smoke_venue`(`record_sandbox_smoke` 的实现体,且是 IB venue 唯一
  武装入口)。(#683)
- **探针**:`tests/probes/test_qs_6yyk_10.py` 收窄为三个仍退役模块(`exit_backtest`/`xs_exits`/
  `slippage`)+ `turnover.portfolio_turnover`/costs 旧类的函数级负控;`policy`/`optimal_execution`/
  `event_window`/`ExecutionStyleCost`/`scale_to_gross` 翻成阳性对照(`find_spec is not None`、
  `LiveEngine.__init__` 有 `policy`/`ac_batch`)。(#683)
