# 验证方法论

**怎么验证一个策略才不算自欺**——`run_experiment` 强制执行的那套协议,区分"玩具回测"和"工业级研究"。配合 [为什么回测会撒谎](../concepts/why-backtests-lie.md)。

## 黄金法则:样本内调参,样本外检验

任何在 in-sample(训练集)上调过的参数,**必须**有一段没碰过的 out-of-sample(OOS)来检验。否则你只是在拟合历史噪音。

## 1. Walk-Forward(滚动前向验证)

不只是一次切 70/30,而是**多次滚动**,模拟"随时间推移、用过去训练、在未来检验":

- **70/30**:前 70% 训练、后 30% OOS。报一次。
- **5-fold expanding window**:训练窗口逐步扩张,每次在紧接的下一段 OOS。报**每个 fold 的 Sharpe**,并**单独标出最差 fold**。
- **为什么报最差 fold**:均值/中位数会掩盖离散。一个策略 5 fold 是 `[2.0, -0.5, 1.8, -0.3, 1.5]` 均值 0.9 看着好,但最差 -0.5 说明它在某些时期会爆 → 不可信。本框架要求**最差 fold ≥ 0**。

## 2. Purged + Embargoed CV(防边界泄漏)

普通 walk-forward 在训练/测试**边界**有泄漏:特征用 trailing 窗口(如 252 日),会跨过边界偷看测试集的数据。修法(López de Prado):

- **Purge(清除)**:剔除训练集里"标签窗口与测试集重叠"的样本。
- **Embargo(禁运)**:在每个测试 fold **前**留一段间隔,大小 = 策略声明的 $\max(\text{lookback}, \text{holding})$。

代码:`quant.experiment.splits.purged_embargo_split`。策略要声明自己的回看/持有期,框架据此自动算 embargo。

## 3. 防前瞻:截断不变性(机制,不靠信任)

`run_experiment` 自己把数据截断到 $t$、重算你的信号,跟全样本版对拍。**一旦信号因为"未来 bar 被删"而变化 → FAIL。** 这把 lookahead 用机制抓死。代码:`truncation_invariance_gate`。

**qs-owbg(2026-07-21):按 `holding` 扫一整个再平衡周期,不再靠单一边界撞运气。** 月频再平衡
+ ffill 的组合非再平衡日只是复制上一次决策,固定截 20 bar 只有约 1/holding 的相位概率抓到前视
(审计复现 5 bar 前视仅 5/21 命中);把 `truncate` 的边界改为在 `[truncate, truncate+holding)`
内扫描、任一边界命中即 FAIL,与相位无关(实测每种泄漏深度 21/21 全部抓到)。`run_experiment` 已
要求每次调用声明 `holding=`(供 embargo 用),现在同一个值也驱动这个扫描,调用方无需新增参数。
`holding=1`(未声明/日频)与修复前字节级相同。

## 4. 成本稳健性:2× 成本下重跑

交易成本:按市场取**实测** `cost_profile`(`quant.core.cost_model`,`market_data/reference/cost_profiles.csv`;单边 aggressive/central/conservative,us ≈1/3/10、cn ≈10/20/45、crypto ≈3/12/20、fx ≈1/2/5 bps),`run_experiment(market=...)` 默认收市场 yaml 的 `default_scenario`(现均为 central);未给 market 才回落学术口径 5bps。然后在 **2× 成本**下重跑,边际必须仍存活 —— 不能成本一翻倍就归零。短周期/高换手策略(反转)对此尤其脆弱。2× 成本是研究协议,**不是** `run_experiment` 内置闸门:由研究者以 `fee_bps=` / `cost_scenario=` 另跑一行入账。

## 5. 参数稳定性

试 **≥3 组邻近参数**,最优 vs 邻近的 Sharpe 偏离 **≤ 30%**。如果 lookback 从 20 改到 25 Sharpe 就腰斩,说明你挑了个运气尖峰,样本外必崩。网格扫参(`quant.experiment.search`)会附一个 **`plateau`** 诊断闸(最优格 Chebyshev-1 邻居平均 Sharpe ÷ 最优 Sharpe,< 0.5 记 WARN,只报告不参与判决,入 ledger `gate_plateau`)。

## 6. Regime 分解(分时期看)

分别报这些压力/不同时期的表现:
- **2008 GFC**(金融危机)
- **2020 COVID**
- **2022 加息熊**
- 平稳上涨期

如果你的卖点是"抗跌/危机 alpha",那 2008/2022 **必须是实测正贡献**,而不是"如实报告其为负"。本仓库的 BAB/VRP 都死在这一条(三压力 regime 全负)。

### 6.1 先确认目标事件在**评分窗**里(qs-qqk)

