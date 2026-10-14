# Quant 框架手册

多市场量化研究框架:主流库之上的薄胶水 + **反自欺研究纪律**。每个策略必须穿过
`run_experiment` 统计闸门(purged-CV / Deflated Sharpe / PBO / 前瞻检测),再过真实撮合闸,
两闸都过才算 confirmed。

**核心命题**:大多数"看起来能赚"的策略是偏差或过拟合幻觉。重点不是找圣杯,而是**严格地不让自己被骗**;钱在正交 sleeve 的组合里,不在两千个未测公式里。

## 阅读路径(研报 / textbook)

| 顺序 | 读什么 | 得到什么 |
|---|---|---|
| 1 | [策略总纲(Playbook)](playbook.md) | 作战思想、诚实 sleeve 清单、天花板 |
| 2 | [研究总账](research-log.md) | 试过什么、数字、证伪 |
| 3 | [策略思路库](ideas/index.md) | 每条方向:机制 · 谁亏 · 实测 |
| 4 | [100 个量化方向](catalog/index.md) | 家族方法论课(学习地图,非成绩单) |
| 5 | [给量化研究](quant/index.md) / [给工程师](engineer/index.md) | 闸门 API · 架构缝 |

新人先跑 [快速开始](getting-started.md);概念查 [术语表](reference/glossary.md);agent 纪律见 [给 Agent](for-agents.md)。

## 能力矩阵

| 维度 | 现状 |
|---|---|
| **市场** | `us.stock` / `fx.spot` / `crypto.spot`(默认 fornax raw,EODHD 归档;Yahoo/CCXT 仅 opt-in(`--exchange <venue>`))· `crypto.perp`(ccxt)· `cn.stock`(fornax jqdata,5511 只后复权 + PIT)· `cn.futures`(fornax jqdata,CFFEX 股指期货)· IBKR forex 存档(显式 `IbForexSource`)· 全球股票 / 商品(fornax `.npz` + `NpzMatrixSource`)· Polymarket |
| **数据** | fornax SOT · raw→bars→panel · `load_bars` cache-first · `audit_*` · 跨源对账 · warehouse 状态页 · PIT 基本面/宏观/情绪 |
| **研究引擎** | `VectorEngine` —— purged/embargo + 统计闸(`session_aware=True` 日内) |
| **执行引擎** | `NautilusEngine` / `BookNautilusEngine` —— 事件驱动撮合(`nautilus_trader` 核心硬依赖,ADR-0010);book 级经 `quant.experiment.book_e2e` |
| **统计闸门** | 前瞻(截断不变性)· 数据质量 · Deflated Sharpe(多重检验 haircut)· PBO · CPCV · Minimum Track Record Length · 拥挤度 |
| **组合/风控** | 因子风险模型 + 归因 · Black-Litterman · 风险预算 · 最小方差/最大分散 · Pod book(中央两层回撤止损 + 按夏普分配 + 去相关 + 封顶) |
| **市场结构** | `MarketStructure`:T+1 / 涨跌停 / 无做空(A 股),因果施加;`trade_mode` 闸拦下不可交易的方向 |

## 判决即真相

框架自带一本诚实的实验账本(`quant scoreboard`)。绝大多数单因子在净成本后 **REJECT**——这是特性不是 bug:[策略家族图谱](reference/strategy-families.md) 把 50+ 实验的判决画成地图;[策略思路库](ideas/index.md) 里最强的多资产组合 book OOS Sharpe ≈ 0.97 且抗危机。

## 相关页面

| 方向 | 页面 |
|---|---|
| 下游 | [快速开始](getting-started.md) · [0 · 工程师入职](engineer/index.md) · [量化研究总览](quant/index.md) |
| 同域 | [能力速查](reference/capabilities.md) · [更新日志](changelog.md) |
| ADR / concepts / deep | [架构概念版](concepts/architecture-and-data-flow.md) · [for-agents](for-agents.md) |

## 深入阅读 / 学习 / 拓展

- **站内必读路径:** 入职 0→1→2→3 → 跑一个实验 → 能力速查
- **源码:** 根 [`CLAUDE.md`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/CLAUDE.md) · [`CONTEXT.md`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/CONTEXT.md)
