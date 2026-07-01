# Quant 框架手册

多市场量化研究框架:主流库(yfinance / ccxt / NautilusTrader / DuckDB / Prefect)之上的一层薄胶水,把它们焊在几条稳定的缝上——换任何一个实现,上层不动。差异化不在重造轮子,而在一层主流库都没有的**反自欺研究纪律**:每个策略必须穿过 `run_experiment` 的统计闸门(purged-CV / Deflated Sharpe / PBO / 前瞻检测),再过一道真实撮合闸门,两闸都过才算 confirmed。

**核心命题**:大多数"看起来能赚"的策略是数据偏差或过拟合造成的幻觉。框架的重点不是找策略,而是**严格地不让自己被骗**。

## 两轨文档(按角色进)

| 你是 | 进这里 | 讲什么 |
|---|---|---|
| **工程 / 平台** | [给工程师](engineer/index.md) | 五层架构、四大扩展缝(ABC)、如何加数据源/策略/券商、双引擎、Pod book 中央风控、测试架构、API/类定义 |
| **量化研究** | [给量化研究](quant/index.md) | `run_experiment` 与四道闸门、验证方法论、绩效指标、因子/组合构建、策略家族图谱、100 方向目录 |
| **看结果** | [策略思路库](ideas/index.md) | 每个跑过的思路:机制、数学、谁在另一边亏、净成本后实测判决 |
| **AI agent** | [给 Agent](for-agents.md) | 纪律、强制闸门、不踩坑 |

新人先跑 [快速开始](getting-started.md);概念不清查 [术语表](reference/glossary.md)。

## 能力矩阵

| 维度 | 现状 |
|---|---|
| **市场** | `us.stock`(Yahoo/yfinance)· `crypto.spot`(ccxt,默认 okx)· `cn.stock`(fornax jqdata,5511 只后复权 + PIT)· `fx.spot` / 全球股票 / 商品(fornax `.npz` + `NpzMatrixSource`) |
| **数据** | `load_bars` cache-first(只补缺口)· `BarStore` 三后端(DuckDB/CSV/Parquet)· `audit_bars` 质量闸 · PIT 基本面 · 宏观层(收益率/VIX/DXY/信用) |
| **研究引擎** | `VectorEngine` —— 向量化 purged/embargo,统计闸门的家(`session_aware=True` 跑日内) |
| **执行引擎** | `NautilusEngine` —— 事件驱动、真实撮合/滑点/佣金(`[nautilus]` extra) |
| **统计闸门** | 前瞻(截断不变性)· 数据质量 · Deflated Sharpe(多重检验 haircut)· PBO · CPCV · Minimum Track Record Length · 拥挤度 |
| **组合/风控** | 因子风险模型 + 归因 · Black-Litterman · 风险预算 · 最小方差/最大分散 · Pod book(中央两层回撤止损 + 按夏普分配 + 去相关 + 封顶) |
| **市场结构** | `MarketStructure`:T+1 / 涨跌停 / 无做空(A 股),因果施加;`trade_mode` 闸拦下不可交易的方向 |

## 判决即真相

框架自带一本诚实的实验账本(`quant scoreboard`)。绝大多数单因子在净成本后 **REJECT**——这是特性不是 bug:[策略家族图谱](reference/strategy-families.md) 把 50+ 实验的判决画成地图;[策略思路库](ideas/index.md) 里最强的多资产组合 book OOS Sharpe ≈ 0.97 且抗危机。
