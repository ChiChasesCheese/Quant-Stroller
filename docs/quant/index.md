# 0 · 给量化研究(总览)

这一轨讲怎么做**诚实的研究**:想法 → 信号 → 强制闸门 → PASS/REJECT,而不是被回测骗。propshop 口径:资金 <$0.5M,**REJECT 是交付物**;成本与手数不因小资金放宽。

## 研究管线(chokepoint)

```mermaid
flowchart LR
    B["bundle = {close, roe, …}<br/>(dates × tickers)"] --> S["signal_fn(bundle)<br/>→ 权重"]
    S --> G["run_experiment 闸门"]
    G --> V["verdict PASS/REJECT"]
    V --> L["ledger parquet<br/>跨运行记忆"]
    V --> P{"promote?"}
    P -->|"research AND execution"| C["confirmed"]
```

一切从 `signal_fn: dict[str,DataFrame] -> 权重面板`(横截面,多正空负)出发。单标的 `Strategy` 用 `strategy/adapter.py` 编译进同一条管线。入口:[1 · 跑一个实验](../guides/run-an-experiment.md);API:[实验框架](../reference/experiment-framework.md)。

**Confirmed = 双闸**:研究(VectorEngine 统计闸)**且**执行(Nautilus / `book_e2e`)。只有一边绿不算晋级。

## 按域导航(与站内 nav 同号)

| # | 页 | 一句话 |
|---|---|---|
| 1 | [跑一个实验](../guides/run-an-experiment.md) | signal → `run_experiment` → 读判决 |
| 2 | [Agent 自动接票](../guides/agent-ticket-workflow.md) | bd claim → worktree → PR → close |
| 3 | [Cloud Review 闭环](../guides/cloud-review-loop.md) | Bugbot/人类/CI → inbox → 合门 |
| 4 | [为什么回测会撒谎](../concepts/why-backtests-lie.md) | 前瞻 / 幸存者 / 成本 / 多重检验 |
| 5 | [多重检验](../concepts/multiple-testing.md) | DSR / PBO / 诚实 `n_trials` |
| 6 | [验证方法论](../reference/validation-methodology.md) | purged-CV → 成本 → regime → OOS |
| 7 | [指标](../reference/metrics.md) · [回测指标大全](../reference/backtest-metrics.md) | 公式 + 怎么读 |
| 8 | [实验框架 API](../reference/experiment-framework.md) · [API ref](../reference/api.md) | harness / mkdocstrings |
| 9 | [因子风险模型](../reference/factor-risk-model.md) · [弱信号集成](../reference/signal-ensembling.md) · [Alpha League](../reference/alpha-league.md) | `r=Bf+e` / IC 组合 / vault 低相关入口 |
| 10 | [策略家族图谱](../reference/strategy-families.md) | 拥挤度 + 实测判决 |
| 11 | [公开 alpha 库(归档)](../reference/public-alpha-libraries.md) | Alpha101/191/qlib;**OSAP 未接入** |
| 12 | [多空·中性·自融资](../concepts/long-short-and-neutral.md) | 组合约束语言 |
| 13 | [宏观状态与 sizing](../concepts/macro-regime-and-sizing.md) | 波动率定律,非牛熊择时 |
| 14 | [危机凸性 vs 做空溢价](../concepts/crisis-convexity-vs-short-premium.md) | lead/卫星分层尺 |
| 15 | [风险平价与全天候](../concepts/risk-parity-and-all-weather.md) · [多策略 pod](../concepts/citadel-multi-pod-platform.md) | 组合层心智 |
| 16 | [Scout 洞见管线](../concepts/video-scout-pipeline.md) | 视频/抖音 → beads |
| — | [深入理解](../deep/index.md) · [100 方向](../catalog/index.md) · [思路库](../ideas/index.md) · [playbook](../playbook.md) | 深读 / 学习目录 / 实测思路 |

## 闸门与验证检验

`run_experiment` **强制**(任一 FAIL = REJECT):前瞻 · 数据质量 · Deflated Sharpe(overlay 带 benchmark 时换成净增益闸;`overlay_claim="tail"` 走 `tail_gain_gate`)· trade_mode(传 `market=`)· 评分覆盖(声明 `target_events` 时);拥挤度 / realized beta / 融资披露只 WARN。PBO / CPCV / MinTRL 在验证阶段单独跑(`experiment/overfitting.py` · `splits.py` · `stats.py`),不在 harness 内杀闸。

| 检验 | 抓什么 | 何时 |
|---|---|---|
| **前瞻**(截断不变性) | 删 t 之后数据,`signal.loc[t]` 若变 = 偷看未来 | harness · FAIL |
| **数据质量** | 不可能收益等 | harness · FAIL |
| **Deflated Sharpe** | N 次试验后 Sharpe 还显著吗 | harness · FAIL |
| **trade_mode** | 禁空市场做多空? | harness(`market=`) · FAIL |
| **拥挤度** | family 是否人人都在做 | harness · WARN |
| **PBO / CPCV / MinTRL** | 过拟合分布 / 路径 / 样本长度 | 验证阶段 |

## 因子 → 信号 → 组合

| 环节 | 在哪 | 要点 |
|---|---|---|
| 公开因子库 | `alpha/library.py` | Alpha101 + GTJA191(via ta_cn);**不是** OSAP loader |
| 系统化特征 | `alpha/systematic.py` + `operators.py` | Alpha158 式模板×窗口 |
| 特征工程 | `alpha/features.py` | cs_zscore / neutralize / lag,全因果 |
| 信号组合 | `model/combine.py` | IC 加权 / 滚动 ridge |
| 组合构建 | `portfolio/` + `risk/` | vol-target / 风险平价 / MV / CVaR / 因子预算 / GP 动态交易 |
| 中央风控 | `portfolio/allocation.py` | Pod book:止损 + 按夏普分配 + 去相关 |
| 风险/容量 | `risk/` · `experiment/capacity.py` | F1–F5;`quant factor-report` |

## 诚实现状(2026-10)

- **无单因子可部署 alpha lead**。FX value / BAB / 横截面价量 / Alpha-Fleet 多数 pod 均为 REJECT 或证伪。
- **最新双闸 confirmed**:[A股股指期货贴水 roll-down](../ideas/cn-index-futures-basis.md)(qs-2ytu.4,PM 2026-10-13 裁决,见 `research/fleet/LOG.md`)—— 仅「IC 整手 + 510500 ETF 剩余」可部署书口径;它是**增强 beta**,不是中性 alpha。
- **现行最强组合叙事**:[多资产 book](../ideas/multi-asset-book.md)(OOS ~1.0,**DSR 未认证**——勿当 confirmed)。[跨资产趋势](../ideas/cross-asset-trend.md)研究闸 PASS 但未 confirmed,2010s 衰减,不进 dry-run。
- **宏观**:用于 sizing(VRP/波动),不用于收益择时。细节见研究总账。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [首页](../index.md) · [0 · 工程师入职](../engineer/index.md) |
| 下游 | [1 · 跑实验](../guides/run-an-experiment.md) · [研究总账](../research-log.md) |
| 同域 | [playbook](../playbook.md) · [能力速查](../reference/capabilities.md) |
| deep / ideas | [深入理解总览](../deep/index.md) · [想法库](../ideas/index.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · [验证方法论](../reference/validation-methodology.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`experiment/promotion.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/promotion.py) · [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
- **外部:** Bailey DSR/PBO;Harvey-Liu 多重检验
