## 2026-08-18 · 策略 zoo 迁出 src(qs-6yyk.14,#693)

- **重构**:`PortfolioStrategy` ABC(0 生产子类)+ 9 个从未过闸的子类(cs_momentum /
  dual_momentum / dual_momentum_v2 / momentum_tilted_rp / topk_momentum_rp /
  trend_following / risk_parity / universal_rp / regime.HedgedStrategy)+ `grid.py`
  (`GridStrategy`,引擎 3553c178 已退役,0 引用)全部从 `src/quant/strategy/` 迁到
  `research/strategies/`。`regime.py` 的 helper(`apply_vol_target` / `realized_vol` /
  `ma_crossover_regime`)审计后发现只被本次一并迁走的策略消费,整文件随
  `HedgedStrategy` 一起迁。`adapter.py::portfolio_signal_fn` 迁到
  `research/strategies/adapter.py`(唯一消费者是被迁的 `PortfolioStrategy` 桥测试);
  `strategy_signal_fn` / `position_from_signal`(sma_crossover 走的路径)留在 src。(#693)
- **重构**:已 REJECT 的 `bb_reversion.py`(REJECT×1)、`overnight_anomaly.py`、
  `relief_gated_rotation.py`(REJECT×12)、`research_adapter.py`(src 调用 0)同批迁出。
  研究脚本(`research/strategy_gated_e2e.py`、`research/bb_reversion_backtest.py`、
  `research/pods/podC_relief_rotation/eval.py`)的导入随之改指 `research.strategies.*`。
  研究代码按惯例不带测试:`tests/strategy/test_bb_reversion.py`、
  `test_portfolio_strategy_contract.py`、`test_research_conforms.py`、
  `tests/test_relief_gated_rotation.py` 删除;`tests/alpha/test_overnight_anomaly.py`
  / `tests/strategy/test_strategy_adapter.py` 拆分,只留 kept-src 部分;
  `tests/strategy/test_event_window_parity.py` 里对 `event_window.verify_parity`
  的路径依赖测试换成一个自包含的合成 max-hold 策略,不再依赖被迁的 `BBReversion`。(#693)
- **依据**:审计脚本 `strat_refs.py`(`src_nonstrat=0` / `cli=0` / `config=0`)+ ledger
  查询无一个 family 命中;`quant backtest --strategy` 只认 `sma_crossover`;
  `BOOK_REGISTRY` 三本 book(`papertrack/books.py` / `cn_pead.py`)内联自己的权重函数,
  确认不引用任何被迁类。探针 `tests/probes/test_qs_6yyk_14.py`(红→绿)。(#693)
