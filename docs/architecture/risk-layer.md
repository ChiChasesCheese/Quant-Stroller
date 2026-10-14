# 5 · 风险层 F1–F5

> 这页讲一件事:按 [Citadel 方法论 PRD](../reference/factor-risk-model.md) 加的**因子风险 / 集成 / 归因 / 容量 / 瞬态因子**这一整层(F1–F5),是**怎么接进已有架构而几乎不动上层**的。用和 [seam 地图](index.md) 同一套词汇(模块 / 深 / 缝 / 删除测试)审它。配套:[设计哲学与 seam 地图](index.md) · [当前架构与数据流](data-flow.md) · [优化/高级架构](advanced.md)。
>
> API 速查:[因子风险模型](../reference/factor-risk-model.md) · [弱信号集成](../reference/signal-ensembling.md) · [实验框架(含容量/衰减)](../reference/experiment-framework.md)。

## 一句话

**这一层没有新引擎、没有新缝——它全部挂在两个既有的缝上:`SignalFn`(信号=权重面板)和 `construct=` 钩子(`ConstructFn`),再复用 `run_experiment` 闸门。** 所以它天然被截断闸验因果、被 DSR/PBO 验统计、被 Nautilus 验执行。价值在"加深":把"从一堆信号到一个能真跑的、只押特异风险的 book"这段复杂度,集中到几个窄接口背后。

## 它挂在哪条缝上

| 组件 | 类型(用 seam 词汇) | 挂点 |
|---|---|---|
| `style_exposures` / `sector_dummies`(F1) | **深模块**:接口 `(close[,volume]) -> {因子: 面板}`,背后藏滚动/回归/z-score/因果 | 纯函数,喂下面两者 |
| `FactorModel`(F1) | **深模块**:`fit/risk/decompose/covariance` 背后是逐日横截面回归 + `Σ=BFB'+D` | 被归因/优化/瞬态复用 |
| `factor_neutralize`(F1) | **适配器**:返回一个 `ConstructFn` | 既有的 `run_experiment(construct=)` 缝 |
| `optimize_portfolio`(F1) | 深模块:`inv(Σ)·alpha` 投影到中性子空间 | 产出权重面板 → `SignalFn` |
| `ensemble_signals`(F2) | 深模块:多信号面板 → 一个 book | 产出权重面板 → `SignalFn` |
| `attribute_pnl`(F3) | 深模块:复用 `FactorModel.B` + `factor_returns` | 事后分析,读 book + returns |
| `capacity`/`decay_gate`(F4) | 深模块 + 一个 `GateResult` | 和 DSR/PBO 并列在漏斗 |
| `propose_transient_factor`(F5) | 深模块:复用 `neutralize_panel` 取残差 | 产出新的暴露面板 → 回喂 `FactorModel` |

**删除测试**:删掉整层,`run_experiment` / 引擎 / 数据层**一行不改**照常跑——证明复杂度是被**集中**到这层、而非**挪进**上层。没有新缝出现,也印证了"挂在既有缝上"。

## 全 pipeline 设计图

```mermaid
flowchart TD
    DATA["PIT 数据层<br/>close / volume(survivorship-free)"] --> EXPO["F1 style_exposures / sector_dummies<br/>(因果, z-score)"]
    DATA --> SIGS["原始信号们<br/>momentum / reversal / value ...<br/>(各是一个权重面板 = SignalFn)"]
    EXPO --> FM["F1 FactorModel.fit<br/>B, F=cov(f), D"]

    SIGS --> ENS["F2 ensemble_signals<br/>按收益流协方差去相关合成"]
    ENS --> BOOK["一个 book(权重面板)"]

    FM -. exposures .-> NEUT["F1 factor_neutralize<br/>= ConstructFn"]
    BOOK --> RUNEXP
    NEUT -. construct= .-> RUNEXP

    subgraph GATE["run_experiment 闸门(既有 chokepoint)"]
        RUNEXP["组合 intended_signal = construct(signal(b), b)"] --> TRUNC["truncation(因果)"]
        TRUNC --> DSR["deflated_sharpe / PBO / data_quality"]
    end

    DSR --> DECAY["F4 decay_gate + capacity/turnover"]
    DSR --> ATTR["F3 attribute_pnl<br/>factor vs specific(复用 B)"]
    FM -. residuals .-> TRANS["F5 propose_transient_factor<br/>样本内 PCA + 样本外确认"]
    TRANS -. 新暴露回喂 .-> FM

    DECAY --> PROMO["promote 双闸(research AND execution)"]
    ATTR --> PROMO
```

