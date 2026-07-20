# 日内策略双引擎对照报告

_由 `research/intraday_strategy_report.py` 自动生成（SMA 10/30，5m，约 30d）。引擎合并后重跑刷新。**不要手改数字表。**_

同一策略过 **两道正典引擎** —— 向量研究引擎（`VectorEngine(session_aware=True)`）与 **NautilusEngine** e2e —— 两侧统一 **10 bps taker** 才可比。Sharpe 按日重采样（年化 365），避免 bar 级 √(bars/yr) 吓人的量级。单窗对照，**不是**边缘宣称。

| pair | bars | research Sharpe (daily) | e2e Sharpe (daily) | e2e MaxDD | e2e total |
|---|---|---|---|---|---|
| crypto.spot.BTC/USDT | 8226 | -16.15 | -16.36 | -38.2% | -37.9% |
| crypto.spot.ETH/USDT | 8512 | -9.32 | -1.14 | -13.0% | -5.5% |

引擎：`quant.backtest.engine_for('research')` = VectorEngine（purged-CV/DSR/PBO）；`engine_for('e2e')` = NautilusEngine。策略 **confirmed** 仅当两侧都过（`quant.experiment.promote`）。

**诚实读法：** 5m 上 10/30 SMA 日约 5 次双边；10 bps/fill 下结果被**成本主导**——双闸一致亏损。早期草稿曾用 2 bps 向量地板 vs 场所 10 bps，制造假分歧；成本对齐后两闸才可比。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** 自动生成表体勿手改;导读见页首
