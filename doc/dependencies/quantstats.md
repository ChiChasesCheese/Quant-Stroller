# quantstats

**官网**: https://github.com/ranaroussi/quantstats
**角色**: 给 equity 曲线生成漂亮的绩效报告(HTML)。

## 为什么选

- 一行生成 PDF/HTML 研究报告:Sharpe、Sortino、Calmar、Max DD、Win Rate、月度热力图 等
- 直接吃 pandas Series(日收益率),和 VectorBT / Backtrader 输出无缝

## 用在哪

当前未在代码里硬依赖,作为**可选研究工具**安装。典型用法:

```python
import quantstats as qs
returns = result.equity.pct_change().dropna()
qs.reports.html(returns, output="report.html")
qs.reports.metrics(returns, mode="full")
```

## 关键点

- **benchmark 对比**:`qs.reports.html(returns, benchmark="SPY")` 自动拉标普 500 比
- **中文字体缺失** 时用 matplotlib 的 rcParams 改
- **在 `pyproject.toml` 属于 `[backtest]` 可选组**,`uv sync --extra backtest` 带上
