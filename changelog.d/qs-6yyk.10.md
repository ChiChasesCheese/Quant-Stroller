## 2026-08-16 · backtest/execution 零调用收缩:退役 ExecutionPolicy/AC 分批、costs 五适配器折叠、exit 回测迁 research(qs-6yyk.10,#683)

- **变更(execution)**:删 `quant.execution.policy`(`ExecutionPolicy`/`OrderIntent`)与
  `quant.execution.optimal_execution`(Almgren-Chriss `optimal_execution_trajectory`),以及
  `LiveEngine` 的 `policy` / `ac_batch` 分支 —— 生产四处 `LiveEngine(...)`(`scheduler/flows/daily.py`
  三处、`papertrack/track.py`)从不传;订单恒为 MARKET,分批调度留给 Nautilus `ExecAlgorithm`/TWAP。
  qs-yjt6 的 maker/taker 排队实测(`tests/execution/test_maker_taker_queue_measured.py`)改用
  `Order` + `ExecutionModel` 直算 —— 被测对象 `PaperBroker` 队列模型不变,数字(8.0 / 4.8 / 3.2 bps)不变。(#683)
- **变更(backtest.costs)**:五个 `CostModel` 适配器折叠为两个形状 `FlatCost` / `PanelCost` +
  `cost_profile` 驱动的 `profile_cost(market, scenario, cadence=)` 工厂;`ProfileCost` /
  `ExecutionStyleCost` / `RealisticCost` 类删除。删前探针 `np.array_equal` 全 True(us/cn/crypto x
  aggressive/central/conservative、`ExecutionModel` maker/taker、Corwin-Schultz+冲击面板);
  `tests/backtest/test_cost_model_protocol.py` 以 `check_exact=True`(atol=0)逐字复刻旧类公式作回归守卫。
  `corwin_schultz_spread_bps` / `sqrt_impact_bps` / `realistic_cost_bps`(cost_profile 测量管线出处)保留。(#683)
- **变更(research)**:`backtest/exit_backtest.py` + `backtest/xs_exits.py` `git mv` → `research/`
  (`ExitBacktest`/`run_universe`/`apply_exit_overlay` 全仓只剩 `research/ichiV1_port.py` 一个消费者;
  声明式 `quant.strategy.exits` 不动);测试随迁改 import。(#683)
- **删除(小件)**:`backtest/slippage.py`(`intraday_cost_bps` 内联进唯一调用方 `research/intraday_smoke_e2e.py`)、
  `turnover.portfolio_turnover`(`cost_drag` 保留)、`strategy/event_window.py`(`EventWindowStrategy`/`verify_parity`)、
  `sizing.scale_to_gross`;`broker/alpaca.py` 的 `AlpacaPosition` 由字符串 cast 改为运行时引用(vulture 误报)。(#683)
- **保留并说明**(审计误判,ADR-0012 探针后留下):`sizing.cap_position`/`max_positions`(`research/ipo_first_month_model_e2e.py`
  #677 与 `research/sizing_e2e.py` 在用)、`sizing.LotAllocation`(`lot_allocate` 的返回类型,`research/zz1000_positions.py` 在用)、
  `live_arming.record_sandbox_smoke_venue`(`record_sandbox_smoke` 的实现体,且是 IB venue 唯一武装入口)。(#683)
- **新增**:`tests/probes/test_qs_6yyk_10.py` —— 六个退役模块 `find_spec is None`、`LiveEngine.__init__`
  无 `policy`/`ac_batch`、costs 无三旧类;阳性对照钉住 `LiveEngine.tick` / `ProtectionManager` /
  cost 测量函数 / `ExecutionModel` / `strategy.exits`。(#683)
