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

## TODO（待做。**2026-07-07 起按模块组织**;[x]/[~] 为已完成/进行中的记忆留档,读题先看本模块的历史裁决）

### 🚀 模块 · 部署线(PaperTrack + zz1000)

- [x] 目标持仓单 emitter:`research/zz1000_positions.py`(top-10% 等权 + 每票手数,CSV 到 data_cache)。
- [x] **PaperTrack + reconcile 上线**:`research/paper_track.py`——promoted book 回放过完整执行环(`LiveEngine`→router→risk→`PaperBroker`)+ `reconcile` 量执行漂移;committed、带日期、可向前延伸。`us_diversified` 执行环**干净**(corr 0.999、drift −0.04%/年);`zz1000_microcap` 执行机制在成本外再吃 −0.5%/年。
- [x] **⚠ zz1000 定性大变(2026-07-04)——"1.39 confirmed" 是窗口 artifact**:窗口诊断(`zz1000_baseline_windows.py`)逐年超额@central:2015 = **−67.5%**(微盘崩)→ **全样本 2015+ Sharpe ≈ −0.02**;2017+ = 0.92(=当初 confirm 的窗口),但有亏损年(2021 −0.95/2024 −0.20)。**中性版又被 IM 贴水杀**(`zz1000_hedged.py`):@0%贴水 0.75/DD −13%,现实 −6%/年**转负**。新定性:**regime 依赖的方向性微盘多头,全样本零、崩盘尾、不能干净对冲——不是稳健 alpha**。全部集中在 `docs/research-log.md`(研究总账)。
- [x] ~~手数-aware 权重~~ → 已落地(2026-07-04):`portfolio.sizing.lot_allocate`(跳过不可负担票并重分配——预算单调增,一轮收敛;整手取整;贪心补齐把现金拖累压到最便宜一手以下;`tests/test_lot_allocate.py` 6 例)+ emitter `research/zz1000_positions.py` 已接线(CSV 增 lots/realized_weight,打印 dropped 与现金 buffer)。下次 fornax 换仓实跑生效。
- [ ] 纸面对账续期:jqdata 止于 2026-06-26,续期需刷新 fornax `~/dataset`。
- [ ] 三腿 book 前向复检(`research/final_book_e2e.py`)。
- [ ] **重排优先级**:旗舰"唯一 confirmed edge"已证脆 → 研究重心转向**经济上不同的轴**:PEAD/PIT 基本面(信息扩散慢,和已死价量正交)、用 F1-F5 风险层剥 beta 找**特异 alpha**。见 research-log.md「Lead / 待验」。
  - [x] **~~剥 beta 找特异 alpha:大盘首验~~ → 已跑(2026-07-05,`research/idiosyncratic_alpha_e2e.py`)**:committed 90 只大盘,raw vs 残差(Blitz)动量/反转各过双闸 + 风险分解。**关键结论:raw 动量 OOS 0.34 但 74% 是因子赌注;残差化后因子风险 74%→20%、Sharpe 塌到 0.02——大盘动量 edge 基本就是被交易烂的动量因子,特异部分≈0**(与 Blitz 相反,因广度太小 `IR=IC√Breadth`)。全部 REJECT。归因把"是不是因子赌注"变成可证数字=风险层第一次真用途。**下一步:换宽截面**(下面 P0)。deep 页已记。
  - [x] **~~同法上宽截面(P0,承接上条)~~ → 已跑出裁决(2026-07-05,fornax zz1000 2781 只)**:研究体抽成 universe-无关的 `quant.experiment.idiosyncratic.idiosyncratic_study`(TDD;US driver 变薄壳,输出与 #106 逐字一致,#108),A股 driver `research/idiosyncratic_alpha_cn_e2e.py`(`cn_ohlcv_panels("zz1000")` 去幸存者/PIT/pre_close + `long_only=True`——**A股不能做空个股,L/S 会被 `cn.stock` trade_mode 闸 FAIL,BACKLOG 原"换 loader 即可"漏了这个约束**——+ MarketStructure T+1/涨跌停/无做空 gate 内约束 + 15bps)。**裁决:raw 动量 0.42/87% 因子风险、残差动量 0.13/45%、raw 反转 0.02/69%、残差反转 0.31/44% —— 全 REJECT**。三点:①**残差化机制在真广度上有效**(因子风险 87→45%、69→44%,F1 干成了);②但**没有一个残差 Sharpe 过 DSR 闸**——广度补齐了统计功效,特异部分本身就不够强,不是假阴性;③次序相对大盘反转(A股残差**反转 0.31 > 动量 0.13**,契合散户驱动短期反转主导)。**结论:这两个经典残差信号即便在广度真实的市场也交不出可部署特异 alpha**。残差反转 0.31 是"最不死"的、long-only 丢了短腿——**IF/IC 股指期货对冲的 L/S 版可能捞回,是下面新 P0**。deep 页已记完整表。**运行纪律**:fornax main 当时被平行 session commit 分叉(4f06713),没 force-push/没碰其 main 工作树——在 `~/workspace/zc/quant-idio` 开隔离 worktree + PYTHONPATH 跑、跑完清理,借用机恢复原样。SP500 PIT 全成员版仍 data-gated(成员价 on-demand 需网络)。
  - [x] **~~残差反转 L/S with 股指期货对冲(新 P0)~~ → 已跑,轴定案关闭(2026-07-05,fornax)**:`idiosyncratic_study(market_hedge=True)`——多头 top-quintile 残差 + 空头合成等权指数(IF/IC 无数据代理,`hedge_cols` 豁免;fornax `~/dataset` 无期货数据,探针确认)。**修了一个真 bug**(PR #112):对冲腿被 `cn.stock` 无做空 construct 的 clip 杀掉(`hedge_cols` 只豁免 gate 不豁免 construct 裁剪)→ 两变体数字一字不差=bug 信号;修法=对冲在 construct 约束**之后**追加。**裁决:市场中性化让一切更差**——残差反转 0.31→**0.11**、残差动量 0.13→**−0.76**、raw 反转 0.02→−0.70。**含义:long-only 那 0.31 主要是净多头 beta 不是选股**;真隔离特异部分后残差信号在 A股要么归零要么变负。**→ idiosyncratic-alpha 轴对 A股/US 全部定案关闭**(大盘残差≈0 是因子赌注 → A股宽截面 long-only best 0.31 全 REJECT → A股市场中性证明 0.31 是 beta)。残差动量/反转任何广度任何市场都无可部署特异 alpha,且市场中性化把"表观 edge 是不是选股"变成可证的数字=不是。deep 页已记完整对照表 + bug 复盘。SP500 PIT 全成员版仍 data-gated(网络),但机制结论已足够定案,不必再跑。

### 🛡️ 模块 · 风险层 F1–F5(度量/防自欺/对冲 sizing——非 alpha 源)

> 定位(2026-07-07 学习轮,全文见 `docs/diary/2026-07-07.md`):F1–F5 是本仓库 PRD 的 feature 记号(方法论=教科书 Barra/APT/Grinold-Kahn,"Citadel"是二手资料代称)。**纪律:度量最大化(因子集越全 specific 越纯);中性化只针对不被补偿且可廉价对冲的暴露(beta→股指期货 hedge_cols);"本身即论点"的暴露(微盘 size)显式保留+sizing+衰减监控,不中性化——中性化不产生 alpha 只提纯**(idio 轴三连全 REJECT 已定案,见部署线)。当前 F1 五风格横截面 R² 中位数仅 **2.5%**(2026-07-07 实测;回归无市场截距→普涨日深负 R²)。两个 R² 别混:**模型横截面 R² 越高越好**(尺子越全),**book 对因子回归的 R²(factor share)才是要压到 ≈0 的**——模型尺子越全,"零因子暴露"的声明才越可信。

- [ ] **F1 暴露扩充:size + 市场截距 + 行业哑变量(P0-infra,2026-07-07 新增)** —— 当前五风格(momentum/short_reversal/volatility/beta/liquidity)**恰好没有 size**——对微盘主力 book 是主暴露未度量;无市场截距使普涨普跌日的共同水平全进 specific。落地:①size=ln 流通市值(CN `CnPanel.valuation` 现成;US 90 名基线用静态 shares 表,标注非 PIT);②市场截距(全 1 暴露列);③行业哑变量(CN 申万一级 `industry_pit.parquet` fornax 现成——与下方"fornax 全量利用 P1 行业中性化"同一素材;US 90 名静态 GICS 映射表 committed)。`style_exposures` 默认签名向后兼容(默认仍五风格)。验收:逐日横截面 R² 中位数 2.5% → ≥15%,普涨日深负 R² 消失;新老 factor-report 对照数字进 PR。
- [ ] **zz1000 微盘 sleeve 的 size 归因体检(防自欺,依赖上条)** —— 用扩充后 F1 对 sleeve 权重跑 `attribute_pnl`:超额里 size 的 factor_share 是多少?若 size 占大头 → 坐实"AQR 式 size 溢价收割"定性(与 2026-07-04 "regime 依赖方向性微盘多头"窗口诊断互补),衰减监控对象=size 溢价本身而非选股技能。结论进 research-log。
- [ ] **P7 predicted-vs-realized 风险回检(轻量)** —— 滚动对比 `FactorModel.risk(w)` 事前波动 vs 实现波动(比值应≈1;系统性偏离=模型失准/因子缺失信号,也是 F5 的触发器)。加进 factor-report CLI 一节即可。
- [ ] **dashboard 因子实验室小改(P2)** —— ①协方差热图默认改画相关系数(对角=1 可读,cov 可 toggle;实测最强对 volatility↔beta −0.30);②归因 tab 加"中性化 on/off"对照(off 时 factor 线才动起来,教学演示中性化在做什么)。

### 🔬 模块 · 策略研究(scout 清单 + 新数据轴 + 多资产卫星)

> 全部明细（机制/区别/陷阱/参考）在 `research/SCOUT_INBOX.md`。执行 routine 先挑 `数据 ready=Yes` 的 P0。

#### P0（数据今天就能跑、机制清晰、开新品类）
- [x] **~~C2 · 方差风险溢价(VRP)择时~~ → 已做（2026-06-28，宏观数据层落地轮）**：VRP = (VIX/100)² − 标普 trailing 已实现方差，持有 SPX while VRP>0 否则现金。结果:**VRP>0 ≈ 买入持有 Sharpe(0.82 vs 0.81)但 MaxDD −24% vs −34%、2022 −11% vs −18%** —— 不像已 REJECT 的朴素 vol-managed(#45 让 2008/2022 更差),VRP 是**智能降险** overlay(读保险费而非纯波动水平)。**edge 是降回撤,不是提收益。** 全样本+regime 实测、过 DSR/截断闸门。脚本 `research/vrp_timing_e2e.py`,note `research/macro_indicators.md`。**repo 第一笔 VIX 交易。**
- [x] **~~C1 · FX 横截面 carry~~ → 已试(2026-07-03,`research/fx_carry_xs_e2e.py`):代理版 REJECT(Sharpe −0.07;2008 +34% 暴露 12m 漂移代理量的是趋势不是利差)。真 carry 需利率表(FRED/EODHD),data-gated。** 原题: —— 跨币种排序做多高息/做空低息。premium-harvest，与现有顺周期书正交，repo 几乎零 FX 暴露。**数据瑕疵**：没有利率表 → 只能用 realized-carry 代理（trailing drift + vol penalty），research note 必须显式标注是代理。**必剔 EUR/CHF 2011-2015 SNB 硬顶 + 所有盯住/管理货币（CNY/HKD 等）。**

#### P1（数据可达，但机制更弱或可交易性存疑）
- [ ] **C6 · FX value（PPP 锚）** —— 5 年 spot z-score 排序，做多低估/做空高估主流币。value-everywhere 溢价，1971 起长历史给足 OOS。代理弱于真 PPP（需 CPI），标注。剔管理货币 + SNB 带。
- [x] **~~C5 · FX 横截面短周期反转~~ → 已做,near-miss REJECT(2026-07-05,`research/fx_reversal_e2e.py`)**:G10 vs USD(报价归一,剔 2015 初 SNB CHF 脱钩),多近期输家/空赢家,dollar-neutral。**成本敏感性表**(BACKLOG 要求):**5日版 ~1bp 就死**(0.34→0.13→−0.08→…,换手×成本、和股票反转一样);**10日版在现实 G10 成本 0.5-1bp 下 Sharpe +0.69/+0.53、撑到 ~2bp 才转负**——**确实比股票反转耐成本(印证"FX 价差窄更可信"假设)**,但**全 REJECT 闸**(DSR/PBO,0.53 over 10y 不够显著),不可部署。诚实的 near-miss:方向对(FX 反转 > 股票反转的耐成本性),但过不了反自欺闸。research-log 已记。
- [x] **~~C8b · 52周高点指数择时~~ → 已做,守门 FAIL(2026-07-05,`research/high52w_timing_e2e.py`)**:SPX 距 252 日高点择时,过闸(near_high_5% Sharpe 0.83 PASS / 10% 0.77 PASS),**但预声明守门 FAIL——最好的 52wh(0.83)打不过纯 MA200 滤波(0.89),edge −0.05**。即距高点就是个(还略差的)慢趋势滤波,不是 distinct 收益 edge。**诚实 nuance**:紧阈值(5%)版**危机降险更快**(covid −2.8% vs MA200 −13.3%、hike2022 −9.6% vs −15.2%),全样本 Sharpe 略低是快速出场代价——**又一个"降险 overlay 而非 alpha"**(macro/VRP 反复出现的跨市场波动率定律)。research-log 已记。**这封闭了离线单信号前沿**:剩余 P0 全 data-gated(真 PEAD 需分析师预期 / 纸面对账续期需 fornax jqdata 刷新 / FX 横截面需 fornax)或已 park(book 尾部管理"need new evidence not tuning")。
- [x] **~~C4 · 隔夜 vs 日内分解(时间序列/directional)~~ → 已做,REJECT under cost(2026-07-09,`agent/strategy-2026-07-09-overnight-anomaly`,`research/rejected/overnight_anomaly.md`)**:Kelly-Clark 2011 的**时序 directional 版本**(hold-overnight-only,flat-intraday)接进框架跑 SPY/QQQ/IWM/DIA 4 只 US 广基 ETF 22.5y(2004-01→2026-06)。**Part 1 完美复现异象**:basket overnight Sharpe **+0.74**(CAGR 8.2%/MaxDD −28.5%)vs intraday +0.17 vs 买入持有 +0.57——隔夜确实吃掉大半 equity premium 且 DD 减半。**Part 2 死于成本**:5bps/side(2 turns/day = 250bps/yr drag)让 overnight-always Sharpe 塌到 **−1.46**、overnight-mom(w=20)塌到 **−1.65**;10bps 版 −3.66/−3.98。**Part 3 5-fold OOS**:0 bps 时 folds +0.85/+0.05/+0.55/+1.44/+0.80(worst 0.05,mean 0.74)—— worst-fold 挨过零线但**过不了 (I.1) ≥1.0 门槛**;5 bps 时全负,worst −2.73。**Part 5 regime**:2008 −1.82 / 2022 −2.37 / 2020-21 −0.14 / post-2023 −1.06 —— 4/4 全负,防御性叙事完全不成立。**Part 6 参数稳定**:w=10/20/40/60 @5bps Sharpe −1.77 到 −1.65(极稳定的损失)。**Part 7 harness DSR**:12 个 cell 里 **window=40/fee=0 唯一 PASS**(Sharpe +1.17,DSR_prob 0.960)——异象**统计上是真的**、框架 gate 会确认;但 0-cost 不是路线要求的成本口径。5/10 bps 全 REJECT/DSR≈0。**跨路线口径下彻底 exhausted**:此前 43-family sweep 已把**横截面**版本判死(US <0.33 / CN 0.56 DSR fail);本轮把**时序**版本在最原生的 index-ETF universe 判死。两种口径同一异象都过不了闸——机制存在(需要 institutional 0.2bps 才能救活),消费者级 5bps 无解。修复条件:框架加**per-symbol 成本表**(ETF 点差 ~0.2bps 归位)后可复审。测试 15/15 pass;factor `quant.alpha.overnight` + strategy `quant.strategy.overnight_anomaly.OvernightAnomaly` 已入源码留档,mypy strict/ruff 全绿。

#### P2 / data-gated（先解决数据/引擎，否则别冷启动撞墙）
- [ ] **C7 · Betting-Against-Beta** + **C8 · 横截面 52周高点** + 残差动量 —— 顶级机制但**全部 data-gated**（需多只个股/ETF OHLC）。等多名股票 OHLC 源落地立刻升 P0。
- [x] **~~C9 · VRP/VIX 期限结构数据~~ → 数据已落地（2026-07-02，期权/波动数据层轮）**：不用等——**VIX 期限结构现在就有**（见下 infra DONE）。`VIX3M/VIX` 比值(`macro.indicators.vol_term_structure`)= VXX/SVXY roll 信号，`VIX9D/VIX/VIX3M/VIX6M/VVIX` committed 2006→今。**→ 已做(2026-07-03,`research/vrp_term_structure_e2e.py`)**:VRP>0 ∧ contango(VIX3M/VIX>1)—— **Sharpe 0.86 vs 旧 VRP 0.78,MaxDD −24% vs −45%(砍半),2008 躲平(0% vs −21%)**,显著 @n_trials=70。CAGR 略降(9.4 vs 12.0):定位仍是降险 overlay 非收益引擎(宏观定律再证)。vol-carry(做多期限结构溢价)未做,留作后续。
- [x] **~~C10 · 效率比(KAMA)趋势~~ → 已做,守门 FAIL(2026-07-05,`research/kama_trend_e2e.py`)**:SPX 上 KAMA(效率比自适应 MA)趋势 vs 固定 MA200。**KAMA REJECT Sharpe +0.46,反而不如 MA200(PASS +0.89)**;corr(KAMA,MA200)=+0.61(有点去相关),但**掺进去稀释书**(50/50 blend +0.77 < MA200 单独 0.89)。效率比的快速模式在噪声里 whipsaw——**就是个更差的第 17 个 TSMOM**,不是新 sleeve。research-log 已记。**这封闭了 C1-C10 整个 scout 清单**(全部评估完毕:C1 carry/C2 VRP/C3 vol-managed/C4 隔夜/C5 FX反转/C7 BAB/C8 52wh/C8b 52wh单资产/C9 VIX期限/C10 KAMA)。**离线单信号前沿正式全封闭**;剩余全 data-gated 或已 park。
- [x] **~~国际个股横截面(死亡地图扩到非美)~~ → 已跑,全 REJECT(2026-07-05,fornax,`research/intl_cross_section_e2e.py`)**:UK/DE/HK/KR 各 top-1000 去幸存者个股,12-1 动量 + 低波横截面 L/S @10bps,n_trials=8(跨国搜索计费)。**8 个全 REJECT,且多为负**:动量 UK −0.18/DE −0.14/HK +0.20/KR −0.25、低波 UK −0.15/DE −0.48/HK −0.26/KR +0.15,best(HK 动量 0.20 / KR 低波 0.15)DSR≈0.17 离过闸很远。**发达市场动量净成本后转负=拥挤套利后的反转**。**死亡地图干净扩到非美发达/半发达股**——静态横截面因子跨 US/CN + 4 国全死,无新 lead。research-log 已记。fornax 隔离-worktree 跑、跑完清理、main 未碰。
- [ ] **PEAD / Quality / Value composite** —— 需基本面/财报日数据，**需扩 allowlist 或找镜像**。
- [ ] **情绪因子层(`SentimentSource` 家族，2026-07 知识轮新增，框架见 [`docs/concepts/market-sentiment-factors.md`](../docs/concepts/market-sentiment-factors.md))** —— `MacroSource` 的孪生兄弟:`(series_id, date) -> value` 的最干净时序,cache-first + `SentimentStore(CSV)` + PIT。**采集**按五族(调查/持仓、期权隐含、广度、资金/杠杆、新闻NLP)+复合指数(CNN F&G / Crypto F&G / Baker-Wurgler PCA / Huang PLS)。**关键洞察**:macro 层已携带风险偏好半边(VIX/VRP/HYG-LQD/股债回报差/DXY)→ **CNN Fear&Greed 七分量里五个可直接从 `macro_panel` 重建**,缺 put/call + 52周新高广度是下一步数据活。**两条落地路径**:① TS 情绪 → **降险 overlay**(和 VRP 同类,少数独立周期,DSR 难过 → 别做市场择时);② **横截面新闻情绪**(FinBERT/LLM 打分)→ `alpha/cross_section` 因子,`√Breadth` 救统计,是优先项。**数据**:EODHD `sentiments` 端点当前付费套餐可用(见上方权限实测),AAII/COT/Crypto F&G 有免费源;个股新闻 NLP data-gated(需新闻源镜像或扩 allowlist)。**验收**:横截面版 OOS Sharpe ≥ 0.5(net of cost)且过双闸门;**默认假设**(本仓库 macro 跨市场实测预言):情绪是波动/风险信号 + 极端反向,**不是**牛熊择时 —— 除非双闸门下证明了别的。

#### 新数据轴(fornax ~/dataset 全量利用 + guidance PEAD lead,2026-07-07)
- [ ] **★真 CN PEAD lead(业绩预告惊喜×动量,2026-07-07)★ 全 session 最强信号** —— `GuidanceProvider`(业绩预告→PIT 惊喜面板)经解耦队列在 CN 实测:**`pead_guidance×动量`复合 Sharpe 0.52/dsr_prob 0.82**(纯惊喜单独弱 0.16/0.47)。**0.82 是全 session 最高 dsr_prob**(此前 crypto 0.79、value×mom 0.40),质的接近 0.95 门槛。机制=经典 PEAD 精髓(盈余惊喜 + 价格动量确认)。**意义:CN 业绩预告是可用原生盈余惊喜源=SUE 缺口无需买 EODHD 就填上**。caveat:n_trials=2(当 2-alpha 预注册族,haircut 轻;PEAD 是确认性硬异象,不必付全挖掘 N,合理)。**追它(不 REJECT-遗忘)——下一步验证**:①用历史惊喜 std 标准化(真 SUE 而非裸 profit_ratio);②event-time 持仓(pub_date 起 60d,非日历再平衡);③子样本/forward OOS 稳定性;④过一个中等 n_trials 仍活则可部署。这是价量穷举全灭后第一个值得做成 PR 的方向。
- [~] **CN 基本面 alpha 经解耦队列实测(2026-07-07)** —— 已有基本面库(value/quality/growth/size/低换手 + 复合)经 `alpha_queue_run --sources fundamental` 在 CN(FundamentalProvider,valuation/financials 现成数据)真跑,9 个全 REJECT 但**value×动量复合 0.45/dsr_prob 0.40 领跑**(growth 0.37 次之,单因子基本面 0.25-0.30 弱)。**发现:非价量价值在复合(value+价量),不在单纯经典基本面**——这是跑过最接近过闸的信号(价量穷举 dsr≤0.14)。n_trials=9(基本面当独立预注册族,haircut 温和;并进全战役会更低)。印证 2026-07-04 CN 基本面单因子 REJECT。下一步:guidance PEAD(业绩预告原生惊喜,应强于 growth 代理)+ 更多跨轴复合。
- [ ] **fornax ~/dataset 全量数据利用(2026-07-07 实测 schema,turn-key provider 清单)** —— 截图盘点发现只用了 ~15%(price/valuation/financials/index)。**每个数据集 = 解耦架构下一个 `DataProvider` + AlphaDef,队列零改动**。按 alpha 价值排序(schema 已实测确认):
  - **[P0] 业绩预告 → 真 CN PEAD**:`cn_stock/finance_extra/fin_forecast.parquet`(122k 行:`code/end_date/pub_date/type(预增/预减/首亏)/profit_min/max/profit_ratio_min/max`)。**原生盈余惊喜源,不需分析师预期**——`GuidanceProvider` 按 pub_date PIT 对齐出 `guidance_surprise` 面板(profit_ratio 或 type 严重度,pub_date 起 event-time 衰减),一个 `pead_guidance` AlphaDef。**解了"真 SUE 需 EODHD 升档"的美股误判**:CN 侧本地就有,之前 PEAD 只到 0.35 是因为用净利同比弱代理。
  - **[P0] 股指期货对冲腿 + 商品 carry**:`cn_futures/continuous/*.parquet`(IF/IC/IH 股指 + 商品主力8888/指数9999,OHLCV+open_interest+涨跌停+pre_close)。解开**可部署 A股市场中性 L/S**(残差反转/PEAD 多头 + IF/IC 空头对冲 beta——之前标"无数据");商品 carry(展期收益,近远月/OI)。`member_rank`=COT 持仓。
  - **[x] ~~[P1] 两融杠杆/卖空情绪~~ → 已做,轴定案 REJECT(2026-07-07,fornax)**:`MarginProvider`(mtss→margin_bal/short_ratio/fin_flow,均 shift(1) 因果)+ 4 个 alpha(融资拥挤反转/融券挤空/净融资动量/margin×反转复合)经解耦队列在 hs300+zz500 实测,**全 REJECT / 0 PASS**(最高 margin_crowd_rev Sharpe 0.25/dsr 0.37、short_squeeze 0.13、fin_flow_mom 0.07、复合无救)。**含义:两融拥挤/融券情绪在流动大中盘已被套利掉,无横截面边际**——符合"资金/杠杆情绪是弱广播效应"先验。provider 已合(commit 7133712),plumbing 完美(真 sharpe/dsr、n_trials=4 诚实)。
  - **[P1] CN 期权波动轴**:`cn_options/`(contract_info 行权价/CP/标的 + **预算好的 greeks δγνθρ** + daily 结算价/持仓)。`OptionVolProvider`→CN 隐含波动/VRP/put-call/偏度(此前只有 US/crypto 免费波动源)。
  - **[P1] 行业中性化(质量,惠及所有因子)**:`industry_pit/industry_pit.parquet`(PIT 申万 sw_l1/l2/l3)→ 因子行业中性化(现在没做,加上残差 alpha 更纯)+ 行业动量。
  - **[P1] universe 卫生**:`is_st`(ST 标记,±5% 限价/退市风险)+ `margin_universe` → 交易 universe 过滤(惠及所有因子)。
  - **[P2] CN 特有事件/情绪**:`billboard`(龙虎榜席位净买——**已做,轴定案 REJECT**,见下)、`holder_num`(股东户数,pub_date PIT,集中度异象)、`capital_change`(股本变动/回购增发)、`locked_shares`(限售解禁供给冲击)、`concepts`(概念板块动量)、`fund_portfolio`/`fund_nav`(基金持仓 smart-money)。各一个 provider+AlphaDef。
    - **[x] ~~龙虎榜(billboard)~~ → 已做,轴定案 REJECT(2026-07-07,fornax,zz1000 微盘)**:`BillboardProvider`(按 day+code 聚合席位净买→shift(1)→ffill)+ 3 个 alpha(跟随/反向/×动量),**专挑 zz1000 微盘跑**(游资主战场,加了 `--cn-universe` 开关让新轴能定域微盘)。**全 REJECT 且为负**(hot_money_follow Sharpe −0.15/dsr 0.11、hot_money_fade −0.53/dsr 0.02、hot_x_mom −0.02)。**含义:上榜=高关注本身弱预示轻微跑输(注意力/彩票需求过度定价),但方向无横截面 alpha**;follow(−0.15)略优于 fade(−0.53)=顺游资不如逆但都亏。commit 7133712/20d81dc。
  - **建议顺序**:先 P0 两个(填部署阻塞)→ industry_pit 中性化 + is_st 过滤(提全体质量)→ ~~margin~~(已 REJECT)/options 新轴 → ~~billboard~~(已 REJECT)其余 P2 事件族。全部走 `DataProvider` 契约 + `AlphaDef` 声明,run_queue 过闸,零改动队列。
  - **★新轴扫描阶段性总纲(2026-07-07)★** —— 解耦架构已证:加一条数据轴 = 一个 `DataProvider` + `AlphaDef` 库,queue/gate 零改动(guidance/fundamental/margin/billboard 四轴均一次接通即跑)。**四轴实测裁决**:①**guidance PEAD×动量 0.52/dsr 0.82 = 唯一真 lead**(全 session 最高,值得做 PR);②fundamental value×动量 0.45/0.40 次之(复合才有,单因子灭);③**margin 两融全 REJECT**(大中盘拥挤已套利掉);④**billboard 龙虎榜全 REJECT 且为负**(微盘也无,高关注=弱跑输不可交易)。**跨轴定论:非价量轴里"慢信息/基本面惊喜"(PEAD)是真 alpha 源,"资金情绪/关注度"(margin/billboard)是噪声或降险信号不是选股 alpha**——和已死价量+"macro/52wh 是降险 overlay 非 alpha"一脉相承。**下一步价值在 guidance PEAD 硬化(真 SUE 标准化/event-time)+ 尚未测的 P0 期指对冲腿(解可部署市场中性)+ P1 options VRP,不在更多情绪轴。**

#### 多资产分散卫星 + 慢快分层（2026-06 知识轮新增，配置纪律见 [`docs/concepts/crisis-convexity-vs-short-premium.md`](../docs/concepts/crisis-convexity-vs-short-premium.md)）

> 组织原则:**lead 给危机凸性型(趋势/value),做空溢价型只当严格限权卫星。** 下面这几个是为多资产组合补**新资产类别**的分散卫星(repo 现几乎零债/商品暴露),不是当独立 alpha —— 仍受 [教训 #1](#给执行-agent-的关键教训读题前先内化)约束:**低相关不是免费过关券,卫星本身也要 OOS Sharpe ≥ 0.5(net of cost)**,且危机表现要**实测**(教训 #3)。

- [ ] **债券 carry / term premium sleeve(新资产类别,P1)** —— 曲线陡时做多长久期吃 term premium + roll-down。代理:TLT/IEF(或 FRED 收益率曲线斜率,免费,`research/fx_carry_e2e.py` 的 FRED 拉取可复用)。**配置价值在危机响应**:和股票部分相关、危机里通常**正**(避险资金涌入国债 → 利率下行 → 长久期价格大涨)。**但 2022 是反面教材**(利率暴力上行,久期把你割惨,TLT -30%+)→ 必须实测 2022,别只看 2008/2020。属危机里"有时凸有时崩"的中间型,定位卫星。
- [ ] **商品 carry sleeve(新资产类别,P2 / data-gated)** —— 做多 backwardation、做空 contango,吃展期收益(roll yield),和现货涨跌相对独立 → **和股/债低相关**(真分散,不是 dollar-neutral 机械低相关)。**数据瓶颈**:需期货曲线(近月/远月或连续合约),raw.githubusercontent 无现成镜像 → data-gated,先解决数据源(或商品 ETF 代理 + 标注代理误差)。
- [ ] **国际 / EM 股票质量(P2 / data-gated)** —— 高 ROE、低杠杆、稳盈利,但**用 Novy-Marx 毛利润率(毛利/总资产)而非 ROE**(ROE 易被杠杆污染,小盘上实测赌反了,见 `fundamentals_smallcap.py`)。逻辑:美股质量被套利干净,海外/EM 覆盖薄、可能还有残值。需更广 universe(海外股票 EOD)→ data-gated,等多名股票 OHLC 源(类似 C7/C8 解锁路径)。EM 注意 risk-off 里整体被抛售。
- [ ] **慢定方向 + 快日内分层 overlay(选项 3,中长期 / data-gated)** —— 在现有 TSMOM / FX value sleeve 上挂一个**日内层**:慢层每日输出 `{方向 sign, 风险预算 budget}`,快层只在 `budget` 内、`sign` 方向上做日内信号(**方向围栏**:不准净反向)。机制/文献/落地骨架见 [`docs/deep/slow-fast-layering.md`](../docs/deep/slow-fast-layering.md)(arXiv 2502.04284 / 2112.02944 / 2508.02356;小资金时快信号值得当独立 alpha)。**两个硬约束**:① 日内回测扣真实点差+滑点+2×成本仍为正、过 DSR、fill 不许用未来 tick(日内 lookahead 能让伪策略看起来 Sharpe 5);② intraday 历史深度是真瓶颈(Yahoo 1min 仅近 7 天)→ 依赖下方 R2 intraday 持久化落地后才能前向累积。**先做 R2,再做这个。**

#### FX value forward 确认(P0,不增 n_trials)
- [x] **G10 FX value 真·forward OOS 确认(2026-06-29,DONE)** —— `research/fx_value_forward_oos_e2e.py`(锁参、n_trials=1、不增多重检验)。**裁决:不部署。** 毛 Sharpe 跨期稳定(2004-12 +0.58 / 2013-19 +0.59 / 2020-25 +0.70,**无发表后衰减**),但**后发表窗口(2013-2025)单独过闸 = REJECT**(deflated_sharpe FAIL;Sharpe +0.56 over 13y 太短不够显著)。即边界 full-sample PASS 是靠 2013 前长历史撑的 → forward 单独无法确认。**真·premium 但弱,不是可部署 edge。** 详见 `research/fx_value_forward_oos.md`。

#### ⚠️ 不要把这两个当 P0（scout 因冷启动误标）
- **C3 · across-time 波动率管理（Moreira-Muir vol-managed）** —— scout 标了 P0，但**这正是已 REJECT 的 PR #45 / #28**：实测 OOS 优势全来自降 MaxDD、2008/2022 反而更差、与多头书相关 0.75+。**别再做。** 见下方 REJECTED。

### 🧱 模块 · 数据层(L0/L1/L2 + 体检)

- [ ] **新 vendor 默认走 `OpenBBSource`(2026-07-09 架构裁定)**:与 OpenBB 的重合只在最薄的
  采集适配层(≈数据模块 20%);我们的重量在它不做的正确性层——PIT 成分掩码/跨源对账(MO
  spinoff 是我们抓的)/audit_bars/重述检测/pre_close 全收益口径,**大一统采集 ≠ 大一统正确性,
  设计不改**。补救:未来任何「接新 vendor」需求,第一选项 = 写一个 `OpenBBSource(provider=...)`
  薄 adapter(映射其标准化输出到 bars 契约,一次吃 50+ 源),隔离 extra 或纯 MCP,不碰主依赖树;
  存量 adapter(EODHD/jqdata/ccxt)不迁移(归档/credit/重述检测等特殊需求会丢)。

- [x] **~~`quant data-health` 全库体检~~ → 已合 main(PR #93,2026-07-04)**:`quant.data.health` 落地 ①②③ + `health_report` 全库聚合 + `quant data-health` CLI(FAIL exit 1),22 个 TDD 行为测试。判决规则:跨源对账比**收益**不比价格(20bps 阈值,≥3 分歧日或 corr<0.98 ⇒ FAIL);scale break 用跳变前后中位数持续性区分单日坏 tick。真实基线冒烟 89 symbols:85 ok / 4 warn / 0 fail。**剩余 follow-up**:dashboard tab 接线(纯层 `views.data_health_table` 已备)、④ scheduler 定期巡检 flow、fornax dataset 扫描。原任务:`audit_bars/audit_universe` 已覆盖单源单表,缺的另一半:① 跨源对账(发现复权口径不一致最直接的手段);② upstream schema drift 探测(`^TNX` ×10 这类坑);③ PIT/lookahead 专项 detector;④ 定期巡检 flow。
- [ ] **data-health 首轮真实体检发现(2026-07-05 实测,两项后续检查器)**:对 git 基线 + fornax 全量抽样跑了首轮体检。**① US 基线 MO 被 spinoff 污染(真 bug)**:`quant data-health` 90 symbols = 86 ok / 4 warn / 0 fail;4 个 warn 中 MS/NFLX/PNC 是真实危机行情,但 **MO 的 close 未做分拆复权**——2008-03-31 PMI 分拆 −69.9% + 2007-04-02 Kraft 分拆 −22.3%(低于旗标阈值,人工扫出)都是幻影亏损;全基线 48 个 >20% 单日跌幅仅这两笔是假的。**Yahoo 的 spinoff 复权不一致**(ABT/AbbVie 2013 已按拆股因子调、MO 没调),且**跨源对账抓不到**(YFinance/YahooChart 同源,实测 AAPL/MO/SPY corr=1.0 零分歧)——修法只能靠 **spinoff 事件表核对**(新检查器);短期处置:**US 横截面研究剔除 MO 或事件表修正**;`clean_panel` 保留单向跳空、`data_quality_gate` 只拦 >100%,两道现有闸都放行它。**推论:sp500 PIT 宽 universe(~1200 只,同为 Yahoo)大概率有更多 MO 类污染**,spinoff 检查器应优先于宽截面复用。**② fornax jqdata 健康,但需要 CN 白名单规则**:5511 只抽 40,schema 完整、factor≡1、无 NaN/非正 close;26 个 |close/pre_close−1|>35% 旗标 = **22 个上市首日 + 4 个长停牌复牌日(gap>20 天),零无法解释**——A股首日/复牌无涨跌停是市场结构现实,fornax 扫描接进 data-health 时加「首 bar + 复牌日」白名单即可零误报。**③ 新鲜度**:两边快照都止于 2026-06-26(US 基线上次 seed / jqdata 快照),约一周陈旧——US 侧 `scripts/seed_market_data` 可随时增量刷,CN 侧续期依赖刷新 fornax `~/dataset`(部署线已有此项)。
- [ ] **EODHD L0 raw 归档(fornax data_lake,进行中 2026-07-05 启动)**:逐端点实测(报告 `src/quant/data/DATA_SOURCES_REPORT.html`,引新 source 前必读)发现当前 $29.99 档**就有退市股全历史**(LEH/ENRNQ 返回 200 全史)+ **spinoff 正确复权**(MO 两个分拆日 EODHD 正常,Yahoo 是幻影 −22%/−70%)→ ① **US 生存者无偏宽截面不再 data-gated**(上一条"破产票 Yahoo 已清空"对 EODHD 不成立,C7/C8/残差动量 US PIT 重跑解锁);② EODHD 是 `health.cross_source_reconcile` 的**真独立第二源**(YFinance/YahooChart 同源互查抓不到复权病,MO 类污染就此可根治)。`scripts/eodhd_archive.py`(standalone、断点续跑、预算感知每 250 请求向 `/api/user` 校准、`--loop` 跨 UTC 日)在 fornax `~/workspace/zc/data_lake` 归档:lists → t0 日内(1m≈120d **易腐**,S&P500 现任+核心 ETF+FX 主流+CC 头部 ~550 标的) → t1 全史 EOD(US ~61k 含退市 + FX 994/CC 1932/GBOND 105/INDX 1669) → t2 div+splits(spinoff 检查器原料) → t3 新闻情绪;合计 ~39 万 credits ≈ 4-5 天。**增量已原生(2026-07-06)**:重跑即刷新——文件缺→全史、退市→首拉后永久冻结、在市→从 max(已存日期)−7d 增量 + **overlap 校验**(EODHD 新除权除息会回溯重述全历史,重叠行不一致自动整票重拉,杜绝一文件两套复权基准);刷新节奏由 key 时间戳限界(EOD/日内≤日、事件/情绪≤月),`--only` 定向重拉;预算校准读账户级计数,本地+fornax 共享视图不超日额。**分层纪律已 CI 强制(2026-07-06)**:`tests/test_layer_discipline.py` AST 扫描——L0 路径标记(`~/dataset`/`data_lake`/`CN_DATASET`/`raw/eodhd`)只许 data 层碰,`quant.data.sources` 越层 import 禁止;6 个已判决老 CN 脚本 + `fornax_data_prep`(数据准备工具)进显式 legacy 名单只缩不涨(绕层代价=CN row-pick bug 家族,已付过)。**2026 新 alpha 全市场战役(进行中,2026-07-06 启动)**:专职 scout agent 搜集 65 条 2025-2026 公开发表因子(33 条 2026;`research/alpha2026_candidates.json` 逐条带来源/机制/公式)→ `quant.alpha.formulaic` 编译闸(AST 允许列表+负 shift 前视拒绝+安全内建,本地预检 64/65)→ `research/alpha2026_sweep.py` 全市场幂等扫描(us=lake 退市票+sp500 PIT 掩码 / cn=jqdata long-only / fx+crypto=lake;**n_trials=133 计划数,DSR 为整场付费**;ledger 去重、数据不足 SKIP 下轮自动补)。fornax tmux `a26_sweep` 循环,CN 先跑、US/FX/CC 随 t1 归档落地自动补。MO spinoff 污染已在扫描前修复(见上)。**CN 首轮(59 实验/56 族)全 REJECT**:最高 frog_in_pan 0.54、momentum_12_1 0.51(裸 Sharpe 过 0.5 但被 133-trial Deflated Sharpe haircut 拦,诚实),报告见 `research/alpha2026_report.md`。**架构收口(2026-07-06)**:①L2 分层修正——`quant.data.panel.ohlcv_panels(market)` 统一分发器(cn/us/fx/crypto),US 走新 `us_ohlcv_panels`=lake L1+SP500 PIT 掩码+clean,挖矿/门禁/部署共享同一去幸存者 universe(此前 sweep 内联掩码=架构味道,已归位);修 US 半拉子 universe 幂等 bug(≥400 成员才判)。②归档器并发化(延迟受限 9.5→并发 12×,t1 5天→<1天,令牌桶限速 + 线程安全 Budget,TDD)。③编排器 `scripts/alpha_pipeline.py`(archive→stage→mine→sweep→report 全幂等 cron 友好)+ 分阶段报告 `quant.experiment.report.staged_alpha_report`(纯函数)。④文档 `docs/deep/data-layer-and-automation.md`(L0/L1/L2 分层 + 自动化链路 canonical 中文页)。⑤三张收口票(2026-07-06):dashboard/CLI 基线走同一 L2 clean(`load_us_stock_panels(clean=True)`,固定篮子无 PIT,真实基线 no-op)、FX/crypto L2 行为钉死(`test_lake_basket_l2_golden`,注入垃圾源验证 clean)、组合级 e2e 漂移(`sampled_e2e.book_weighted_gap` 按 book gross 权重聚合各腿 gap→整书漂移数,verdict 取 median 与 book 更差;彻底的组合级事件引擎仍 TODO)。⑥**alpha 自动生成器(2026-07-06)**:`quant.alpha.generator`(14 机制族×窗口模板化排列组合→70 单窗口+91 复合,全 compile_formula 保证 AST安全/因果/higher=long,确定性)+ `research/alpha_factory.py` 两阶段漏斗(生成池∪65 网络种子去重→rank-IC 预筛→入 vault 因子库→gate_vault_factor 过双闸门,**n_trials=整池 N 让 DSR 为整个搜索付费=不做 p-hacking 机器**;幂等键=公式哈希)。实测 CN limit=30:29/30 过 IC 筛全入库过闸全 REJECT(诚实)。接进编排器 `factory` phase,fornax routine 自动跑。**crypto 高 Sharpe 因子组合探针(2026-07-06,`research/crypto_ensemble_probe.py`)**:factory 在 crypto 挖出裸 Sharpe 0.8-1.36 的因子,查其相关+组合——**book 收益平均成对相关仅 0.135(中位 0.105),skew(1.36)与其余负相关**=真·低相关不是同一赌注;但**等权组合后 Sharpe 反降到 0.94(<最好的单个 1.36)、dsr_prob 0.17@n_trials=170 → 仍 REJECT**。三点教训:①单个 1.36 是 170 池里 max 的选择灌水,组合把选择运气平均掉→0.94 才是诚实期望;②DSR 仍为整搜索付费;③底层瓶颈=crypto 仅 7-8 标的、L/S 每边 1-2 币 book 太薄。**结论:低相关组合过闸靠的是 breadth(A股千名那种),不是小 universe 上叠信号——组合最大价值是暴露单个高 Sharpe 有多少是运气。** **US/A股泛化(`research/ensemble_probe.py --market`,2026-07-06)**:泛化探针跑 US/CN 时暴露一个 factory **真 bug**——`_fid` 用 hash(公式),公式跨市场相同→同 factor_id 碰撞,`overwrite=True` 让最后跑的 crypto(6列)覆盖了 CN/US 的 vault 面板,探针 reload 到错市场数据→组合退化。修:`_fid(market,family,formula)`→`af_<市场>_<族>_<hash>` 市场特异(ledger 判决无碍,过闸时面板正确;仅 vault 因子库被覆盖)。修后 `ensemble_probe` 改自足重算(不依赖 vault,规避污染)。**另一 bug 同轮修**:`report._markets` 对混合 ledger(新行有 market 列/旧行 NaN)把 `str(NaN)="nan"` 当有效值→旧行误分类,改 nullable string 回退 exp_id 解析。**US/CN 干净结果(2026-07-06)**:**US(795 名)平均相关 0.074(极低,比 crypto 还散)但个体 Sharpe 仅 0.15-0.31(弱)→组合 0.24/dsr_prob 0.02**;**CN(1840 名)个体 0.48-0.53(尚可)但平均相关 0.911(极高,前10"不同族"其实同押 A股短期反转一个主导效应)→组合 0.35<个体 0.53(无分散化)/dsr_prob 0.04**。**跨市场定论:组合过闸需"够强 × 低相关 × 真 breadth"三者齐全——US 缺强、CN 缺正交、crypto 缺 breadth,无一凑齐,全 REJECT 且 dsr_prob 无一近 0.95。低相关组合不是免费午餐;CN 0.91 尤其证明"以为组合 10 个因子实则重复押一个"。** BRK-B 修复使 US 793→795。**Follow-ups**:[x] ~~`EODHDEODSource` L1 adapter~~(2026-07-06 落地:`data/sources/eodhd_eod_src.py`,daily 含退市票,close=vendor close 与 Yahoo 同口径/`adjusted=True` 切 total-return,不设 registry 默认防基线混源;录制真实报文 fixture + 换源等价测试 `test_source_swap_equivalence.py`,实测 SPY/AAPL 2024-25 两源逐位一致);[x] ~~`cross_source_reconcile` 接 EODHD vs Yahoo 全基线扫一遍~~(2026-07-06 首扫,`scripts/reconcile_eodhd_yahoo.py`,~90 credits/轮):**71 ok / 10 warn / 9 fail**——①MO spinoff 污染被独立源正式抓到(divergent 含两个分拆日,检测已用双源录制 fixture 钉进回归测试);②新信号类:**半日/极端日收盘打印差**(相邻日成对、corr=1.0、次日回归,集中 ETF——单日事件研究要避开);③教训:跨源对账必须先统一拆股基准(EODHD close 是原始 as-traded!WMT 拆股日 −66% 假崩盘,`split_adjust` 已内置),首扫未折算曾假报 46 fail;[ ] t0 每周重跑前向累积(cron/routine);[ ] 订阅决策:**All-In-One $99.99 只买 1 个月**拉 earnings 日历(真 SUE→US PEAD)/基本面/新闻历史再降档(月付随时换,见报告 §2;key 属 Tianqu He 账户,升档先打招呼)。
- [x] **~~期权/波动率数据层~~ → 已落地（2026-07-02，免费源）**：repo 之前**零期权数据**（只有 VIX 单点）。现在加了**波动率期限结构 + 隐含波动指数**，全免费无 key，都进 macro 层(`macro_panel` 直接读)：**① CBOE**(`CBOEIndexSource`,CDN)—— `VIX9D/VIX3M/VIX6M/VVIX`,committed **2006→今**;`macro.indicators.vol_term_structure(vix, vix3m)` = far/near 比(>1 contango / <1 backwardation,VXX roll 信号)。**② Deribit**(`DeribitVolSource`,公共 API 无 key)—— 加密 `DVOL_BTC/ETH`("crypto VIX"),chunked 全历史 **2021-03→今**,committed。默认源链现为 `EODHD→CBOE→Deribit→Yahoo`,各源 skip 不属于自己的 id。**数据够做**:期限结构感知 VRP、vol-carry、加密 VRP 择时(BTC 现有价格 + DVOL)。**还缺(gated)**:① US 股票**逐行权价 IV 历史**(真做美股 VRP 收割回测)—— 免费源只有快照(Yahoo v7 要 crumb),需付费(Polygon/ORATS/CBOE DataShop)或学术(OptionMetrics/IvyDB);② **Deribit 完整期权链**(逐行权价 IV/greeks,做加密 VRP 收割)—— 公共 API 有(`get_instruments`+`ticker`),但要独立 `DeribitOptionChain` 适配器(shape 不是 `(date,value)`),是更大一块,单开 spec。
- [x] **~~扩 sandbox allowlist~~ → 已解决（2026-06-26 维护轮）**：网络已全放行；新增 `quant.data.sources.yahoo_chart_src.YahooChartSource`（Yahoo v8 chart endpoint，多只个股/ETF 日线 OHLC 现成可取）。基本面/期权源仍需找镜像（Stooq 已上 JS PoW 墙、裸 HTTP 不可用）。
- [x] **point-in-time S&P 500 universe（去 survivorship，2026-06-26 落地）**：`quant.data.universe.SP500Universe` + `sp500_close_panel`，读 committed `market_data/reference/sp500_constituents.csv`（fja05680，含已剔除的票，27KB）。按历史时点成分掩码、跌出指数自动清仓。**这才是 C7/C8/残差动量的真正解锁** —— 它们各被一轮 agent 在"当前大盘幸存者"窄 universe 上跑过（branches `agent/strategy-2026-06-26-{bab,residual-momentum,high52w}`），**全因 survivorship + 缺横截面广度被拒**（BAB −0.33、残差多空 0.03、52wh 是动量换皮），但那不是终判。**下一步必须在 PIT universe 上重跑这三个**才算数。注意免费数据两个坑：① 深历史（~2008 前）成分有缺漏（如 LEH 缺）；② 破产票价格 Yahoo 已清空 → 进 `missing`，退出日用保守亏损标记。成员价格不进 git（~1200 票太大 → 归 R2）。
- [ ] **跨轮数据持久化·低频（进行中 2026-06-26）**：云端每轮沙箱即焚、本地 DuckDB 跑完即失 → 用 git `data-cache` 分支存 per-symbol **CSV**（`CsvBarStore`，append-only + 去重；git packfile 对文本增量压缩极好，日线全 universe 才 ~2-3MB 打包）。`load_bars(store=...)` 走增量取数；routine 开头 `git fetch origin data-cache`、结尾 commit+push。**parquet 不进 git**（二进制无法 delta，会膨胀）。
- [ ] **跨轮数据持久化·intraday（未来，R2）**：上 1min/5min 时改用 **Cloudflare R2**（10GB 免费 + **出站永久免费** —— 对每 12h 拉数的 routine，出站费才是主成本）。存**分区 parquet**（`symbol/timeframe/year`），**DuckDB httpfs 直接远程查**（谓词下推/分区裁剪，不整份下载）。实测体量：中等 universe（50 美股+10 FX+10 crypto，1min+5min）~0.5GB/年 → 10GB 够数年；真正瓶颈是免费源 intraday 历史深度（Yahoo 1min 仅近 7 天、5min 近 60 天）→ 只能前向累积。需 R2 S3-兼容 creds 注入云端 secret 才动手；同一 `load_bars` 抽象换后端即可（加 `R2ParquetStore`）。

### ⚙️ 模块 · 实验/回测框架(gates/ledger/queue/engines)

- [x] **~~累计 DSR —— ledger 驱动的 `n_trials`~~ → 已落地(2026-07-04)**:`ledger.family_history`(历史累计 = 各行 `n_trials_effective` 的 max,幂等;老行回退 sum)+ `run_experiment` 默认 `effective_n = 本次 + 历史`(`use_ledger_trials=False` 退回)+ `trials_sr_std` 历史≥3 次时用实测 Sharpe 离散度(gate detail 带 `trials_sr_std_source`)+ `sweep()` 整格 `grid+prior` 不逐点重复计费 + scoreboard 新列 `cum_trials`/`dsr_prob`(CLI+dashboard 共用)。测试 `tests/test_cumulative_dsr.py`;原理节 `docs/concepts/multiple-testing.md` 已改写。进阶 ONC(有效独立 N)仍留待后置。(注:并行开发的 PR #97 为同功能等价实现,已关闭标记 superseded;其可打捞件——记分板 tab 改走 TESTED 纯层 `views.scoreboard_view` 的重构——留作小 follow-up。)原任务::现状 `n_trials` 是每次调用传入的局部值(sweep 传本次 grid size,`promotion`/`book` 靠调用者手传),跨多轮研究同一方向时历史试验被"遗忘",DSR 系统性偏松。业界实践(Bailey & López de Prado, DSR 原论文)= **记录每一次回测、N 取研究计划内该 family/direction 的累计数**——素材已在 append-only ledger 里,只差接回输入端。落地三件套:① ledger 按 `direction/family` 累计,`run_experiment` 默认 `n_trials = max(传入值, ledger 累计)`;② `trials_sr_std` 从 ledger 该方向历史 runs 的**实测 Sharpe 分布**估计(替代 `gates.py` 现在的 null 近似 `sqrt(ppy/n_obs)`);③ dashboard 记分板每 direction 显示「累计 N + 当前 DSR」。进阶(可后置):对试验收益相关矩阵聚类(ONC)估**有效独立 N**,避免同因子调参的相关格点过度惩罚。验收:用累计 N 复跑历史 ledger,scoreboard 出新列,gate 行为变化有 before/after 对照。背景见 `docs/concepts/multiple-testing.md` 的"已知缺口"节。**这也是 direction pod 军团的前置**:多方向并行研究时,per-direction 计数就是诚实的自我约束(军团越大 N 涨越快、gate 越严)。
- [~] **解耦「alpha 设计」与「自动测试队列」(业界规范架构,2026-07-07 设计 + 骨架已实现)** —— **骨架已落地(TDD,6 测试)**:`quant.alpha.spec.AlphaDef`(声明式工件,`content_id` 市场特异+内容哈希)+ `quant.alpha.providers`(`DataProvider` 协议 + `OHLCVProvider` + `resolve_bundle` 按 requirement 合并面板,未满足则 LookupError)+ `quant.experiment.alpha_queue.run_alpha`(数据无关:解析声明数据→compile_formula(names=bundle 键)→panel_signal→run_experiment→ledger,内容哈希幂等)+ `compile_formula(names=)` 支持非价量面板(pe/roe 等)。**已验证数据无关性**:value=-pe 的基本面 alpha 声明 `("ohlcv","fundamental")`,走同一队列、mock providers 注入 pe+close 过闸(`tests/test_alpha_queue.py`)。**剩余(follow-up)**:①把 generator/scouted/fundamental 改成产 AlphaDef 的 provider(现仍是 `alpha_factory` 耦合循环);②`FundamentalProvider`(CN cn_ashare / US EDGAR);③`alpha_factory`/`alpha_pipeline` 迁移成"枚举 providers→submit→run_alpha"薄壳;④累计 n_trials 跨提交记账接进 run_alpha。原设计:当前 `alpha_factory.py` 把"生成公式→IC 筛→过闸"耦在一个脚本里,生成器/scouted-json/基本面因子各自为政;想加基本面 alpha 或任何新数据源都得改工厂。业界范式(WorldQuant BRAIN、qlib workflow、pod shop 内部平台)是**声明式 alpha 工件 + 数据无关的测试队列**,两者互不知道对方细节:
  - **① `AlphaDef`(声明式工件)**:`{id, kind: formula|callable, expr/fn, data_requirements: [ohlcv|fundamental|macro|sentiment|...], universe, horizon, author, source, mechanism, hypothesis}`。alpha 是"数据+一个纯变换"的声明,不含如何取数、如何回测。存进注册表(文件/db,内容哈希去重)。
  - **② alpha 来源(providers,都产 `AlphaDef`)**:`generator`(43 机制族排列组合)、`scouted-loader`(alpha2026_candidates.json)、**`fundamental-lib`(value/quality/growth,声明 `data_requirements=[fundamental]`)**、手写、未来 LLM agent。加基本面 = 加一个 provider,**队列零改动**。
  - **③ 数据 provider 注册表**:按 requirement key 解析面板——`ohlcv`→`ohlcv_panels(market)`、`fundamental`→`cn_ashare.fundamental()`/EDGAR `pit.as_of_panel`、`macro`→`macro_panel`。**这是解耦的关键契约**:AlphaDef 声明它要什么数据,队列负责注入,新数据源即插即用。
  - **④ 测试队列/runner(数据无关)**:消费 `AlphaDef` → 解析所需面板 → 统一门禁(IC 预筛→purged-CV→DSR→成本→执行)→ ledger。幂等(内容哈希)、可续、并发;**累计 n_trials 记账**(family_history/n_candidates 已有)让 DSR 跨提交诚实。`submit(alpha_def)` 入队,`quant scoreboard`/report 出结果。
  - **迁移路径**:抽出 `AlphaDef` + `run_one(alpha_def)`(现 `alpha_factory` 循环体);generator/scouted/fundamental 改成产 `AlphaDef` 的 provider;`alpha_factory`/`alpha_pipeline` 变成"枚举 providers → submit → runner"的薄壳。**收益**:基本面 alpha、跨数据源 alpha、外部提交都走同一诚实漏斗;设计与测试各自演进。**验收**:一个 provider 产 fundamental AlphaDef、一个产 OHLCV,同队列过闸、同 ledger 记账,互不引用对方。TDD:AlphaDef 契约测试 + runner 数据注入测试 + 幂等/去重测试。
  - **基本面 alpha 是第一个消费者**:CN `cn_ashare.fundamental/valuation`(PIT 真实可用)、US EDGAR `pit.as_of_panel`。注意**经典基本面横截面已在 CN 测过(2026-07-04)大多 REJECT**(ROE/quality 0.06/−0.00、value/lowvol/turnover 全灭、PEAD 0.35<0.5);真正缺的是分析师预期(真 SUE),gated 需 EODHD 升档。所以基本面 provider 的价值不在重测经典异象,而在**基本面×价量复合**(value+momentum/quality+lowvol,声明多数据源的 AlphaDef)+ US 侧从未扫过的 EDGAR 截面。
- [x] **~~43 族穷举机制扫描裁决(2026-07-07)~~** —— 生成器 14→43 族(+10:峰度/下行波/RSV/MAD/日内/上涨日/残差动量/波动体制/换手变异/资金流;+19:效率比/纯动量/距低点/上行波/半波比/Parkinson/波动的波动/特异波/量能趋势/规模/VWAP/上影线/K线位/bar强度/MIN/尾频/RSI/CCI/布林z),全 OHLCV-only/因果/higher=long,生成器测试逐个编译+求值。`--no-pairwise --ic-threshold 0.02` CN+US 扫描:**381 实验全 REJECT**(报告 `research/alpha_factory_report.md`)。新族确实顶上榜——**US `upside_vol` 0.54 登顶、`min_crash`/`tail_freq` 次之;CN `overnight` 0.56 登顶、`turnover_cv`/`residual_mom` 前列**——但无一过诚实 DSR(CN 最高 dsr_prob 0.14、US 0.06)。**裁决:穷举更多价量机制不产生 lead,只抬高诚实 N,证明离线价量前沿有效**;价值是覆盖完整性 + 暴露各市场最强机制(US 偏尾部/半波、CN 偏隔夜/换手/反转)。**下一步价值在新数据轴(fornax ~/dataset:业绩预告/两融/期权/行业中性),不是更多价量公式。**
- [ ] **测试队列提速 + 外部依赖决策(2026-07-07 记;07-08 更新)** —— 穷举扫描实测 **~55 秒/因子**(CN 1840×4000 面板 × 5 折 purged-CV × 全闸,串行,借用机 load~22 抢核),43 族全扫要数小时,慢在**单因子门禁重 + 无并行**。决策:①**并行 gate 用 joblib**(run_experiment 是 CPU-bound,GIL 挡线程→必须多**进程**;`joblib.Parallel(n_jobs=N)` 包 `run_queue` 的循环,注意 ledger 写入要进程安全/或各进程写各自 exp_id parquet 再合,天然幂等)——核多时近 N× 提速,是正解;②**编排用已有的 Prefect**(`quant.scheduler.flows` 已在用)——`run_queue` 包成 flow 拿重试/并发/可观测,替代裸 tmux 循环;③**不引** Celery/Dramatiq/RQ/Redis——单借用机,幂等 ledger+tmux 够用,broker 是过度工程;④多重检验/DSR 记账保持自研(无库可替)。另:IC 预筛阈值可提到 0.025-0.03 减少进闸因子数(闸是成本大头,预筛便宜)。**验收**:joblib 并行后单轮墙钟 /N,ledger 无并发写坏;Prefect flow 化后 routine 可观测。**→ ①已落地(2026-07-08 查重发现)**:本条写入前 3 小时,另一 session 已把①合 main(e2b474c,07-06 22:46)——`alpha_queue.run_queue(n_jobs=)`,joblib loky 多进程 + worker 进程本地 bundle 缓存(避免从父进程 pickle ~350MB 面板)+ 每因子写各自 `<content_id>.parquet` ledger 行(并发天然安全),并行==串行等价由测试钉死(`tests/test_alpha_sources.py` 的 n_jobs 等价/幂等两例)。又一例多 session 撞车,决策票被等价实现抢先——查重纪律再次生效。**剩余(a) zoo battery 接 harness(新票,2026-07-08)**:耦合的 zoo 管线(`research/alpha_zoo_cn_full_e2e.py` + zz1000 链)仍是手写串行 `run_experiment` 循环,从未走 `run_queue`——fornax 重跑 CPU 100-140% 正是 1 核+BLAS 形态。等本轮复现验证收尾后,把 292 因子循环迁到 AlphaDef+`run_queue(n_jobs=)`(或给循环加同款 joblib 包装),作为**独立改动+重新验证**;验收 = 并行 verdict/Sharpe 与串行逐位一致(复用既有等价测试模式)+ fornax 墙钟 ≈/N。**约束:绝不混进复现轮**——逐位复现的证明力依赖与原跑完全相同的代码路径。**剩余(b)** ② Prefect flow 化、IC 预筛阈值提档照旧待做。
- [x] **~~策略栈(stack)维度落地~~(2026-07-07)+ 两张 follow-up 票**:混层事故(macro vol-target overlay 的 PASS 与横截面 alpha 同榜,被读成"6 个 alpha 通过",实为 2-3 个 overlay 的重复别名)→ ledger 加 `stack ∈ {alpha,overlay,book}` 维度(`run_experiment(stack=)`,legacy 按 family 前缀回填 `infer_stack`)、scoreboard/CLI 按层分段;命名避开数据分层的 "layer"(ADR-0001);根目录 `CONTEXT.md` 规范语汇 + `docs/concepts/domain-model.md` 领域页。**Follow-up ①(P1)overlay benchmark 闸**:overlay 层现仍用 alpha 的闸(DSR vs 零)在测,该问的是"vs 裸 benchmark 的净增益"——给 `run_experiment` 加 `benchmark=`(裸 book 收益),overlay 的 verdict 由 Δ(超额 Sharpe/尾部改善)判,52wh-vs-MA200 那次预声明守门就是它的手工原型。**Follow-up ②(P2)family 别名卫生**:`mvt_mom` ≡ `macro_vol_target_momentum` 同物两名让记分板虚增、累计 N 漏记——盘点存量 ledger 别名(数字逐位同=同一策略),在 scoreboard 加显式 alias 映射或迁移 family 名(注意保 family_history 连续性);dashboard 记分板 tab 也按 stack 分组(纯层 views 改)。
- [x] **策略级 golden e2e + 数据误用不变量(2026-07-06 落地)**:`tests/test_strategy_golden_e2e.py`——冻结 fixture(2018-25 AAPL/MSFT/SPY,digest 钉死)上跑真实管线,沿 bars→clean_panel→factor→VectorEngine **每层钉路标 digest**(行为变化在第一个移动的层红灯=自动定位;"数据变"和"逻辑变"两个独立信号;regold 仪式=同 PR 更新 GOLDEN+commit 说明,文件自带重生成器);`tests/test_data_misuse_invariants.py`——截断不变性(前视探测器)/价格尺度不变性(复权基准无感,MO 类错误探测)/store 乱序去重归一。**首日抓两真 bug**:`DuckDBStore.read_bars` 返回会话本地时区(违反 UTC 契约,coverage() 归一了 bars 没归一)+ CSV/DuckDB volume dtype 不一致(统一 float64 正典)——均先红测试后修,全量 1155 tests 零破坏。**扩展点**:EODHDEODSource 落地后,同一 harness 直接扩成 EODHD vs Yahoo 换源等价测试。
- [x] **~~pod 替换/重启生命周期~~ → 已做（Citadel 框架轮）**：`PodRiskLimits(relock=N)` 把 kill 从永久 latch 改成"锁 N 个 bar 后重开槽位、重置 high-water mark"——一个新 pod 顶替被终止的旧 pod。`relock=0`(默认)保持永久 latch 的快速向量化路径 byte-for-byte 不变。`tests/test_allocation_relock.py` 实测:开 relock 后长样本书尾部仍有资金部署、不再跑空。**更深一步**(未做):被 kill 资金按相关性显式定向流给存活 pod、以及真·新增独立收益流(而非同一流重置)——需要 onboarding 接口。
- [x] **~~组合级 e2e 闸·抽样路径~~ → 已落地(2026-07-05)**:`quant.experiment.sampled_e2e`(`sample_top_names` 按持仓成交额采样 + `sampled_e2e_check` 把每个 long 腿经 `WeightReplayStrategy` 重放进 NautilusEngine 撮合,同一 10bps 成本口径对比向量化腿的 CAGR gap)。**首次实测(vault vol120 book top-5,`research/sampled_e2e_vol120.py`)**:AAPL +15 / GOOGL +12 / MSFT −11 / META +112 / AMZN −518 bps/yr,**median +12 bps/yr → 向量化滑点假设在主导持仓上成立**;AMZN 尾部 gap 是高价票整数股+撮合细节,正是该检查要暴露的。**short 腿重放已落地(2026-07-05)**:NautilusEngine 的 `_Replay` 接了 SELL-to-open/cover(MARGIN/NETTING 账户本就支持负持仓,`_reconstruct_equity` 已正确 MTM),`WeightReplayStrategy(side="short")` 发短信号,`sampled_e2e_check` 同时采样最大 long+short 腿(表加 `side` 列)。**剩余(彻底解,未做)**:组合级事件引擎(整书一次过闸)。原文:NautilusEngine/promote() 是单标的设计,zz1000 月频 sleeve(~100 名)无法整书过闸。fornax zc 已装 nautilus 1.230。
- [x] **~~long-short 引擎(执行侧)~~ → 已落地(2026-07-05)**:研究侧 VectorEngine 本就吃 L/S 权重面板;缺口是**执行侧做空**——现已把短腿接进 NautilusEngine(`side="short"` 的 `WeightReplayStrategy` + `_Replay` 的 SELL 分支),dollar-neutral L/S 的短腿可经 `sampled_e2e_check` 过执行闸。**已知口径差**:向量化短腿=恒定权重日再平衡,Nautilus=固定股数,大单名行情下分叉(该 gap 正是 sampled_e2e 要测的)。`tests/test_sampled_e2e.py` +5 例。FX carry/value/reversal、BAB 的执行闸就此打通。**未做**:整书一次过闸的组合级事件引擎。

### 🖥️ 模块 · 应用/前端(web 研究台)

- [x] **~~A · React 外壳 + FastAPI + 因子实验室页~~ → 已落地(PR #128,2026-07-07)**:三层一缝——
  React(TanStack Query,参数驱动 refetch)→ FastAPI(`src/quant/web/`,`[web]` extra)→
  `quant.reports`(UI 无关纯报表模块,`quant.app.views` 迁来,Streamlit/CLI/web 三方共用)→
  committed `market_data/` 基线(离线)。Pydantic → OpenAPI → 生成 TS 类型保证前后端契约诚实。
  首个报表页(因子风险实验室)打通全链路。**Web 控制台自此是主研究界面**,Streamlit 仪表盘降级
  为 legacy 备用。
- [x] **~~全部 Streamlit 报表 tab 迁移~~ → 已落地(PR #136,2026-07-08)**:七个报表页(行情回测与
  数据健康/因子风险实验室/信号集成优化器/研究记分板(按 stack 分段)/宏观层/研究结论/更新日志)+
  registry 导航,全部离线跑在 committed 基线上——Streamlit 端能看到的内容,Web 控制台现已全覆盖。
- [x] **~~C · 架构/API 文档浏览器~~ → 已落地(PR #135,2026-07-08)**:按原计划全现成件组装、零自研——① `scalar-fastapi` 挂 `/api/docs`(默认 Swagger/Redoc 关停,单一正典文档面;`include_in_schema=False` 保 TS 契约零漂移);② `mkdocstrings[python]`(griffe 静态分析零 import)出 `docs/reference/api.md`(四大 ABC + `run_experiment` + `quant.reports`);③ `docs/architecture/module-graph.md` 模块图(边从真实 import 导出的 tier 级 mermaid + 源码链接表,手工维护,L0 硬规则仍归 `test_layer_discipline.py`);④ A 外壳新增"架构"页(Scalar iframe + 文档站/模块图/DeepWiki 链接卡)。验收全过:try-it + drill-down 可用、strict 绿、`schema.d.ts` 零漂移。选型依据:`docs/engineer/web-console-benchmarks.md`。
- [x] **~~B · 数据探索工作台~~ → 已落地(PR #137 + #138 vite es2022 修复,2026-07-08,spec `docs/superpowers/specs/2026-07-08-data-lab-design.md`)**:用户裁定 **Perspective 客户端模式**(后端切片返 Arrow IPC,浏览器 WASM pivot;不引 perspective-python)+ 数据访问 = **fornax 只读数据 API**(同一 FastAPI,catalog 端点按 host 如实报可用性——本地 bars/macro、fornax 上 lake/jqdata 面板亮起,部署验证就是 curl catalog)。落地:`/api/data/{catalog,symbols,bars/json}`(JSON 入 OpenAPI 契约)+ `/api/data/{bars,panel,macro}`(Arrow,`include_in_schema=False` 防契约震荡);**硬 bound = 日期窗必填 + codes≤100 + 窗≤1830 天(422 带原因)**,"大面板不整份进浏览器"由此保证;端点只走 store 直读(`CsvBarStore.read_bars`/`MacroStore.read`),**绝不触发 cache-first 网络拉取**。前端:数据工作台页(picker+symbol 搜索+日期窗+Perspective)+ K 线页(lightweight-charts v5)。**WASM 集成结论**:Perspective 3.8 的 `*.inline.js`(base64 内嵌 WASM)+ vite `build.target: es2022`(inline 构建用 top-level await)即零插件跑通,无需 CDN 兜底。**Follow-up(未做)**:服务端虚拟模式(perspective-python WS,>100 名交互需求出现再做)、IntradayStore 数据集(等 R2)、marimo ad-hoc 侧。

- [x] **~~统一因子目录(catalog)+ 因子库页~~ → 已落地(PR #143/#144,2026-07-08,因子库战役迭代 1-2)**:
  `quant.alpha.catalog` 把所有因子源归一成一个 `CatalogEntry` schema(id/族/公式/出处/license/风格
  tag,确定性 `style_tags` 关键词分面)+ join committed ledger 最优 run 给诚实 per-factor 判决;
  `GET /api/reports/factor-catalog`(任何缺源降级 200,`skipped_sources` 如实报)+ 前端 `/reports/factor-zoo`
  全量表(逐列排序/搜索/来源/标签/状态筛选)。**源(2026-07-08 全亮 2125 条)**:generator 1118 +
  qlib158/360 = 518(`qlib_lab/scripts/export_expressions.py` 隔离环境机器导出 JSON seam,pyqlib
  仍零 import 主环境)+ GTJA191 + WQ101(ta_cn)+ **ta 库 77**(bukosabino,MIT,新依赖进 `alphas`
  extra;pandas-ta 因 numpy2 依赖不可解析否决)+ scouted 65 + ledger 手写族 55。
  **ta 池过闸 battery(迭代 3,2026-07-08,`research/library_battery.py`)**:77 指标 → committed US
  基线(90 名,full OHLCV——`load_us_stock_panels` 本轮补齐 high/low)→ IC 预筛(|IC|≥0.015@fwd5,
  方向按 IC 符号选,n_trials=2x77=154 为整个指标x方向搜索付费)→ 仅 1 过筛
  (keltner_channel_wband,IC +0.021)→ 过闸 **REJECT**(裸 Sharpe 0.85,dsr_prob 0.57 被 DSR@154
  砍)。76/77 连预筛都不过——与"纯价量在美股大盘 IC≈0"的既有定论逐位一致,判决已归档 ledger。
  **scout 种子 r2 轮(迭代 4,2026-07-08,`research/alpha_seeds_r2.json` + `research/seeds_battery.py`)**:
  实时 arXiv 扫 30 篇 2026-07 论文,蒸馏 3 条净新公式(variance-ratio 多记忆 arXiv:2607.03858 /
  流动性恶化动量 arXiv:2607.01377 / 10d XS 趋势验死 arXiv:2607.01550),全过编译闸(负 shift 前视拒绝)→
  US 基线过闸(n_trials=30 为整个扫描-蒸馏付费)→ **全 REJECT(0.00/−0.33/+0.01)**——第三条正好
  给论文"短期趋势已死"盖章。exp_id 前缀 sdbat 与 fornax aq_* 空间隔离,不抢 PIT 宽截面重跑。
  catalog 支持多种子文件(`alpha_seeds_*.json` glob 自动收录)。
  **CN battery(迭代 6-10,2026-07-08,fornax 隔离 worktree)**:同一 ta 77 池上 hs300+zz500
  PIT(1840 名,2010→2026,long-only+MarketStructure)——**39/77 过 IC 预筛(US 仅 1/77,
  证实 A股是价量指标原生市场;IC 幅度 0.017-0.115)但 39 个过闸全 REJECT**:最好 ATR
  (IC +0.115/Sharpe +0.51)、ADX 系(0.40-0.49),被 long-only+T+1/涨跌停+DSR@154 联手拦下。
  定论:**IC 有、书不赚**——横截面信息存在但转不成可交易超额,与 alpha-zoo 中大盘"死于 2017"
  同构。39 行判决 parquet 已回传 committed ledger。部署教训:fornax main 领先 origin(routine
  未回传提交)时**不 force-push**,独立分支 + `git worktree add ../quant_battery` 隔离跑。
  tsfresh 池已加 `--pool tsfresh`(rolling-apply 慢,fornax tmux 长跑)。
  **Follow-ups**:[x] ~~catalog 收录 vault~~(#151,committed research/vault 5 个 qlib 因子已现身)
  [x] ~~battery 上 CN~~(见上)[x] ~~tsfresh battery~~(2026-07-08 本机流式跑完:193 specs,69 个 O(n^2) 病态计算器每 spec 60s 墙钟如实超时 SKIP(approximate_entropy/change_quantiles 系),9 过 IC 预筛全 REJECT(最高裸 0.87 被 DSR@386 砍;fornax 上 import tsfresh 挂起改本机跑);battery 已流式化+per-spec 超时)[x] ~~qlib158 实算~~(2026-07-08 本机 qlab mine us_dev_alpha158_lgb:LGBM 早停于第 1 轮(验证集零改善),test rank_ic=-0.0037<0.01 挖矿闸,0/1 入库——Alpha158+LGBM 在美股大盘 OOS 预测力为零,与全战役 US 价量判决一致)[ ] scout 种子 r3+(每轮 arXiv/SSRN 新扫,同 schema 落
  `alpha_seeds_*.json`,seeds_battery 幂等过闸)。

- [~] **Scout 洞见层(2026-07-08 落地 v1,进行中)**:`quant.scout.insights` 把「edge 在哪找」的
  方法论编码成六档定价(tier1 数据轴/容量角落/结构窗口、tier2 谁知道什么/执行层、tier3 公式空间=
  存档档,282 判决实证公式空间已死)——自动洞见(`quant insights` CLI,live arXiv/GitHub 按关键词
  分档,按日归档 `research/insights/YYYY-MM-DD.json` 幂等)+ curated 洞见(`post_insight`,agent 轮
  蒸馏写同一存储)→ `/api/reports/insights` → web「Scout 洞见」页(方法论卡 + 按日按档检查)。
  首日实测:31 auto(tier1=4/tier2=3/tier3=24)+ 4 curated。
  **Follow-ups(逐步放大)**:[x] ~~cron/routine~~(2026-07-09 cloud routine `daily-scout-insights`
  每日 01:30 UTC 直推 main,数据区直推纪律见 research/README.md)[ ] 新侦察源:Semantic Scholar/
  OpenAlex 引文图 fetcher(被引速度=「谁在用」代理,比关键词晚衰减)、交易所/监管公告 RSS(结构
  窗口档)、招聘 JD 数据源关键词(谁知道什么档)、HF datasets 新金融数据集(数据轴档)——每源一个
  fetcher 进 `quant.scout.sources`,分档器自动定价 [ ] LLM 蒸馏环:auto tier1/2 条目定期喂 agent
  轮产 curated [ ] 洞见→行动闭环:curated 带「下一步」字段联动 BACKLOG 票。
  **对标调研(2026-07-09,curated 洞见已归档)**:开源最近对标 = **微软 RD-Agent(Q)**(MIT,
  LLM 多 agent 闭环坐在 qlib 上挖因子)——我们已有 qlib_lab 隔离环境=接入座位现成;其 Validation
  无 DSR/PBO 记账,定位=**提案引擎,我们的闸门当处决法庭**。次级可借:AlphaAgent 的 AST 原创性
  正则(加强 factory 去重/n_trials 记账)、OpenBB MCP(50+ 数据源发现面,隔离接入)。
  [ ] **RD-Agent(Q) 接入评估票(2026-07-09 用户裁定路线)**:**优先结构借用零 key**——Claude Code
  (订阅驱动)扮演 Synthesis/Implementation 环(LLM 出假设+写因子代码+按判决迭代),提案进
  vault→gate_vault_factor 与 factory 同 n_trials 纪律;RD-Agent 原生引擎(LiteLLM 后端,需 API
  key,DeepSeek 最廉 <\$10/轮)仅在要对照「其提案质量 vs Claude 轮」时配一次性 key 跑 qlib_lab
  隔离评估。定位铁律:任何挖矿 agent = 提案源,判决权在我们闸门。验收 = 一轮完整
  「agent 提案 → 闸门判决」进 ledger。
  **数据/论文侦察接入原则(用户裁定)**:OpenBB 走**纯 MCP 连接**(独立进程+协议边界,零 pip
  耦合;平台 MIT 免费,商业 provider 每源单独 key 按需付,免费源 FRED/SEC/yfinance 零配置);
  论文工具(URSA/PaperScout 系)是论文原型**不接**,adapter 直接打底层免费 API
  (Semantic Scholar/OpenAlex)——比 adapter 打项目还薄一层。

### 📦 模块 · 组合构造/book

- [x] **~~ERC 权重 + 跨资产风险平价 sleeve~~ → 全部已合 main((a) routine 直落,(b) PR #94,2026-07-04)**:**(a) main 已落地**——`portfolio.allocation.erc_from_cov/erc_weights`(CCD 循环坐标下降,PD 协方差保证收敛;逆波动/等权解析锚点 + 一般协方差等 RC 性质均有测试)+ `allocate(scheme="erc")` 接入 book 层(默认 rolling_sharpe 不变);`tests/test_erc_weights.py`。**(b) sleeve 评估已实现于 PR #94**:`research/risk_parity_sleeve_e2e.py` + note——SPY/TLT/GLD/DBC 月频 ERC,全样本 2006→2026 **Sharpe 0.64 / MaxDD −19.9%**(SPY 0.53 / −56.5%),corr(SPY)=0.52;危机实测 2008 **−2.3% vs −47.9%**、2020 回撤减半、**2022 弱点坐实(−12.6%,即全样本 MaxDD 段)**;闸门全 PASS(DSR 0.97 @ n_trials=1);DBC 已种入 committed 基线。(#94 与 main 的 (a) 曾并行撞车,合并前已裁剪掉重复的 allocation 部分,脚本用 main 的 ERC 复跑,数字与 note 逐位一致——两份 CCD ERC 收敛同解。)原任务:(a) ERC pod 权重对照 rolling-Sharpe;(b) 跨资产 beta 底仓,2022/2008/2020 三段 regime 必须实测,不强求 OOS Sharpe ≥ 0.5 但须给相关性 + 危机数字。概念页:`docs/concepts/risk-parity-and-all-weather.md`。
- [x] **~~横截面出场管理(止损/止盈/移动止损)是不是缺失的机制?~~ → 已建 + 已证否(2026-07-07,fornax)**:质疑"我们只横截面选股买入、没设止损止盈,是不是很多票砸手里拖累 alpha"。**先补框架能力**:`quant.backtest.xs_exits.apply_exit_overlay`(把触发 stop/roi/trailing 的名字从触发 bar 起归零去现金、下次再平衡重入的权重变换;复用 `ExitPolicy`+`_roi_for`,sign-aware 多空;`exit_overlay_signal` 包成 SignalFn 插进 `run_experiment`,`market=` 结构强制在其后;close-to-close 是研究闸近似,真实盘中成交留 e2e 闸;7 个 TDD 行为)——hedge-fund book 该有的持仓级出场,补进框架方便未来工程化实盘。**再拿最强 lead(guidance-PEAD×动量)同一诚实闸门对照**(`research/xs_exit_overlay_probe.py`,hs300+zz500 @cost,n_trials=5 为出场搜索付费):**baseline(持有到再平衡)Sharpe 0.516 / MaxDD −0.53 / skew −0.15 是全场最好;每一档出场都更差**——stop −8% 砍到 0.21(紧止损把会均值回归的左尾锁死,skew 反恶化到 −0.23)、stop −15% 只砍灾难 0.458、+移动止损 0.193、roi+stop 0.389;**MaxDD 几乎没救**(最好 −0.49 vs −0.53,~4pp)。**裁决:止损不制造 alpha,在分散化的再平衡因子篮子上还破坏它**——① 单票暴跌已被宽度(几十上百只)稀释,不需要止损;② 真正压 PEAD 的回撤是**因子级/风格级**(2015/2017/2021 A股风格轮动整个 book 同跌),per-name 止损治不了相关性回撤。**"砸手里"直觉对单票集中 book 成立,对横截面分散 book 不成立。** 和 macro/52wh 归一类:出场/止损是**降险(而且这里连险都没降多少),不是 alpha**。框架能力保留(单票/事件策略、实盘风控限额、监管止损仍需要),但不作为横截面因子的默认。

---

## DONE（已落地到 main，shippable）

- **qlib alpha lab + vault**（PR #87-#91,2026-07-04 merge）—— 隔离 qlib 环境(`qlib_lab/` 独立 uv 项目)+ 统一持久化 `quant.vault`(factor/strategy/book 三层)+ 挖矿→门禁闭环(`gate_vault_factor`,n_trials 取挖矿候选数,DSR 为整个搜索付费)。表达式挖矿 + Alpha158+LGB 模型挖矿双模式;`qlab pipeline --recipe X` 一条命令跑完整 campaign(stage→dump→mine,fornax 一行 tmux)。**首轮真实结果(committed:`research/vault/` + ledger + docs/deep/qlib-alpha-lab.md + Streamlit 记分板 vault 区)**:24 候选 5 日前瞻,vol 家族(20/60/120)全窗口存活(rank IC +0.020~+0.026,n=2011 OOS 天),L/S 净 Sharpe 0.71-0.82、家族集成 0.81,但 P(real|31 trials) 最高 0.74 < 0.95 → 74 只宽度上诚实 REJECT。**~~下一步(P3)~~ → 已跑,诚实闭案(2026-07-06,fornax `qlab pipeline` 全场 + 回灌门禁)**:CN hs300+zz500 千名面板(1840 票,n=2054 OOS 天,14 候选含补齐的 vol60/120)——**挖矿侧 vol 家族三窗口全存活且量级更强(rank_ic −0.034~−0.036,负号=低波占优)+ 意外收获 klen(K线振幅,ICIR −0.199 全场最强)**;但**回灌门禁全 REJECT**:long-only 低分位书(A股无单票空,L/S 被 trade_mode 拦)净 Sharpe vol20/60/120 = +0.23/+0.33/+0.32(<0.5 验收线)、klen ≈ 0。**机制结论:宽度 ×27 证明低波 IC 是结构性的,但利润在短腿(做空高波/宽振幅彩票股),A股 long-only 收割不到**——与 cn_lowvol_e2e 全市场 0.32 逐位互证(vol60 0.325)。IF/IC 期指对冲版是已定案路径(残差反转轴已证市场中性化让此类信号变差)。**按 spec:千名面板未证明值得,qlib nested portfolio/meta-controller 对接不做**。过程中修出 `panel_signal` 的 tz 表示真 bug(naive 因子 × aware 面板 reindex 全 NaN → 全书归零,首跑 4×sharpe=+0.000 暴露;红测试钉死)。**运行纪律**:fornax main 分叉未动,推 `p3-main` 分支 + `~/workspace/zc/quant-p3` 隔离 worktree(updateInstead 生效)。
- **bb_reversion**（PR #1，已 merge）—— regime-conditioned Bollinger 均值回归。目前唯一真正进 main 的新策略。
- （main 上原有 12 个：cs_momentum, dual_momentum, dual_momentum_v2, momentum_tilted_rp, regime, risk_parity, topk_momentum_rp, trend_following, universal_rp, sma_crossover, grid）

---

## REJECTED / EXPLORED（已被反复做过，除非有突破性新机制否则不要再碰）

> 下面按 family 汇总。括号内是历史 PR 号。这些在**旧的松散验收**下大多"通过"了，但在收紧标准下都不达标 —— 主要靠 criterion-2 逃生口或单标的精选。**不要再产出同类变体。**

- **✅ CN alpha-zoo @ zz1000 月频 = 存活 lead(`research/alpha_zoo_cn.md`,2026-07-03)**
  中大盘死于 2017(pre +2.27/后 −0.38);**微盘 zz1000 + h=21 月频(IC@21d 0.09 预注册)翻过成本墙:超额 @20bps Sharpe +0.92(PSR 1.00 显著)、@30bps +0.61,2022+12%/2025+9% 无衰减模式**。可解释=K线反转族。边界:样本 8.5y(DSR 差)、微盘容量、未过 e2e。**下一步:e2e 闸+容量+进 Pod book。**(e2e 已过 2026-07-03:抽样 Nautilus 差仅 0.7-1.7%/8.5y,两闸 confirmed;30% 问题实测:杠杆是负优化(vol drag),集中平台期)
  **fund 增强首试失败(2026-07-03)**:3 个 PIT 基本面特征(roe/净利同比/换手)被成员相对覆盖率过滤误杀(<40%,原因待 probe:疑 pubDate 对齐或 CnPanel 掩码交互);且 3 慢特征混 300 快特征会被 ridge 淹没。**已解(2026-07-03)**:覆盖 3.3% 是 **cn_ashare.fundamental() 框架 bug**——`reindex(method="ffill")` 按行捡取、丢掉所有早前公告;修法 = pivot 先 `.ffill()` 再对齐(回归测试钉死,37c8f70)。**作废清单(2026-07-03 终版盘点)**:同款 row-pick bug 也在老脚本自带的 `_fundamental_panel` 里(`cn_factors_e2e` 定义、`cn_factors_refined`/`cn_pead_variants` 复用、`cn_pead_strategy` 同款)——**这四个脚本的基本面结论(含"PEAD 是 lead"、ROE/quality XS)全部作废**(跑在 ~3% 覆盖上);已就地打补丁(.ffill()),重跑可得干净数。注意:修后的新实验(pead3/4/事件窗)已覆盖 PEAD 假设(0.35/REJECT);**ROE/quality XS 已在干净数据重跑(2026-07-04):REJECT(0.06/−0.00)**;lowvol/reversal/turnover 同 REJECT;pead_yoy 0.80 被截断闸抓到老脚本自带的月末掩码前瞻(transform("max") 看当月未来)+ DSR fail → 同 REJECT。**作废清单全部清账:所有基本面假设都有干净判决,全灭。** 慢信息线在 CN 的下一扇门只剩分析师预期/更细粒度事件数据(data-gated)。US 路径(pit.as_of_panel)逐 ticker 处理,构造上免疫,已审计安全。 修后 standalone PEAD 代理(净利同比 rank,月频 zz1000):**LEVEL 超额 +0.35 @20bps(REJECT,<0.5 门槛;近三年 +7/+7/+14 尚活)**,ACCEL 噪音。已试:事件窗 60d 版 **REJECT(−0.08,拼合反拖书)**;LEVEL 版 ρ=−0.11、50/50 抬书 0.92→1.04 但自身 0.35<0.5 门槛。**PEAD 线封存**(根因:无分析师预期数据,yoy 是弱惊喜代理)。fund-dense 复跑(bug 修后)确认:3 慢特征进 300 因子 zoo **零影响**(数字逐位相同)——"基本面当佐料"路线关闭,慢信息只能走独立 sleeve。

- **CN alpha-zoo 中大盘 —— REJECT:alpha 死于 2017(同 note,v5 衰减检验)**
  全样本过闸门(@20bps 超额 Sharpe 1.04 DSR-ok)**但分段 pre-2017 +2.27 / 2017+ −0.38**,2019 起年年为负 —— 量化私募爆发套利掉了中大盘价量反转。DSR 测不出"还活着吗",**子样本衰减是必须的最后一道闸**(教训入列)。管线本身完全验证可复现(score/books 已缓存 fornax data_cache)。**接棒课题**:zz1000/微盘(机构化浅)、日内、PIT 基本面(PEAD lead)、另类数据。
  301 公开因子(101+191 via ta_cn MIT + systematic)→ ridge(5d horizon 对齐目标,**embargo=4 purge**)→ long-only + MarketStructure(无做空/涨跌停/T+1)。**超额 vs 等权全场:@10bps Sharpe 2.15 / @20bps 1.04,DSR ok(n_trials=40)、显著、skew +2.3;@30bps 死(成本即命门)**。IC@5d 0.079(IR 0.73)。可解释 = K线实体反转族(KMID2/wq101#101/GTJA173 —— 散户日内过度反应回归)。**待做**:子样本衰减(2017 前/后)、CPCV/PBO 全 battery、LightGBM 对照、当 breadth sleeve 进 Pod book 拼 TSMOM/FX value、NautilusEngine e2e 闸。

- **alpha-zoo CN vs US 对照(2026-07-02,中间发现,已被上条收编)**:同管线 US top-300 IC 0.009 全 REJECT vs CN IC 0.058-0.079 —— 价量 zoo 只在散户驱动市场有 edge。首版执行层三漏(horizon 错配/成本墙/空腿不可交易)全部在 v4 修复。

- **alpha-zoo 集成(Alpha101 + Alpha158 式 49 特征 → rolling-ridge,`research/alpha_zoo_e2e.py`,2026-07-02,US 300 名 2008-2026)**
  裁决(**US 部分**):**REJECT / IC≈0**。rank-IC 0.0094(IR 0.06);LS Sharpe 日 −0.33 / 周 −0.86 / 月 +0.03,全 DSR FAIL、不显著;skew −13(日频红旗,月频 −4.4)。**教训:纯价量 ensemble 在美股大盘(相对有效 + 拥挤)预测力≈0** —— 和文献一致。top 特征 = 日内反转(alpha101)+ K线形态 + RSV。**下一步不是调参,是换战场**:①CN A-share(散户驱动、GTJA191 的原生市场)②预测 horizon 对齐 holding(H 日前向收益训练)③LightGBM 非线性 vs ridge。管线本身已验证跑通。

- **五高级 premia 多策略 book（`research/multistrat5_book_e2e.py` / `.md`，2026-07-01，fornax 宽 universe）**
  裁决：**REJECT / 不显著**。残差动量 +0.36、TSMOM +0.45、FX value +0.20 稳健为正；**BAB −0.30、特质低波 −0.14 为负**（印证 2018 后因子衰减）。危机凸性核心三腿（残差动量+FX value+TSMOM）**真正去相关**（ρ≈0.02/0.13/−0.03）、正偏（+0.78）、Sharpe 0.61、MaxDD −4.4% —— 但 DSR FAIL、MinTRL 157y ≫ 观测 25y、PSR 0.75<0.95 → 统计上不可分辨于 0。**教训：多因子 book 在干净宽 universe 上极少过 properly-adjusted 闸门；要过闸门需新证据（更高 breadth / 真正正交的新收益源），不是叠更多已衰减因子。** 数据坑：`us_close` 生存者无偏含微盘，必须价格≥$5 + winsorize 月收益，否则 artifact 炸书。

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

## 宏观数据层（2026-06-28 落地，新品类）

第一个**宏观数据层** + 指标 + 仓位叠加层 —— 给"指导仓位/牛熊管理"铺好地基。

- **数据**:`quant.data.macro` —— 源无关(`MacroSource`),EODHD 现用 + Yahoo 免费兜底(`CompositeMacroSource`),git-friendly CSV `MacroStore`,cache-first `load_macro`/`macro_panel`。committed 基线 `market_data/macro/` 2004→今:收益率曲线(UST3M/2Y/5Y/10Y/30Y)、VIX、DXY、HYG/LQD、跨市场参照 SPX/EEM/EURUSD/BTC。CLI `quant macro` / `quant macro-ingest`。seed:`scripts/seed_macro_data.py`。
- **指标**:`quant.macro.indicators` —— term_spread、realized_var、VRP、credit_spread_proxy(代理,真 OAS 需未来 macro API)、`macro_risk_off_score`/`macro_risk_state`。全部 shift(1) 因果。可作 model feature 复用。
- **叠加层**:`quant.macro.overlay.MacroRegimeOverlay` —— risk-off 降险,ConstructFn 兼容(进 run_experiment),可链 vol_target。
- **EODHD 权限边界(2026-06-28 实测,付费月订阅,10万/日)**:✅EOD `*.GBOND`/`VIX.INDX`/`DXY.INDX`/`*.US`/`*.FOREX`/`*.CC` + sentiments;❌`macro-indicator`(GDP/失业率)、`economic-events`(日历)被 403 —— 已用 `EODHDIndicatorSource` 桩铺路,开通后删一行 skip 即用。
- **核心发现(`research/macro_indicators.md`)**:宏观状态是**跨市场一致的*波动率*定律**(risk-off → 更高前向波动,SPX/EEM/EURUSD/BTC 4/4 同号),**不是股票收益择时信号**(1/4)。→ **用于仓位 sizing,不用于牛熊收益择时**。VRP>0 是少数能用的降险 overlay(清 C2)。朴素 "risk-off 清仓" gate 在 V 型危机会误时(再证 #28/#45 裁决)。
- **前瞻式 vol target(已落地,`MacroVolTarget` + `research/macro_vol_target_e2e.py`)**:用宏观加权的前瞻波动预测做 vol targeting,**击败反应式 vol_target** —— SPX 上 Sharpe 0.78 vs 0.77、MaxDD −19% vs −21%、**COVID −4.7% vs −10.2%**(预判式提前降险,反应式太慢)。这解开了"连续 sizing 有效 vs 二元 gate 误时"的张力:**用宏观做连续 vol sizing,别做二元清仓。**
- **下一步**:把 `MacroVolTarget` 接进多资产组合构造器作默认风险层;开通后接 GDP/失业率/PMI 增长轴(与本轮的风险轴正交)。

_2026-06-28 更新。_

## 日内(1min)能力(2026-06-28 落地,3 阶段)

框架现在**能处理日内**了(数据→存储→回测→滑点),不再结构性无能。3 阶段全落地(spec 在 `docs/superpowers/specs/2026-06-28-intraday-*`):

- **P1 数据层**:`EODHDIntradaySource`(1m/5m/1h,`/api/intraday`,分块)+ `IntradayStore`(分区 parquet,`data/intraday/` **gitignored**,完整 BarStore→cache-first;R2-ready)+ `core/clock` 的 `bars_per_year`/`session_mask`。CLI `quant ingest -t 1m` 经 `is_intraday` 路由。**EODHD 日内深度:1m≈120天、5m≈600天、1h≈数年**(免费 Yahoo 1m 仅 7 天)。
- **P2 回测+滑点**:`IntradaySessionEngine`(镜像 VectorEngine,但 `session_returns` 把跨 >1.5× 模态间隔的收益置零→不吃隔夜跳空;市场无关)+ `backtest.slippage.intraday_cost_bps`(bar 级 价差+冲击+下限,进 `run_experiment(fee_bps=)`)+ `BTEngine(slippage_perc=)` 事件驱动校验。`engine.py` 改惰性导入修了潜在循环。
- **P3 第一个日内 alpha**:**日内动量(Gao-Han-Li-Zhou)REJECT**——SPY 5m 净 Sharpe −0.85(0.5× 成本仍 −0.46,样本里偏反转)、DSR FAIL、跨市场全负(AAPL/MSFT/BTC)。能力端到端跑通,信号诚实失败,印证"日内 alpha 难"。`research/intraday_momentum_e2e.py` / note `research/intraday_momentum.md`。

**日内的两道墙(给后续)**:① 数据深度——1m≈120天/5m≈10个月,样本饥饿,需前向累积(`load_bars` cache-first 已支持,routine 每轮累积)或 R2;② 成本墙——per-minute 信号必死(smoke −188 Sharpe),只有低换手(≤1 trade/day)有戏,且防偷看要比日线严三倍(fill/点差/延迟)。**别再做 per-minute 微结构变体**,除非有 tick 级数据 + 真实撮合。

- [x] **前向累积 routine(2026-06-29,DONE)**:`quant.data.intraday_accumulate.accumulate(symbols, timeframes)` + CLI `quant intraday-accumulate -s crypto.spot.BTC/USDT -t 5m`。薄封装 cache-first `load_bars` 入 `IntradayStore`,每次跑把最新 bar 追加、coverage 向前棘轮。已实测:本地已累积 **82,727 根 5m BTC(2025-09→今)**。**低换手候选(≤1 trade/day)现已解锁**——但 10 个月深度仍不够过 DSR(墙①未消),真·候选研究等深度继续累积/上 R2 后再做,别用 10mo 出"确认"结论。

_2026-06-28 更新。_

## A股数据层 + 远程 fornax 架构(2026-06-29 落地,重大新品类)

**本地 Claude × 远程算力** 架构落地:借用服务器 **fornax**(SSH `chi-chenheng`,104核/377G/8×3090)。框架装进远程 conda `zc` 环境,凭证(`.env` + gh/git)= 本地。执行循环:本地编辑 → `git push fornax main` → `scripts/fornax '<cmd>'` 远程跑。完整协议见全局 `~/.claude/CLAUDE.md` 与 routine.md「执行环境」节。**注意远程用 `conda run -n zc`,不是 uv;只用后 4 卡 GPU。**

**A股数据(`~/dataset/cn_stock`,jqdata,只读)解锁了之前全部 data-gated 的横截面/基本面题**:5511 股日线 OHLC(2005→2026)、财务三表、**PIT 指数成分**(HS300/ZZ500/ZZ1000/SZ50)、行业。A股同时具备横截面广度 + 基本面 + 去幸存者 universe → **C7 BAB、C8 横截面52周高点、残差动量、PEAD、Quality/Value 现可在 A股 PIT universe 上做(升 P0)**,不再 data-gated。

**架构 smoke(`research/cn_ashare_smoke_e2e.py`)**:远程跑通框架 gated harness(HS300 PIT 939 名 ever-member,2005→2026)。两个快测因子**都 REJECT**(仅验管线):
- `cn_xs_reversal`(5日横截面反转):full Sharpe **−2.58**、−99% 回撤 —— 高换手 × 成本墙打死(再证项目"高换手微结构 alpha 死于成本")。
- `cn_xs_momentum`(12-1):full Sharpe **0.20**(弱)、COVID +1.23 / 2022 −0.62、DSR FAIL。
- **教训**:A股横截面**别做朴素高换手反转**;朴素动量弱。真机会在**基本面题**(PEAD/Quality/Value)和**低换手 BAB/残差动量**,且必须扣 A股真实成本(印花税 5bps 卖方 + 佣金 + 涨跌停不可成交 + T+1)。

**caveat / 基建 TODO(A股)**:① cn_stock 价格 `factor` 全为 1.0 → 未做分红复权(或已前复权),长持因子需向 chenheng 确认下载口径;② smoke 只过滤了停牌(`paused`),完整版要建模涨跌停(`high_limit/low_limit`)+ T+1 + 卖方印花税;③ 完整接入仍 TODO:[ ] `cn.stock` DataSource + market yaml + Symbol 解析;[ ] A股 PIT universe helper(仿 `SP500Universe`);[ ] A股成本模型;[ ] 财务三表→基本面因子 loader。

**5 因子 e2e 扫描(`research/cn_factors_e2e.py`,2026-06-29,HS300∪ZZ500 PIT,月度调仓,基本面按 pubDate 无前视)**:

| 因子 | Sharpe@10bps | MaxDD | @20bps | 机制 |
|---|---|---|---|---|
| **PEAD(净利同比) ★lead** | **0.74** | -29% | **0.60** | 盈余漂移,零售反应不足。**扛 2× 成本**、72d 持仓、20y +132%。**最强 A股 lead** |
| 质量·ROE | 0.19 | -48% | 0.08 | 弱 |
| 换手率(低换手) | 0.10 | -62% | 0.03 | 弱,DD 巨大 |
| 低波动(20d) | -0.20 | -60% | -0.32 | **L/S 形式在大盘股上竟为负**(文献是 long-only tilt 强;短高波腿在牛市被打) |
| 月度反转 | -0.31 | -63% | -0.52 | 即便降到月度仍弱(日频版 smoke -2.58 死于成本) |

- **裁决**:5 个全 REJECT 严格验收(无一 Sharpe≥1.0)。但 **PEAD 是真 lead**:0.74、扛 2× 成本、低 DD,DSR P=0.88(差 0.07,且是"试5个"的诚实 haircut——PEAD 是强先验异象,confirmatory 而非 data-mined,焦点化后大概率过)。**下一步聚焦 PEAD**:① 用标准 SUE(标准化超预期)替代裸 YoY;② event-time 持仓(pubDate 起 60d);③ long-only 可部署版(A股难融券做空);④ forward OOS。这是 5 个里唯一值得做成 PR 的。
- **教训**:A股低换手基本面(PEAD/质量)> 量价因子(反转/换手/低波 L/S 在此 universe 全负或弱)。量价 L/S 的巨大 DD(-60%)源于 A股风格剧烈轮动(2015 小盘泡沫 / 2017 / 2021 切换)的因子崩溃。**A股真机会在基本面 + 事件驱动,不在量价 L/S。**

**工程化/风控消融(`cn_factors_refined_e2e.py` + `cn_pead_variants_e2e.py`,2026-06-29)** —— 回答"为啥 DD 高 / 工程化是否更好":
- **DD 高的三因**:① 裸因子是隐含**行业赌注**(行业中性化把换手率 DD 从 -62%→-39%);② **naive vol-target 加杠杆**会撬高 DD(低波组合被 lever 到 3x 够目标波动→崩,这是第一版 refined 反而更差的元凶);③ 20 年穿越 2008/2015 巨震,单因子 L/S 本就吃 -30%+。
- **工程化是因子相关的,不能无脑套**(PEAD 5 变体消融):**只降杠杆**(vol-target 仅缩不撬)PEAD 0.74→**0.79**、DD -29%→**-26%**(双改善 ✓);winsor 无效(盈余同比不靠异常值);**行业中性对 PEAD 倒退**(0.74→0.52,剥真信号);**纯多头崩**(0.11,A股长期 beta≈0 但巨震,多头被淹没→L/S 才对)。
- **refined lead = PEAD「裸 L/S + 只降杠杆」:OOS Sharpe 0.79、MaxDD -25.6%、Sortino 1.17、扛 2× 成本、20y +127%、72d 持仓。** DSR P=0.90(5-trial haircut;PEAD 是 confirmatory 强先验异象,若作 pre-registered 单假设 n_trials=1 大概率过)。**这是 repo 目前最强的 A股 lead,值得做成 PR**:下一步用标准 SUE(标准化超预期)替裸 YoY + event-time 持仓 + forward OOS。
- **成本敏感性平滑扛得住**(真 edge 标志):0bps Sharpe 0.94 / 10bps 0.79 / 20bps 0.63,CAGR 10.2%/8.4%/6.5%(对比日频反转 smoke 成本翻倍 -83%→-99% 的脆)。
- **vs Buy&Hold(等权全市场)+ 时间稳健性**:全样本(21y)B&H Sharpe 0.36 / MaxDD **-75%**(靠 2007/2015 泡沫拉总收益 +256%,但腰斩再腰斩没人扛);**近10年(2016→)B&H = -2.8%(失去的十年)、Sharpe 0.08**,而 **PEAD-D 近10年 +41% / Sharpe 0.69 / MaxDD -25.6%**。→ ① 市场中性 alpha **不靠市场涨**(A股十年不涨它照赚 7.4%/年);② **edge 在最近10年依然在**(0.79→0.69),不是远古数据残留 —— 多数因子近年失效,它没有。**部署形态**:long PEAD 篮子 + short 股指期货(IF/IC)对冲 beta(单票融券难,纯多头版被 beta 淹没 Sharpe 仅 0.11)。

- **⛔ 改判 REJECT(2026-06-29,可部署形态)** —— `cn_pead_strategy_e2e.py` 在**真实管线**(CNStockSource + `MarketStructure(cn.stock)`:单票禁空/涨跌停/T+1)+ SUE 信号 + 多篮子−股指期货对冲上重跑:**塌到 Sharpe 0.08(full)、forward OOS(2023-06→)= −0.92、DSR P=0.40**。**根因:之前 0.74-0.79 的 alpha 几乎全在"做空底部分位单股"那条腿,而 A股单票不能做空**;可交易的多腿对市场超额仅 0.08。**这正是 MarketStructure 层的价值——抓出"学术溢价=做空假象、落地即死"。别再把 0.79 当结果引用。** 详见 `research/rejected/cn_pead.md`。重启条件:有真实融券 borrow universe(可空底部 SUE 票)或更强的纯多头增强。
- **A股总教训(更新)**:量价 L/S 全负、PEAD 落地死于禁空 → **A股对"需要做空的横截面因子"系统性不友好**。下一枪应找**纯多头就有超额**的机制(指数增强 tilt)或**真能空的标的**(股指期货择时/期限结构,不依赖单票空头)。

**⚠️ A股数据处理铁律(2026-06-29,`cn_lowvol_e2e.py` 踩出来,以后所有 A股研究必守)**:
- **收益必须用 `close/pre_close - 1`,不是 `close.pct_change()`**。jqdata 价格 `factor` 全 1.0(**未复权**),有 841 起/335k 日的分红送转(**单日最大除权跳空 75%**),朴素收益把除息当暴跌、**剧毒于波动率因子**。实测同一低波策略:朴素 Sharpe **0.09** → 正确复权 **0.32**(3.5×)。`pre_close` 是分红送转调整后的前收,`close/pre_close` 才是真实总收益;回测把 `adj = cumprod(close/pre_close)` 当 close 传进去即可。
- **修了 `cn_stock.yaml` 印花税 `stamp_tax_bps: 50→5`**(注释写 0.05%=5bps,50 是 10× 错、2008 前老税率)。
- **低波 long-only(正确数据)= REJECT**:Sharpe 0.32 / CAGR 4% / MaxDD -32%,**跑不赢等权 B&H 的 0.56**(B&H CAGR 12.6% 但 MaxDD -72%)。低波只是"回撤减半"的防御版,不是风险调整的超额。详见 `research/cn_lowvol.md`。
- 已验证可复用管线:PIT universe + `MarketStructure(cn.stock)` + `market=`(242 年化 + trade_mode 闸)+ **月初(因果)调仓过 truncation 闸**。

## 5 市场 fan-out(2026-06-29,5 个并行 agent,新架构 + fornax 数据)

每个 agent 用新架构(`market=` 自动年化+trade_mode、`MarketStructure`、市场无关 `cross_section` 因子、`cn_panel`/`sp500_panel`/`UniversePanel`)在一个市场跑一个朴素单因子,过同一套闸门。**5/5 全 REJECT(都 DSR FAIL)**:

| 市场 | 因子 | 头条 Sharpe | vs 基准 | DSR P | 判定 |
|---|---|---|---|---|---|
| 美股 | 低波(long-only,25票基线) | 0.79 | ≈SPY 0.80,但 DD -24% vs -34% | 0.94 | REJECT(差一点) |
| crypto | 横截面动量(L/S,coinbase 9对) | 0.72 | > BTC 0.63 | 0.76 | REJECT |
| A股 | 12-1 动量(long-only) | 0.47 | < EW B&H 0.56 | 0.81 | REJECT |
| 商品 | 12月动量(L/S,12 个月频) | 0.30 | < 篮子 0.59 | 0.55 | REJECT |
| FX | G10 value(L/S,Fed H.10) | 0.08 | < B&H 0.15 | 0.45 | REJECT |

- **重要纠正:G10 FX value 旧 lead(~0.61)被证伪** —— 在更长更权威的 Fed H.10 面板(1975→,OOS 2000-2026)上重测,两种构造 gross 都 ≤0.12、net ~0.07,**那个 0.61 是旧 Yahoo 2003-2025 短窗口 + 有利的 2010s OOS 半段的 artifact,不复现**。FX value 是真·premium 但太弱,非可部署。
- **元结论(50+ 历史 PR + 本轮 5 市场共同指向)**:**任何朴素、公开数据、单因子,在任何市场都不是可部署 edge** —— 几乎都 Sharpe 0.3-0.8、过不了 DSR、且常输给买入持有。低波是唯一"真但弱"的(美股/A股都跑赢 B&H 的回撤,Sharpe 持平)。
- **下一步:停止单因子挖掘,转多因子/多资产组合**。这几个 sleeve 是**不同资产类别 → 结构低相关**,正统答案是用 `model.combine`(OOS IC 加权)+ `portfolio.construction`(risk_parity/vol_target)拼成多资产组合、测组合(alpha 在分散里)。候选:美股低波 + crypto/A股/商品动量(FX value 太弱踢掉)。若组合也过不了 → pivot 到"风险管理 beta"(低波+vol_target,卖回撤减半而非超额)。

### 多资产组合实测(`research/multi_asset_combo_e2e.py`)

risk-parity 拼 4 个跨市场 sleeve 的月度收益。**相关性矩阵证实分散假设成立**(两两 ρ **0.00-0.27**,商品跟谁都≈0):

| 组合 | 窗口 | Sharpe | MaxDD | vs 最佳单 sleeve | DSR |
|---|---|---|---|---|---|
| ex-crypto(美低波+A动量+商品动量) | 2005-2026,253月 | **0.83** | -27% | > 0.77 | P=0.74@3trials(**临界**,@1trial 过) |
| 全 4 sleeve(含 crypto) | 2021-2026,65月 | 0.62 | **-13.9%** | ≈0.61 | P=0.54 fail |

- **分散是真的、但只是温和**:组合 0.83 > 最佳单 sleeve 0.77,迄今**唯一上 0.8 的 book**;近窗口分散把回撤砍到 -13.9%。但**没到 √N 的梦**(us_lowvol risk-parity 占 0.59 主导、cn/商品偏弱、非完全不相关)。
- **仍卡 DSR(临界)**:n_trials=3 保守扣 P=0.74;当单一预注册假设(n_trials=1)则过。比单因子"齐刷刷 flat REJECT"是**质的改善**。
- **要真正过线 → 加更多不相关 sleeve**(分散收益随 N 累积):美股横截面动量(异于低波)、TSMOM/趋势(危机凸性、与横截面因子正交)、债/金 carry。N 从 3 推到 5-6 很可能过 DSR。**下一枪,不是放弃方向。**

### 顶级基金多资产 book + 趋势王牌(`research/multi_asset_book_e2e.py`)

加两个 sleeve:**美股横截面动量**(单独 Sharpe 1.03)+ **多资产 TSMOM 趋势/CTA**(单独 1.08,危机凸性,对股票因子相关仅 0.10-0.14)。5 sleeve risk-parity + 10% vol-target。**用滚动样本外权重(无前视)才诚实**:

| 构造(10% vol-target,2005-2026,253月) | Sharpe | CAGR | MaxDD | skew | DSR P@1 |
|---|---|---|---|---|---|
| 等权 | 1.02 | 12.1% | -18.7% | -0.44 | 0.81 |
| risk-parity 全样本权重 | 1.17 | 14.1% | -19.5% | -0.42 | 0.85 |
| **risk-parity 滚动 OOS 权重(诚实)** | **0.97** | 11.2% | **-15.4%** | -0.81 | 0.78 |

**危机年(滚动 OOS book vs SPY)**:2008 **-5.2%** vs -38.3% | 2015 +14% vs -0.8% | 2018 -1.3% vs -6.3% | 2020 +12.7% vs +16.2% | 2022 **-0.2%** vs -19.5%。趋势在崩盘里赚钱,book 回撤是 SPY 的 ~1/3、Sharpe ~2×。

- **从"单因子全 REJECT"到"机构级可部署 book"**:OOS Sharpe ~1.0、CAGR 11%、MaxDD -15%、危机稳健。分散假设成立(等权也 1.02,稳健于权重)。
- **DSR 仍 flag,但诊断清楚了:不是"没 edge",是负偏 skew -0.81 + 肥尾 kurt +3.2**(长多头股票腿尾部齐跌)。DSR 正确地对带左尾的 Sharpe~1.0 打折。
- **尾部管理实测(都做了)**:
  - **VRP/regime 降险 overlay(`quant.macro.overlay`)反而伤害**:skew -0.81→-1.17、DSR 0.78→0.76。原因:滞后的 regime 择时与 book 里已有的趋势 sleeve **冗余 + 误时**(砍在崩盘后、错过反弹)。**再次印证 macro 是波动率 sizing 定律、非收益择时**。
  - **超配趋势(45%)有效但不够**:trend 是正偏源,skew -0.81→-0.68、Sharpe→1.14,但 DSR 仍 0.84。
  - **5 个构造全稳定落 P=0.76-0.85,无一到 0.95** —— 负偏是多头股票腿的**结构性**属性,非单个 overlay 可消。
- **诚实终点 + 纪律**:**停手**。继续找"恰好过 0.95 的权重/overlay"= 多重检验作弊,正是 DSR 闸门要防的;且结果在 0.76-0.85 稳健,不是能诚实 tweak 过的刀刃。**book 是真·机构级结果(经济上可部署,Sharpe~1.0/危机稳健),DSR 的 0.85 是"很可能真但样本+肥尾下不到 95% 确定"的诚实置信**。真要过线需**新证据**(更长样本/日频→更多 obs 收紧 DSR、更多正偏 convexity sleeve、或前向 paper-trade 攒真 OOS track record),不是调参。

_2026-06-29 多资产组合 + 趋势 book + 尾部管理实测(诚实终点)。_

_2026-06-29 更新。_
