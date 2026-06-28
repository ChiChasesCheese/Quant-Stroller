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
- [ ] **C1 · FX 横截面 carry** —— 跨币种排序做多高息/做空低息。premium-harvest，与现有顺周期书正交，repo 几乎零 FX 暴露。**数据瑕疵**：没有利率表 → 只能用 realized-carry 代理（trailing drift + vol penalty），research note 必须显式标注是代理。**必剔 EUR/CHF 2011-2015 SNB 硬顶 + 所有盯住/管理货币（CNY/HKD 等）。**

### P1（数据可达，但机制更弱或可交易性存疑）
- [ ] **C6 · FX value（PPP 锚）** —— 5 年 spot z-score 排序，做多低估/做空高估主流币。value-everywhere 溢价，1971 起长历史给足 OOS。代理弱于真 PPP（需 CPI），标注。剔管理货币 + SNB 带。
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
- [x] **~~扩 sandbox allowlist~~ → 已解决（2026-06-26 维护轮）**：网络已全放行；新增 `quant.data.sources.yahoo_chart_src.YahooChartSource`（Yahoo v8 chart endpoint，多只个股/ETF 日线 OHLC 现成可取）。基本面/期权源仍需找镜像（Stooq 已上 JS PoW 墙、裸 HTTP 不可用）。
- [x] **point-in-time S&P 500 universe（去 survivorship，2026-06-26 落地）**：`quant.data.universe.SP500Universe` + `sp500_close_panel`，读 committed `market_data/reference/sp500_constituents.csv`（fja05680，含已剔除的票，27KB）。按历史时点成分掩码、跌出指数自动清仓。**这才是 C7/C8/残差动量的真正解锁** —— 它们各被一轮 agent 在"当前大盘幸存者"窄 universe 上跑过（branches `agent/strategy-2026-06-26-{bab,residual-momentum,high52w}`），**全因 survivorship + 缺横截面广度被拒**（BAB −0.33、残差多空 0.03、52wh 是动量换皮），但那不是终判。**下一步必须在 PIT universe 上重跑这三个**才算数。注意免费数据两个坑：① 深历史（~2008 前）成分有缺漏（如 LEH 缺）；② 破产票价格 Yahoo 已清空 → 进 `missing`，退出日用保守亏损标记。成员价格不进 git（~1200 票太大 → 归 R2）。
- [ ] **跨轮数据持久化·低频（进行中 2026-06-26）**：云端每轮沙箱即焚、本地 DuckDB 跑完即失 → 用 git `data-cache` 分支存 per-symbol **CSV**（`CsvBarStore`，append-only + 去重；git packfile 对文本增量压缩极好，日线全 universe 才 ~2-3MB 打包）。`load_bars(store=...)` 走增量取数；routine 开头 `git fetch origin data-cache`、结尾 commit+push。**parquet 不进 git**（二进制无法 delta，会膨胀）。
- [ ] **跨轮数据持久化·intraday（未来，R2）**：上 1min/5min 时改用 **Cloudflare R2**（10GB 免费 + **出站永久免费** —— 对每 12h 拉数的 routine，出站费才是主成本）。存**分区 parquet**（`symbol/timeframe/year`），**DuckDB httpfs 直接远程查**（谓词下推/分区裁剪，不整份下载）。实测体量：中等 universe（50 美股+10 FX+10 crypto，1min+5min）~0.5GB/年 → 10GB 够数年；真正瓶颈是免费源 intraday 历史深度（Yahoo 1min 仅近 7 天、5min 近 60 天）→ 只能前向累积。需 R2 S3-兼容 creds 注入云端 secret 才动手；同一 `load_bars` 抽象换后端即可（加 `R2ParquetStore`）。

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

- **Variance Risk Premium 择时 / VRP timing (2026-06-28, branch `agent/research-2026-06-28-vrp-timing`)**
  做了 BACKLOG 原 P0 C2。基础 = Bollerslev-Tauchen-Zhou (RFS 2009) VRP = IV² − RV²，VIX + SPY/QQQ/IWM/DIA basket、2005-2026、5bps/10bps、5-fold expanding WF + 70/30。**裁决：FAIL on (I)+(II)。** basket 70/30 OOS Sharpe 0.33（< 1.0 远）、5-fold 均值 0.63 / worst-fold 0.17、full-sample MaxDD -34.7%（破 30% 闸门）。与 SPY 买入持有相关 **0.85**、与 SmaCrossover 0.63、与 BBReversion 0.51 —— 它在结构上就是"长权益 + 偶尔空仓"的弱化 beta 书，不是分散器。**关键失败：crisis defense 是反的** —— 2008 Sharpe -1.05、2020 COVID -0.41、2022 -0.45。机理是 VIX 在危机起点先于 RV 暴涨 → IV²-RV² 印出"大正 VRP"假信号 → 策略读成"做多"骑滑梯。这与 PR #45 vol-managed 同因同果（vol 信号 21d 滞后→危机起点反向）。2× 成本下不变（成本不是约束，信号本身不够强）。**结论：单资产 VRP overlay 与已 REJECTED 的 vol-managed 同 family，不再做同类。** 若未来重做需带新机制：① VIX/VXV 期限结构 tilt（C9 sibling），② 显式 long-VXX 对冲腿（需 long-short engine + VIX futures asset），③ 双状态信号区分"calm-regime wide VRP" vs "crisis-onset wide VRP"。详见 `research/rejected/vrp_timing.md`。

