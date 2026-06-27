# 和主流框架的差异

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

这些主流有、我们没有 —— 不是不能做,是还没做:

1. **实盘执行环**:LEAN/backtrader 有 `while True` 实时引擎、真实成交、券商心跳。我们 `execution/` 只有 `BrokerRouter` + `RiskManager` 零件,**没接成实时引擎**。
2. **组合优化器**:没有 cvxpy 式的均值-方差/风险预算优化。我们的"权重"是信号直接给的(等权/排序),不是优化出来的。
3. **风险模型**:没有因子协方差 / Barra 式风险归因。多空中性是靠构造,不是靠风险模型约束。
4. **真实成交模拟**:zipline/LEAN 有逐笔滑点+成交量份额模型。我们的成本是 turnover×bps(刚加了 realistic CostModel,但没有 fill 模拟)。
5. **特征/因子库**:qlib 的 Alpha158、zipline 的 Pipeline factors 是现成几百个因子。我们没有 —— 研究脚本各自手搓(这正是 [Factor 浅模块](seams.md) 的病根)。
6. **ML 模型集成**:qlib 有模型库 + 训练/推理 pipeline。我们的"拟合组合"(IC 加权/ridge)是研究脚本里临时写的,没有沉淀成模块。
7. **多资产复杂度**:期权/期货/多腿、公司行动大规模处理、交易日历框架 —— LEAN/zipline 成熟,我们浅。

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

## 这对"高级版本"意味着什么

不要去追 LEAN 的执行成熟度(那是另一个量级的工程,且不是我们的差异化)。**高级版本应该加深我们已经独特的那条线**:把横截面研究路径做成唯一的深核(而不是和择时引擎两套并行),把特征工程沉淀成深 Feature 模块,把 CostModel/风险约束作为闸门旁边的一等公民。具体见 [优化/高级架构](advanced.md)。
