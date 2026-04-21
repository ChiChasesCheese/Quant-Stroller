# backtrader

**官网**: https://www.backtrader.com/
**角色**: 事件驱动回测框架。

## 为什么选

- 老牌生态,2015+ 活到现在,文档 / 示例 / 社区问答巨多
- **事件驱动**:一根 bar 一根 bar 推进,能还原滑点、限价单未成、部分成交等真实行为
- 支持多数据源、多资产、多策略组合
- 生成的净值曲线可直接画图

## 用在哪

**`src/quant/backtest/bt_engine.py`**:
- `BTEngine(init_cash).run(bars, strategy)` 统一入口
- 定义 `SignalFeed`:一个自定义 PandasData 子类,读 `entries / exits` 两列(来自 `Strategy.generate_signals`)
- 用 `bt.Cerebro()` 装配:加 feed、加 `SignalStrategy`、设 broker cash / commission
- 跑完取 `cerebro.runstrats[0][0].analyzers.timereturn.get_analysis()` 变成 equity series
- 调 `metrics.py` 算 sharpe / max_drawdown 等

## 关键点

- **和 VectorBT 对比**:BT 慢但真实,VBT 快但向量化(看不清单笔成交细节)
- **不适合扫参**:扫 1000 组参数用 VectorBT
- **适合最终验证**:选定参数后用 BT 跑一遍,看策略能否撑住 commissio 和 slippage
- **numpy < 2.0 是硬约束**:backtrader 对 numpy 2.x 不兼容
