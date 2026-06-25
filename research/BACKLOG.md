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

## 数据可达性（scout 2026-06-23 实测 HTTP 200，沙箱只放行 raw.githubusercontent.com）

| 资产 | raw.githubusercontent.com 路径 | 字段 | 覆盖 | 备注 |
|---|---|---|---|---|
| 美股指数 | `vijinho/sp500/master/csv/sp500.csv` | OHLC + Adj Close + Volume | 1950→**2018** | 真·日线 OHLC，**但止于 2018（无 COVID/2022）** |
| VIX | `datasets/finance-vix/master/data/vix-daily.csv` | OHLC | 1990→今 | VRP 的隐含波动腿 |
| FX（仅收盘） | `datasets/exchange-rates/main/data/daily.csv` | 收盘 vs USD | 1971→2026 | ~9 个自由浮动主流币种；close-only，交叉汇率合成 |
| crypto | `coinmetrics/data/.../csv` | close | 2018→今 | **仅交叉验证** |

**最大数据缺口**：没有任何"多只个股/板块 ETF 日线 OHLC"的 raw 镜像 → 一切**横截面股票因子**（BAB、横截面 52周高点、残差反转）都 data-gated，要么扩 allowlist 要么加新 DataSource。详见 `research/SCOUT_INBOX.md` 顶部表。

## TODO（待做，按优先级。来源：scout 候选 C1-C10，已由维护轮甄别）

> 全部明细（机制/区别/陷阱/参考）在 `research/SCOUT_INBOX.md`。执行 routine 先挑 `数据 ready=Yes` 的 P0。

### P0（数据今天就能跑、机制清晰、开新品类）
- [ ] **C2 · 方差风险溢价(VRP)择时** —— 信号 = VIX² − 标普已实现方差；大正 VRP 预示前向正收益（你在收保险费），VRP 坍塌预示回撤。单资产 timing overlay。"谁在另一边亏钱"最清晰（买保险者长期高估波动）。数据 100% 现成（VIX + vijinho/sp500）。**repo 从未在 VIX 上交易过，是真新品类。** 注意：RV 必须 trailing、预测收益必须严格前向，别只 fit 2008 spike。
- [ ] **C1 · FX 横截面 carry** —— 跨币种排序做多高息/做空低息。premium-harvest，与现有顺周期书正交，repo 几乎零 FX 暴露。**数据瑕疵**：没有利率表 → 只能用 realized-carry 代理（trailing drift + vol penalty），research note 必须显式标注是代理。**必剔 EUR/CHF 2011-2015 SNB 硬顶 + 所有盯住/管理货币（CNY/HKD 等）。**

### P1（数据可达，但机制更弱或可交易性存疑）
- [ ] **C5 · FX 横截面短周期反转** —— 5-10 日最大涨/跌币种部分回归。区别于 TSMOM（反转、横截面）。FX 价差小所以比股票反转更可信，但**必须给成本敏感性表**（reversal 对成本脆弱）才能升 P0。
- [ ] **C8b · 52周高点指数择时** —— 单资产版（标普距 252 日高点）可在 vijinho/sp500 今天就做。**守门**：必须 vs 纯 MA 滤波对照、证明有增量价值，否则就是个慢趋势滤波。（横截面版 data-gated，见下。）
- [ ] **C4 · 隔夜 vs 日内分解** —— overnight(close→open) 正、intraday(open→close) 平/负。vijinho/sp500 有 O 和 C 可做信号研究；但指数 open 在旧数据是失真打印且不可直接交易（只能借 SPY ETF），**作信号研究可，作可交易策略 data-gated**。

### P2 / data-gated（先解决数据/引擎，否则别冷启动撞墙）
- [ ] **C7 · Betting-Against-Beta** + **C8 · 横截面 52周高点** + 残差动量 —— 顶级机制但**全部 data-gated**（需多只个股/ETF OHLC）。等多名股票 OHLC 源落地立刻升 P0。
- [ ] **C9 · VRP/VIX 期限结构对冲 overlay** —— 概念上与 C2 重叠，先做 C2 再做这个 hedge sibling。
- [ ] **C10 · 效率比(KAMA)趋势** —— 只在能证明与现有 trend 书去相关时才 ship，否则就是第 17 个 TSMOM。
- [ ] **PEAD / Quality / Value composite** —— 需基本面/财报日数据，**需扩 allowlist 或找镜像**。

### ⚠️ 不要把这两个当 P0（scout 因冷启动误标）
- **C3 · across-time 波动率管理（Moreira-Muir vol-managed）** —— scout 标了 P0，但**这正是已 REJECT 的 PR #45 / #28**：实测 OOS 优势全来自降 MaxDD、2008/2022 反而更差、与多头书相关 0.75+。**别再做。** 见下方 REJECTED。

### 基础设施 TODO（非策略，但卡着上面几个题）
- [ ] **long-short 引擎**：VBTEngine 只吃多头，市场中性 PnL 只能在 research harness 算。#57 有 `LongShortEngine` 雏形可正式化。FX carry/value/reversal、BAB 都需要做空。
- [ ] **扩 sandbox allowlist**：一个**多只个股/板块 ETF 日线 OHLC** 镜像（解锁 BAB/横截面 52wh/残差反转一整批）；以及 `query1.finance.yahoo.com` 或 `stooq.com`（最广的修法）、基本面/期权源。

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

- **C6 · FX cross-sectional value（spot z-score, no PPP / no carry）—— 2026-06-25 routine on `claude/stoic-carson-9fhurs`**
  实现：9 个自由浮动 G10 货币（AUD/CAD/EUR/JPY/NZD/NOK/SEK/CHF/GBP），剔管理货币 + Denmark ERM-II 锚 + CHF 2011-09→2015-01 SNB 带。5y rolling z-score of -log(LOCAL/USD)，月度再平衡，dollar-neutral 1.0 gross，2 bps/leg。
  裁决：**(I)+(II) 全失败。** 5-fold OOS mean Sharpe **-0.08 / 最差 -0.64**；70/30 OOS Sharpe -0.13；2x cost 仍负；2022+ Sharpe **-0.81**；2008-2014 ZIRP -0.23。7 点参数邻域全在 [-0.12, +0.03] 范围内（不是凸点也不是凹点 —— 就是没有边际）。基础设施留下：`LongShortPortfolioStrategy` ABC + `fx_long_short_returns` 因果 PnL helper + `fetch_fx_panel` / `fetch_sp500` 数据器，可供后续 long-short 实验复用。
  **重试的硬条件**：(a) CPI/通胀数据接入 → 真 PPP/REER value 锚（AMP-2013 真实做法），且 (b) 利差数据接入 → value+carry 组合，**两者缺一不可**。仅缺 a 的子集（"FX spot z-score 单飞"）已被证明是 post-GFC 黑洞，**别再做。**
  详见 `research/rejected/fx_value.md`。

---

_最后更新：2026-06-25（C6 FX value 在 `claude/stoic-carson-9fhurs` 上实测失败 → REJECTED；基础设施 LongShortPortfolioStrategy / fx_long_short_returns / fetch_fx_panel 落地，供后续 FX/long-short 工作复用）。_
_2026-06-23 首次建立，由维护轮归档前 50 个 agent PR。_