## 为什么这样接是对的

- **不动引擎**:F1–F5 产出的都是"权重面板"或"`ConstructFn`",这正是 `run_experiment` 已经吃的两种东西。所以**两道闸(研究 + 执行)对这层免费复用**,不用为风险模型另写回测。参见 [数据流](data-flow.md) 的"横截面 chokepoint"。
- **因果由闸门兜底**:中性化 / 集成 / 暴露全部只用 `t` 及之前的数据(滚动窗 + shift + 逐日横截面),而 `construct=` 会被 truncation 闸连同信号一起验前瞻——**一个会偷看的风险层会像会偷看的信号一样被闸掉**。
- **复用而非重造**:F5 的取残差 = F1 的 `neutralize_panel`;F2/优化器的协方差收缩 = `portfolio/covariance.ledoit_wolf_cov`;F4 的容量 = `data/liquidity.dollar_volume`;F1 的 z-score = `alpha/features.cs_zscore`。新代码是"接进闸门的薄适配器 + 几个深核",符合"复用开源/既有、不造轮子"的纪律。

## 后续加深(留痕)

- ✅ **GLS 两遍拟合(已落地)**:`FactorModel.fit(method="gls")` 先 OLS 估特异方差、再按 1/特异方差 WLS 重拟合,异方差下把 `cov(f_hat)` 的 O(1/N) EIV 上偏显著压下(同方差下退化为 OLS)。是"加深"而非改接口(默认仍 OLS)。
- ✅ **约束优化器的联合约束(已落地,依赖轻)**:`optimize_portfolio(iters=N)` 用 POCS 交替投影让单票上限 ∩ 中性同时成立(`iters=0` 仍是原来的"中性精确 + 最后 clip")。真正的 cvxpy 联合不等式 QP(挂 `[opt]` 开关)留作可选未来项——刻意不引重依赖,符合本仓库"依赖轻"纪律。(2026-10 注:已以 `risk.optimize.constrained_mean_variance` 落地——换手预算 + 因子暴露盒,lazy-import cvxpy,`[opt]` extra,`qs-l5z`;默认路径仍是上面的 POCS。)
- 端到端示例:`research/citadel_pipeline_demo.py`(US 日线基线经 `CsvBarStore` 把 F1–F5 串起来跑;bars 已于 2026-07-11 迁出 git,现读 gitignored `.baseline_cache/`,需先 `ensure_remote_baseline()`)。
- ✅ **危机成本压力档(已落地,票 `qs-g7i`)**:`risk.crisis_cost` —— 点差乘数 1×/3×/10× ×
  `macro_risk_off_score`,对 promoted book 出一页压力报表;**不是杀闸**(与 capacity 同精神)。

## 定位与测试(2026-07-03 澄清)

F1–F5 **不只是实盘件,是研究+实盘两用**:研究期用它回答"这个 alpha 的收益里多少是风格暴露"(归因;中性化后 factor share≈0 就是验证)、容量上界、衰减速度;实盘期它出中性目标持仓。测试分三级:① 单元/合成数据(现有 tests 的契约测试);② 历史横截面上跑 `quant factor-report`,检查归因是否合理、优化器 book 是否真中性;③ **最真实的测试是 paper trading**——把风险层的 target book 接进 zz1000 emitter 同一条纸面流程,跑数月做 predicted vs realized 对账(`experiment/reconcile` 的方向)。**paper trading 就是风险层的 OOS**:promotion funnel 已是"研究→执行"两闸,风险层是第三层(组合),它的检验在部署线上。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [4 · 模块图](module-graph.md) |
| 下游 | [6 · Pod book](citadel-pod-book.md) · [因子风险 API](../reference/factor-risk-model.md) |
| 同域 | [7 · 研究纪律](citadel-research-and-sizing.md) · [CLI `factor-report`](../reference/capabilities.md) |
| ADR / concepts / deep | [因子与特异 alpha](../deep/factor-risk-and-idiosyncratic-alpha.md) · [多因子复盘](../concepts/quant-dev-multifactor-and-infra.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [日记 2026-07-07 F1–F5](../diary/2026-07-07.md)
- **源码:** [`src/quant/risk/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/risk) · 测 `tests/risk/`
- **外部:** Barra / Grinold-Kahn 风险模型入门;Menchero et al. 多因子归因
