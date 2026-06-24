# 策略选题 BACKLOG —— 跨轮记忆（唯一事实来源）

每个 12h 执行 routine **第一步读这里**，最后一步**回写这里**。
分支不会 merge、research note 不会落 main，所以这个文件是 agent 之间唯一的记忆。

格式：`## TODO`（待做，按优先级）/ `## DONE`（已落地、shippable）/ `## REJECTED / EXPLORED`（已探索，除非有新机制别重做）。

---

## 给执行 agent 的关键教训（读题前先内化）

1. **"低相关分散器"不再是免费过关券。** 早期 50 个 PR 里绝大多数靠 criterion 2（corr < 0.4）过关，但市场中性 pairs 和 ~80% 空仓的日历策略**机械性低相关**，那不是 alpha。新标准要求分散器本身 OOS Sharpe ≥ 0.5（net of cost）。
2. **headline 不许用单标的精选值。** 例如 "NVDA OOS Sharpe 1.30" / "EUR/GBP 1.10" —— 这些是从一篮子里挑出来的最好那个。basket / 全 universe 没达标就是没达标。
3. **抗跌要实测，不是嘴上说。** vol-managed (#45) 声称防御，实测 2008/2022 反而比买入持有更差。
4. **黑名单标的会造假信号**：EUR/CHF 2011-2015 SNB 硬顶、单一明星单票。
5. **数据约束**：执行沙箱只放行 `raw.githubusercontent.com`。需要期权链/基本面/分笔的题，先确认数据可达或标注"需扩 allowlist"。

---

## TODO（待做，按优先级 —— 优先 P0：机制清晰 + 数据可达 + 非 beta）

> 注：scout agent 会把全网调研的新点子写进 `research/SCOUT_INBOX.md`；维护者会甄别后合并到这里。

### P0
- [ ] **Low-volatility anomaly / Betting-Against-Beta（BAB, Frazzini-Pedersen 2014）** —— 跨股票 universe，做多低 beta、做空高 beta，杠杆到等波动。机制清晰（杠杆约束驱动），与现有 momentum/trend 书天然低相关，且**本身有正 Sharpe**（不是纯分散器）。数据可达（只要美股日线 panel）。**这是目前最该先做的。**
- [ ] **Residual / idiosyncratic momentum（Blitz-Huij-Martens 2011）** —— 先对市场（+行业）beta 回归，取残差再做动量。区别于现有 cs_momentum/tsmom：剔了 beta，所以低相关且不是隐藏的趋势 beta。数据可达。

### P1
- [ ] **52-week-high momentum（George-Hwang 2004）** —— 按"现价/52周高点"排序，跨股票截面。机制（锚定效应）区别于一般动量。数据可达。
- [ ] **Overnight vs intraday reversal** —— 隔夜收益 vs 日内收益的截面反转/动量分解（Lou-Polk-Skouras）。需要 open 和 close 两个价位（日线 OHLC 即可，沙箱数据通常有 O/H/L/C）。先确认镜像数据集带 open。
- [ ] **FX / 商品 carry** —— 高息买低息卖（FX）；或商品展期收益率 carry。FX 利率可从公开宏观序列拿，需确认沙箱可达。区别于所有现有方向。

### P2（需要额外数据 / 先解决数据再做）
- [ ] **PEAD / 盈余漂移** —— 需要财报日 + EPS surprise，基本面数据，**需扩 allowlist 或找镜像**。机制是最干净的之一，值得为它解决数据。
- [ ] **Quality / Value composite（Piotroski F-Score / ROE+margin）** —— 需基本面，同上。
- [ ] **VRP / 卖跨式 dry-run / VIX term structure** —— 需期权链或 VIX 期限结构数据，**需扩 allowlist**。注意 VIX 单标的不算传统股票市场锚。

### 基础设施 TODO（非策略，但卡着上面几个题）
- [ ] **long-short 引擎**：多个历史 pairs/tsmom PR 都提到 VBTEngine 只吃多头，市场中性 PnL 只能在 research harness 里算。#57 加了个 `LongShortEngine` 雏形，可考虑正式化。BAB / residual-mom 也需要做空。
- [ ] **扩 sandbox allowlist**：`api.github.com`、`export.arxiv.org`、一个基本面/期权数据镜像 —— 解锁 P2 全部题 + 让执行 agent 自己拉 trending。

---

## DONE（已落地到 main，shippable）

- **bb_reversion**（PR #1，已 merge）—— regime-conditioned Bollinger 均值回归。目前唯一真正进 main 的新策略。
- （main 上原有 12 个：cs_momentum, dual_momentum, dual_momentum_v2, momentum_tilted_rp, regime, risk_parity, topk_momentum_rp, trend_following, universal_rp, sma_crossover, grid）

---

## REJECTED / EXPLORED（已被反复做过，除非有突破性新机制否则不要再碰）

> 下面按 family 汇总。括号内是历史 PR 号。这些在**旧的松散验收**下大多"通过"了，但在收紧标准下都不达标 —— 主要靠 criterion-2 逃生口或单标的精选。**不要再产出同类变体。**

- **Pairs trading / Cointegration（~30 个 PR：#8,10,11,13,15,19,20,21,22,23,29,30,32,33,34,39,42,43,47,48,50,52）**
  裁决：探索到饱和。独立边际薄、低相关是 dollar-neutral 的机械结果、数据窗口短（股票多半只有 2013-2018，缺 2020/2022）、交易笔数少。多个最佳数字（#47 EUR/CHF 1.15、#29 EUR/CHF 等）**依赖 EUR/CHF 2011-2015 SNB 硬顶假象**。**除非：(a) 有 long-short 引擎做出真实可执行 PnL，且 (b) basket 级别 5-fold 全 fold ≥0 且 net-of-2×-cost Sharpe ≥0.5，否则不再做。**

- **Time-series momentum / TSMOM（16 个：#17,18,24,31,35,36,38,40,44,49,57）**
  裁决：post-2010 衰减（论文+实测一致），与现有 trend 书相关性 0.5~0.87（不分散）。唯一"过 criterion-1"的是 NVDA 单票（#40/#49）= 选择性偏差，pooled basket 只有 0.80。真价值仅在"能做空 + 2022 抗跌"，但那是组合层面的卫星仓，不是独立 alpha。**不再做单纯 TSMOM 变体。**

- **Turn-of-month / 日历季节性（11 个：#12,14,16,26,27,37,41,46,53,54,55）**
  裁决：真异象但在衰减（多个 PR 自承 2023 后转负，#41 fold4 = -0.80）。低相关纯粹因为 ~80% 时间空仓。standalone OOS Sharpe 几乎都 < 0.8，criterion 1 全 fail。**不再做。**

- **Cross-sectional / short-horizon reversal（4 个：#9,25,51,56）**
  裁决：实测（#51）本质是"对一篮子十年赢家做杠杆抄底"——全样本 MaxDD −36%（超 30% 上限）、2022 Sharpe −0.58、与 SPY 相关 0.71。是 beta + 抄底 tilt，不是干净 alpha 也不分散。**除非改成 long-short 中性化（剔 beta）否则不再做。**

- **Volatility-managed / vol-regime timing（2 个：#28,45）**
  裁决：实测（#45）边际风险 overlay，OOS 优势全来自降 MaxDD（CAGR 反而略低），**2008 GFC（−1.50 vs −0.96）和 2022（−1.23 vs −0.80）实测比买入持有更差**，与现有多头书相关 0.75~0.81。naive vol-targeting 的经典缺陷。**不再做同类单资产 vol timing。**

- **OU / Ornstein-Uhlenbeck reversion（#50）** —— 本质是 pairs 的连续时间版，同 pairs 裁决。

---

_最后更新：2026-06-23（首次建立，由维护轮归档前 50 个 agent PR）。_