- **OU / Ornstein-Uhlenbeck reversion（#50）** —— 本质是 pairs 的连续时间版，同 pairs 裁决。

---

_最后更新：2026-06-23（首次建立，由维护轮归档前 50 个 agent PR）。_

---


## 当前最强 lead:G10 FX value(2026-06)

迄今**最接近真 edge** 的信号(用新 fx.spot 市场):G10 发达 FX 对长期均值(3yr)的回归,做多便宜、做空贵,dollar-neutral。
- **OOS Sharpe 0.60**、Sortino 1.41、MaxDD 仅 -17%、胜率 62.6%、PF 1.77、COVID +2.34、因果过闸门。
- **全历史(2003-2025)下穿过全部四道闸门**(n_trials=2 诚实计数 P=0.98 → PASS;n_trials=3 保守 P=0.94 → REJECT)—— **项目第一个 gate-clearing lead**,但**在显著性边界上**(再多试一个 FX 因子就翻回)。Sharpe 0.61、MaxDD -17%、胜率 64%、PF 1.74、COVID +2.34。脚本 `research/fx_value_full_e2e.py`。**⚠️ 边界结果,部署前必须做真正的 forward OOS 确认,不是再挖。**
- **EM FX 不确认**(Sharpe 0.24、COVID -1.59):EM 是 carry/风险资产,value 被淹没 → 这是**发达 FX 特有**的均值回归。
- 脚本:`research/fx_value_e2e.py`(G10)/ `research/fx_value_em_e2e.py`(EM 对照)。
- **下一步(真价值方向)**:① FX carry(另一个发达 FX 因子,需利率/远期代理);② 更干净的 value anchor(实际有效汇率/PPP);③ 发达 FX 上 value+carry+momentum 组合(用 model.ic_weight)。这是项目"找到能赚钱策略"目标目前最有希望的一枪。


- **FX carry / value+carry(P0 已做,2026-06)**:用 FRED 真利率(IR3TIB01,免费)做了 carry。裁决:**carry 单独弱(Sharpe 0.28)且危机崩**(COVID -0.01、2022 -0.22,经典"压路机前捡钢镚"),REJECT;**value+carry 等权组合反而稀释(0.31 < value 0.61)** —— 强弱信号等权拼被拖向均值,且 value 加权=拟合。**FX 结论:value 单独(0.61 borderline PASS)就是答案,carry/组合不加分。** 数据瓶颈(利率表)已解决:`research/fx_carry_e2e.py` 的 FRED 拉取可复用。


- **Directional Change (DC) / intrinsic-time(2026-06,fan-out 3 市场)**:验证 Olsen 的 DC 方法论(事件采样 + overshoot≈θ scaling law + multi-threshold)。core 已模块化(`alpha/directional_change.py`,因果信号过截断闸门)。三市场全 **REJECT**:FX multi-Sharpe **-1.21**(日频把 tick 级规律抹平,edge 反转)、美股 **-0.70**(scaling law 崩、whipsaw+成本打死)、crypto **0.31**(最不差,crypto 够 trendy 但 -66% 回撤、DSR P=0.37 与运气无异)。scaling law 形状到处都在、量级只在 FX tick 级才 ~1.0(crypto 1.7-2.6×θ)。multi 处处 ≤ best single(跨尺度分散没兑现)。**结论:Olsen 的 overshoot edge 是 tick/HFT 级事实,日频 + 成本墙下死透 —— 再次印证项目"微结构 alpha 死在分辨率+成本"的长期发现。** e2e:`research/dc_{fx,equity,crypto}_e2e.py`。

## 框架基建升级（2026-06,自主迭代轮)

研究工具大幅扩容 —— 选题/做研究前先看 [`docs/reference/capabilities.md`](../docs/reference/capabilities.md)。新增可直接用的:

- **`run_experiment` 增强**:`construct=` 钩子(组合构造/风控:`portfolio.construction` 的 vol_target/turnover_blend/risk_parity/MV、`portfolio.sizing` 的 cap_position/max_positions)、`engine=` 可换回测引擎、结果 `detail` 含 `metrics`/`trades`/`oos_returns`。构造器与信号复合后**截断闸门自动验因果**。
- **特征/模型**:`alpha.features`(cs_zscore/neutralize/winsorize/lag,别再手搓);`model.combine`(ic_weight/rolling_ridge,OOS 因果组合)。
- **纪律搜索**:`experiment.search.sweep` —— `n_trials = 网格大小`机械计入多重检验,`best()` 只返真 PASS。
- **评估**:`backtest.report.format_report`(freqtrade 级,含 regime+benchmark)、`backtest.regime`、`backtest.benchmark`、`backtest.costs.realistic_cost_bps`、`backtest.trades`(交易质量指标)。
- **范本**:`research/*_e2e.py` 每个能力都有 committed-数据 e2e;`research/capstone_e2e.py` 串全栈。
- **硬化**:全仓库 `mypy --strict` 0 + `ruff` 0;299 tests。保持绿。

_2026-06 更新。_
