# vectorbt

**官网**: https://vectorbt.dev/
**角色**: 向量化回测引擎,用 NumPy + Numba 加速。

## 为什么选

- **极快**:毫秒级跑一组,秒级扫数千组参数
- 天然适合"扫 fast/slow 组合"这种网格
- 产出的 Portfolio 对象自带绩效统计 + 交互式图表
- 和 pandas 无缝(输入输出都是 Series / DataFrame)

## 用在哪

**`src/quant/backtest/vbt_engine.py`**:
- `VBTEngine(init_cash).run(bars, strategy)`
- 内部用 `vbt.Portfolio.from_signals(close, entries, exits, init_cash, fees)`
- 返回 `BacktestResult(equity=portfolio.value(), trades=portfolio.trades.records_readable)`

## 关键点

- **和 Backtrader 对比**:VBT 快但抽象,BT 慢但真实。两者用同一个 `Strategy`
- **扫参**:直接传 2D 信号矩阵,每列一组参数,一次性跑完
- **Numba 编译**:首次调用慢(JIT 编译),之后飞快。测试里会感觉到首 run 多几秒
- **numpy < 2.0 是硬约束**
- **社区版 vs PRO**:社区 `vectorbt` 免费功能够用,PRO 版才有完整 VectorBT Pro 功能(本项目不依赖 PRO)
