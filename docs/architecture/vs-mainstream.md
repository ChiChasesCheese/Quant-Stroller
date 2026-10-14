# 9 · 与主流框架的差异

> 把这个仓库放进 zipline / backtrader / vectorbt / qlib / LEAN 的坐标系。诚实地说:**我们在执行和 ML 上比它们薄,但有一层它们几乎都没有的"反自欺"研究纪律。** 知道自己在坐标系的哪个位置,比假装全能重要。

## 主流框架速写(各自的灵魂)

| 框架 | 灵魂 | 强 | 弱 |
|---|---|---|---|
| **backtrader** | 事件驱动、单标的为中心 | 成熟、指标库、可接实盘 | 无横截面 pipeline、无研究纪律、维护放缓 |
| **zipline-reloaded** | 事件驱动 + **Pipeline**(横截面因子) | Pipeline 是真横截面、bundles/日历/滑点 | 美股为中心、PIT 基本面难、装起来重 |
| **vectorbt** | 向量化、极速参数扫 | 组合级、超快 hyperparameter 搜索 | 容易过拟合(给你无限扫的自由)、无纪律 |
| **qlib(微软)** | **ML 优先**的量化平台 | Alpha158/360 特征集、模型库(GBDT/NN)、PIT-ish 数据、成本模型、在线服务 | 重、ML 框架味浓、上手陡 |
| **QuantConnect LEAN** | 生产级全栈引擎 | 实盘+回测、多资产、期权期货、券商接入 | C# 内核、巨大、研究迭代不轻 |
| **配套**:Alphalens(因子分析)、pyfolio(tearsheet)、bt | 分析/展示 | 漂亮的因子/绩效报告 | **只分析、不 gate** |

## 我们**缺**什么(诚实清单)

这些主流有、我们仍薄 —— 不是不能做,是还没做重:

1. **实盘执行环**:LEAN/backtrader 有 `while True` 实时引擎、真实成交、券商心跳。我们 `LiveEngine` 仍是一次 reconcile tick;外环 while/cron + 成交持久化已由 `LiveHeartbeat` + `TradeDB` 补上(G1.5/`qs-1yp.3`,propshop 级 sqlite,非 LEAN 全栈)。事件驱动实盘路线走 Nautilus `TradingNode`(ADR-0008/0010):`execution/trading_node.py`(sandbox 撮合环)+ `execution/ib_node.py`(IBKR 原生适配器,经 `live_arming` 单一 fail-closed 门)——管线已在,但仍是 propshop 级,非 LEAN 全栈。
2. **完整 QP 优化器**:默认 dependency-light——`risk/optimize.py` 的 `optimize_portfolio` 用 POCS 交替投影近似"中性 + 仓位封顶"联解;cvxpy 联合不等式 QP 只有 `constrained_mean_variance`(换手预算 / 因子暴露盒,挂可选 `[opt]` extra,`qs-l5z`),**不是**默认路径,也没有 LEAN/qlib 级通用约束优化框架。
3. **逐笔成交微结构**:`NautilusEngine` 给事件驱动真实成交/滑点/佣金,向量引擎用 turnover×bps + Corwin-Schultz/sqrt-impact 成本;但都**没有 zipline/LEAN 的成交量份额 / 队列位置**撮合模型。
4. **ML 模型库**:`model/combine.py` 有 IC 加权 / rolling ridge(CLI `factor-report` 驱动),但**没有 qlib 式 GBDT/NN 模型库 + 训练/推理 pipeline**。
5. **多资产复杂度**:期权/期货/多腿、大规模公司行动、交易日历框架 —— LEAN/zipline 成熟,我们浅。

