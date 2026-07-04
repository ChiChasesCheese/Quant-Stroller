# 给量化研究

这一轨讲怎么做**诚实的研究**:把想法编成信号,过强制闸门,拿到 PASS/REJECT 判决,而不是被回测骗。

## 研究管线(chokepoint)

```mermaid
flowchart LR
    B["bundle = {close, roe, ...}<br/>(dates × tickers)"] --> S["signal_fn(bundle)<br/>→ 权重"]
    S --> G["run_experiment 闸门"]
    G --> V["verdict PASS/REJECT"]
    V --> L["ledger(parquet,跨运行记忆)"]
```

一切从 `signal_fn: dict[str,DataFrame] -> 权重面板`(横截面,多正空负)出发。单标的 `Strategy` 用 `strategy/adapter.py` 编译进同一条管线。入口:[跑一个实验](../guides/run-an-experiment.md);API 全参:[实验框架 API](../reference/experiment-framework.md)。

## 闸门与验证检验

`run_experiment` 内**强制执行**(任一 FAIL = REJECT):前瞻 · 数据质量 · Deflated Sharpe · trade_mode;拥挤度是 WARN(advisory)。PBO / CPCV / MinTRL 是过闸后在**验证阶段**单独跑的方法论工具(`experiment/overfitting.py` · `splits.py` · `stats.py`),不在 harness 里。

| 检验 | 抓什么 | 数学 | 何时 |
|---|---|---|---|
| **前瞻**(截断不变性) | 删掉 t 之后的数据,`signal.loc[t]` 若变 = 偷看未来 | 机械重算比对 | run_experiment · FAIL |
| **数据质量** | `\|return\| > 100%` 的不可能收益(更全的日历缺口>25%/腐坏源见回测前的 `audit_bars`) | `data_quality_gate` | run_experiment · FAIL |
| **Deflated Sharpe** | 试了 N 个配置后,这个 Sharpe 还显著吗 | DSR:按试验次数 haircut | run_experiment · FAIL |
| **trade_mode** | 在禁空市场做多空?提前 FAIL | `MarketStructure.supports` | run_experiment(`market=`)· FAIL |
| **拥挤度** | 这个 family 是不是人人都在做 | ledger 跨运行记忆 | run_experiment · WARN |
| **PBO** | 样本内最优在样本外还最优吗 | 组合对称交叉验证 | 验证阶段 |
| **CPCV** | 把 purged 划分重构成 Sharpe 分布 | 路径重构 | 验证阶段 |
| **MinTRL** | 要多长 track record 才能相信这个 Sharpe | PSR 反解样本长度 | 验证阶段 |

为什么必须有这些:[为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md)。

## 验证方法论 & 接受标准

purged/embargo CV → 成本稳健 → regime 覆盖 → OOS 分布。**接受门槛:净成本后 OOS Sharpe ≥ 0.5**(单腿单名不算数,那是选择偏差)。完整流程 + 判据:[验证方法论](../reference/validation-methodology.md)。绩效指标公式与直觉:[指标](../reference/metrics.md) · [回测与绩效指标大全](../reference/backtest-metrics.md)。

## 因子 → 信号 → 组合

| 环节 | 在哪 | 要点 |
|---|---|---|
| 公开因子库 | `alpha/library.py` | **全量 Alpha101 + GTJA191**(via ta_cn, MIT),FactorSpec 带来源 tag,`compute_library` 批算;归档见 [公开 alpha 因子库](../reference/public-alpha-libraries.md) |
| 系统化特征 | `alpha/systematic.py` + `alpha/operators.py` | Alpha158 式模板×窗口 64 特征;因果算子原语 |
| 特征工程 | `alpha/features.py` | cs_zscore / rank / neutralize / winsorize / lag,全因果 |
| 信号组合 | `model/combine.py` | IC 加权 / 滚动 ridge(截断不变) |
| 组合构建 | `portfolio/construction.py` | vol-target / 风险平价 / 均值方差 / 换手混合 |
| 中央风控 | `portfolio/allocation.py` | Pod book:回撤止损 + 按夏普分配 + 去相关 + 封顶 |
| 风险模型/归因 | `risk/` + `experiment/capacity.py` | 因子风险模型 `r=Bf+e` · 多因子中性化(`construct=` 钩子)· factor-vs-specific PnL 归因 · 容量/换手/衰减 deployability;`quant factor-report` 在 baseline 无网络跑通 |

零基础到组合的路径:[从想法到信号](../deep/signal-engineering.md) · [alpha 从哪来又为什么消失](../deep/where-alpha-comes-from.md) · [多空·中性·自融资](../concepts/long-short-and-neutral.md) · [多策略平台(pod 机制)](../concepts/citadel-multi-pod-platform.md)。

## 仓位与宏观

宏观状态是**跨市场波动率定律,不是牛熊择时**——用于 sizing 不用于择时(VRP>0 是唯一能用的降险 overlay)。[宏观状态与仓位管理](../concepts/macro-regime-and-sizing.md) · [危机凸性 vs 做空溢价](../concepts/crisis-convexity-vs-short-premium.md) · [风险平价与全天候(桥水)](../concepts/risk-parity-and-all-weather.md)。

## 策略地图与结果

- [策略家族图谱](../reference/strategy-families.md) —— 50+ 实验的机制 + 数学 + 谁在另一边亏 + 实测判决
- [100 个量化方向(学习目录)](../catalog/index.md) —— 12 个因子家族的方法论目录
- [策略思路库](../ideas/index.md) —— 每个跑过的思路从零讲解,最强的多资产组合 book OOS Sharpe ≈ 0.97
- [策略与组合思路(总纲)](../playbook.md) —— 顶层导航

## 深入

[策略风格的光谱](../deep/strategy-styles.md) · [交易成本与价格的真相](../deep/costs-and-prices.md) · [参数、超参与过拟合的边界](../deep/parameters-and-hyperopt.md) · [慢定方向 + 快做日内](../deep/slow-fast-layering.md) · [深入理解 quant 总览](../deep/index.md)