**面板跨度 ≠ 评分跨度。** `purged_embargo_split` 的测试折按设计只铺序列**后半段**
(`test_starts = linspace(n // 2, n, ...)`),所以一个 2004→2026 的美股面板,OOS 实际上只有
2015→2026——**2008 GFC 从未被评分**。压力表里 `gfc_2008` 恒为 `n/a`,而 `n/a` 和"这段根本不在
数据里"长得一模一样;PR #399 第一版报告就是把面板范围读成了评分范围。

做危机/顶部类研究,动手前按这个顺序走:

1. **先声明目标事件**,别等跑完再看压力表。`run_experiment(..., target_events=["gfc_2008"])`
   接受 `DEFAULT_REGIMES` 里的名字,或显式的 `{"nasdaq_top_2021": ("2021-11-01", "2022-01-31")}`
   窗口(逃顶类研究打的往往不是那三个经典危机)。
2. **目标事件落在训练半区 = FAIL。** `scoring_coverage_gate` 会把实验判成 REJECT,并区分
   `train half`(数据在、切分没测到 → **改切面板**或换切分)与 `outside panel`(数据压根不在
   → 另一个问题)。不声明目标事件不受影响(显式 OK),只是 `oos_start`/`oos_end` 照样入账。
3. **改切面板**是标准解:把面板起点往前挪,让目标顶落进后半段。例:1998→2009 的面板,2008 就
   在评分窗内。
4. **读压力表看 `status` 列**,不要只看 `sharpe` 是不是 NaN:`graded` / `not graded (train half)`
   / `no data` 是三件不同的事。`regime_breakdown(oos, data_index=close.index)` 传入面板 index
   才能区分后两者;不传就老实标 `not graded (coverage unknown)`。

实际的评分区间(`oos_start` / `oos_end` / `oos_n_bars`)现在无条件写进 ledger 行和
`result.detail["oos_coverage"]`——报告再也没法拿面板跨度冒充评分跨度。

## 7. 多重检验自查(最容易被忽略的)

报告你**大概试了多少个标的/参数组合**。如果 headline 是从 N 个里挑出最好那个,明确说,并对 Sharpe 打 haircut(或报 [Deflated Sharpe](metrics.md))。试 50 个策略挑最优 = 那个"最优"有一大半是运气。这是本框架 `deflated_sharpe_gate` 强制的。

## 8. 反选择偏差的硬性纪律

- **headline 用 basket / 全 universe 的 OOS**,绝不用单标的精选值(NVDA OOS Sharpe 1.3 是事后赢家偏差)。
- **横截面股票因子必须用 [point-in-time 成分股](../concepts/why-backtests-lie.md)**(含退市死票),不用今天的名单跑历史。
- **黑名单标的**:EUR/CHF 2011-2015(SNB 硬顶)、任何盯住/重定基货币、有结构性断裂的序列。

## 接受标准(收紧版)

在**传统市场标的**上,满足 **(I) 之一** 且 **(II) 全部**:

**(I)** ① 独立 alpha:basket 5-fold OOS Sharpe ≥ 1.0 **且**最差 fold ≥ 0,MaxDD ≤ 30%,参数稳定;**或** ② 真分散器:basket OOS Sharpe ≥ 0.5(net)**且** corr < 0.4。

**(II) 守门(全过)**:不靠单标的精选;2× 成本存活;若卖点是危机 alpha 则 2008/2022 实测正贡献;没用黑名单标的;最差 fold 不灾难性负值;Deflated Sharpe 显著。

> **没到 (I)+(II) 就判 fail。诚实判 fail 比硬凑一个"分散器"PR 更有价值。**

---

这套协议的**机械部分**在 `run_experiment` 里是自动强制的 —— 你只写信号函数,框架替你跑:可 FAIL 的闸门 `data_quality` / `truncation_invariance` / `trade_mode` / `scoring_coverage` / `deflated_sharpe`(overlay stack 带裸基准时换成 `overlay_net_gain`,声明尾部主张时换成 `tail_gain`),以及只报告(最多 WARN)的 `crowding` / `realized_beta` / `report_beta_dominated` / `financing_disclosure`(结果写进 ledger 的 `gate_*` 列;闸门实现在 `quant.experiment.gates` / `tearsheet`)。**2× 成本、参数稳定、regime 分解、最差 fold、相关性 < 0.4** 等接受标准仍由研究者按协议跑并报告,不是单次 `run_experiment` 的内置闸门。双闸 confirmed 还需 execution 闸(`promote`)。详见 [跑一个实验](../guides/run-an-experiment.md) 和 [实验框架 API](experiment-framework.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`experiment/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/experiment)