> **近期已补齐**(曾在此清单):**风险模型层**(`risk/factor_model.py` BARRA 式因子协方差 Σ=BFB'+D、`risk/attribution.py` 因子/特异 PnL 归因、`risk/neutralize.py` 多因子中性作为 `construct=` 钩子);**组合优化器**(`portfolio/construction.py` 解析 mean-variance / min-variance / risk_parity / risk_budget + `risk/optimize.py` 风险模型感知优化);**因子库**(`alpha/library.py` 把 WorldQuant 101 + GTJA 191 收进一个 `FactorSpec` 注册表,`alpha/operators.py` 算子词汇,`alpha/features.py` 深 Feature 模块)。缺口从"完全没有"收窄为"不如 LEAN/qlib 重"。

## 我们**有**、主流大多**没有**的(差异化)

这是这个仓库真正不同的地方 —— 一层"你没法骗自己"的机器:

1. **`run_experiment` 强制 chokepoint + 内建反过拟合闸门**:
   - `truncation_invariance` —— **机械地**抓前瞻(截断未来重算信号,变了就 FAIL),不靠人自觉。
   - `deflated_sharpe` —— **多重检验 haircut**(Bailey-López de Prado);你扫了 N 次,它替你折扣运气。
   - purged+embargo 5 折 OOS、`crowding_warn`(读 ledger)。
   - **对比**:vectorbt 给你无限扫参数的自由却不拦你;Alphalens/pyfolio 只**分析**不**gate**;qlib 有回测但没把 DSR/多重检验做成必经闸门。**"工具帮你过拟合" vs "框架拦住你过拟合" —— 这是我们和它们最本质的差异。**
2. **PIT 基本面作为一等 typed family**:EDGAR companyfacts、as-reported 多版本、filed_date 对齐。多数零售框架根本不做 PIT 基本面;zipline 做得吃力;qlib PIT-ish。
3. **跨运行 ledger = 机构记忆**:每个实验的 verdict 落 parquet,`crowding` 闸门读它 —— **防止团队反复"发现"同一个死因子**。主流框架没有这个概念。
4. **去幸存者偏差的 PIT S&P 500 universe** 内建(含退市死票)。

## 坐标定位(一句话)

```mermaid
quadrantChart
    title 研究纪律 vs 执行成熟度
    x-axis 执行薄 --> 执行成熟
    y-axis 纪律弱 --> 纪律强
    quadrant-1 "理想(无人完全到达)"
    quadrant-2 "我们在这"
    quadrant-3 "裸回测脚本"
    quadrant-4 "生产引擎"
    "本仓库": [0.25, 0.85]
    "LEAN": [0.95, 0.35]
    "backtrader": [0.75, 0.2]
    "zipline": [0.6, 0.45]
    "vectorbt": [0.5, 0.15]
    "qlib": [0.55, 0.6]
```

**我们最像**:"zipline Pipeline(横截面)+ Alphalens(因子分析)+ 一个它们都没有的多重检验闸门",但**减去**成熟执行。

## 2026 AI / agent 栈(再加一根坐标轴)

2026 生产默认偏 **LangGraph 式状态机**(显式边、checkpoint、HITL、可回放);CrewAI/AutoGen 偏原型对话。金融侧也有「agent council + 硬风控闸」一类开源拼盘,但多数**没有**把 DSR/截断/ledger 做成必经判决。

| 他们常见 | 我们已有 | 我们仍缺(有票) |
|---|---|---|
| LLM 编排研究对话 | scout→triage→bd;jungle LLM/mutation proposer | 无人值守 propose→gate→mutate 已落地(`run_autoloop`,`qs-1yp.4` 已关) |
| 状态机 / HITL | durable `research_loop` checkpoint(ADR-0007)+ beads lease | jungle/triage 无人值守挂载已落地(`qs-1yp.4`/`qs-1yp.5` 已关) |
| 内嵌助手 UI | desk DecayReport / insights 只读 | triage/jungle/promote 漏斗投影已落地(`/reports/research-os`,票 `qs-1yp.21`) |
| qlib / RD-Agent 挖矿 | `qlib_lab` + `vault_gate`;P3 无人值守进 ledger 已落地(`qs-1yp.22` 已关) | RD-Agent(Q) 接入评估(`qs-g6c`,open) |

**铁律**:LLM/agent 只做提案与编排;PASS/REJECT 只认 `run_experiment` / ledger / promote。完整差距与分组票见 [HF×AI 架构差距总计划](hf-ai-gap-plan.md)(epic `qs-1yp`)。

## 这对"高级版本"意味着什么

不要去追 LEAN 的执行成熟度(那是另一个量级的工程,且不是我们的差异化)。**继续加深已独特的线**:横截面研究路径已是深核(`strategy/adapter.py` 桥接)、`alpha/features.py`、风险模型/`construct=` 钩子、**pod `allocate` + `gate_book` + `reconcile`/`DecayMonitor` 已落地**。仍薄:常驻实时环、qlib 级 ML 训练库。(cvxpy 换手约束 QP `qs-l5z`、incubation→reconcile 闭环常态化 `qs-av1` 均已关闭。)见 [12 · 高级架构](advanced.md) · [8 · 蓝图 PRD](citadel-framework-prd.md)。

引擎怎么和本仓研究闸 / dry-run / live 分工、vectorbt 为何不回归、Nautilus 监控怎么挂——见
[14 · vectorbt / Nautilus 与本仓引擎搭配](vectorbt-nautilus-and-our-engines.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [0 · 入职](../engineer/index.md) |
| 下游 | [10 · 借鉴 freqtrade](borrowing-from-freqtrade.md) · [11 · 全对照](freqtrade-full-comparison.md) |
| 同域 | [12 · 高级](advanced.md) · [3 · 扩展缝](seams.md) · [14 · vectorbt/Nautilus](vectorbt-nautilus-and-our-engines.md) |
| ADR / concepts / deep | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [实验框架](../reference/experiment-framework.md)
- **源码:** [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py) · [`execution/engine.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/execution/engine.py)
- **外部:** Bailey & López de Prado DSR/PBO;对比阅读 LEAN/qlib 文档时只借结构、勿降本仓闸门
