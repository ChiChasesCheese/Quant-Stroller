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
- **新增**:`tests/probes/test_qs_6yyk_10.py` —— 六个退役模块 `find_spec is None`、`LiveEngine.__init__`
  无 `policy`/`ac_batch`、costs 无三旧类;阳性对照钉住 `LiveEngine.tick` / `ProtectionManager` /
  cost 测量函数 / `ExecutionModel` / `strategy.exits`。(#683)
