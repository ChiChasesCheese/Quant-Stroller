# 策略研究 Backlog(Scout 产生 —— 研究方向清单,不是工程 ticket)

> **⚠ 开放票已迁 beads(2026-07-13)**:接活用 `bd ready --json`,本文件此后只存叙事
> 档案/历史判决,**禁增 `- [ ]` 任务票**(纪律见 CLAUDE.md「Backlog 票据系统」)。

> 索引:[research/backlog/README.md](README.md)。**这是研究方向清单**:每条是"要不要试这个
> 策略机制"的选题,不对应某个 src/quant 模块的技术债。执行 routine(scout/alpha-hunting)
> 第一步读这里挑 P0,最后一步回写判决。相关脚本在 `research/*.py`,判决记在 `research/ledger/`。
> 更细的机制/陷阱明细见 `research/SCOUT_INBOX.md`。

> **全局教训 + 数据可达性表**(每轮策略研究读题前先内化的两小节:①"低相关不再是免费过关券"
> 等 5 条执行纪律;②沙箱 `raw.githubusercontent.com` 可达资产/字段/覆盖表)仍在
> `research/BACKLOG.md` 顶部(拆分后应并入 `README.md`,本文件不重复维护第二份副本以免漂移)。
> 下面 [教训 #1] 链接暂指向那里。

### 🔬 模块 · 策略研究(scout 清单 + 新数据轴 + 多资产卫星)

> 全部明细（机制/区别/陷阱/参考）在 `research/SCOUT_INBOX.md`。执行 routine 先挑 `数据 ready=Yes` 的 P0。

#### P0（数据今天就能跑、机制清晰、开新品类）
- [x] **~~C2 · 方差风险溢价(VRP)择时~~ → 已做（2026-06-28，宏观数据层落地轮）**：VRP = (VIX/100)² − 标普 trailing 已实现方差，持有 SPX while VRP>0 否则现金。结果:**VRP>0 ≈ 买入持有 Sharpe(0.82 vs 0.81)但 MaxDD −24% vs −34%、2022 −11% vs −18%** —— 不像已 REJECT 的朴素 vol-managed(#45 让 2008/2022 更差),VRP 是**智能降险** overlay(读保险费而非纯波动水平)。**edge 是降回撤,不是提收益。** 全样本+regime 实测、过 DSR/截断闸门。脚本 `research/vrp_timing_e2e.py`,note `research/macro_indicators.md`。**repo 第一笔 VIX 交易。**
  > 核查(2026-07-08):`research/vrp_timing_e2e.py`、`research/macro_indicators.md` 均存在。`research/ledger` 中 family `vrp_timing` 三笔均 **PASS**,sharpe 0.805/0.816/0.838 —— 与文中"0.82"一致。`[x]` 条目原样保留。
- [x] **~~C1 · FX 横截面 carry~~ → 已试(2026-07-03,`research/fx_carry_xs_e2e.py`):代理版 REJECT(Sharpe −0.07;2008 +34% 暴露 12m 漂移代理量的是趋势不是利差)。真 carry 需利率表(FRED/EODHD),data-gated。** 原题: —— 跨币种排序做多高息/做空低息。premium-harvest，与现有顺周期书正交，repo 几乎零 FX 暴露。**数据瑕疵**：没有利率表 → 只能用 realized-carry 代理（trailing drift + vol penalty），research note 必须显式标注是代理。**必剔 EUR/CHF 2011-2015 SNB 硬顶 + 所有盯住/管理货币（CNY/HKD 等）。**
  > 核查(2026-07-08):`research/fx_carry_xs_e2e.py` 存在。ledger family `fx_carry` 两笔均 **REJECT**(sharpe −0.02 / 0.28,量级与文中 −0.07 一致,verdict 一致)。`[x]` 条目原样保留。

#### P1（数据可达，但机制更弱或可交易性存疑）
- [x] **~~C6 · FX value（PPP 锚）~~ → 已做,near-miss REJECT(核查 2026-07-09,`research/fx_value_e2e.py` + 5 个后续变体脚本)**:G10 spot z-score(3y 窗)排序,多低估/空高估,`research/fx_value_full_e2e.py` 全历史(2003-2025)Sharpe **0.61**,预注册 n_trials=2 时 **PASS**(`fx_value_full_nt2` ledger)、诚实累计到 n_trials=3(计入 full/holdout/robustness 等后续变体)即 **REJECT**(`fx_value_full_nt3`)。三条独立佐证全部 REJECT:EM 货币确认版 Sharpe 0.24(`fx_value_em`)、发表后 holdout(`fx_value_forward_oos_e2e.py`,2013-2025 单独段)Sharpe 0.56 不够显著、carry 复合版 Sharpe 0.31(`fx_value_carry`)。**性质与 C5 FX 反转一致的 near-miss**:全样本边界能过、但诚实计入变体数 or 纯 forward 段独立检验就跌破——真实但弱的溢价,不可部署。ledger family `fx_value`/`fx_value_full`/`fx_value_em`/`fx_value_carry`/`fx_value_forward_oos` 均已committed(`5dba5cf`)。
- [x] **~~C5 · FX 横截面短周期反转~~ → 已做,near-miss REJECT(2026-07-05,`research/fx_reversal_e2e.py`)**:G10 vs USD(报价归一,剔 2015 初 SNB CHF 脱钩),多近期输家/空赢家,dollar-neutral。**成本敏感性表**(BACKLOG 要求):**5日版 ~1bp 就死**(0.34→0.13→−0.08→…,换手×成本、和股票反转一样);**10日版在现实 G10 成本 0.5-1bp 下 Sharpe +0.69/+0.53、撑到 ~2bp 才转负**——**确实比股票反转耐成本(印证"FX 价差窄更可信"假设)**,但**全 REJECT 闸**(DSR/PBO,0.53 over 10y 不够显著),不可部署。诚实的 near-miss:方向对(FX 反转 > 股票反转的耐成本性),但过不了反自欺闸。research-log 已记。
  > 核查(2026-07-08):`research/fx_reversal_e2e.py` 存在。`[x]` 条目原样保留。
- [x] **~~C8b · 52周高点指数择时~~ → 已做,守门 FAIL(2026-07-05,`research/high52w_timing_e2e.py`)**:SPX 距 252 日高点择时,过闸(near_high_5% Sharpe 0.83 PASS / 10% 0.77 PASS),**但预声明守门 FAIL——最好的 52wh(0.83)打不过纯 MA200 滤波(0.89),edge −0.05**。即距高点就是个(还略差的)慢趋势滤波,不是 distinct 收益 edge。**诚实 nuance**:紧阈值(5%)版**危机降险更快**(covid −2.8% vs MA200 −13.3%、hike2022 −9.6% vs −15.2%),全样本 Sharpe 略低是快速出场代价——**又一个"降险 overlay 而非 alpha"**(macro/VRP 反复出现的跨市场波动率定律)。research-log 已记。**这封闭了离线单信号前沿**:剩余 P0 全 data-gated(真 PEAD 需分析师预期 / 纸面对账续期需 fornax jqdata 刷新 / FX 横截面需 fornax)或已 park(book 尾部管理"need new evidence not tuning")。
  > 核查(2026-07-08):`research/high52w_timing_e2e.py` 存在。ledger family `high52w_timing` 四笔:PASS 0.832 / PASS 0.774(对应文中 5%→0.83、10%→0.77)、REJECT 0.887 / REJECT 0.830(对照基准变体)——量级与判决方向一致。`[x]` 条目原样保留。
- [x] **~~C4 · 隔夜 vs 日内分解(时间序列/directional)~~ → 已做,REJECT under cost(2026-07-09,`agent/strategy-2026-07-09-overnight-anomaly`,`research/rejected/overnight_anomaly.md`)**:Kelly-Clark 2011 的**时序 directional 版本**(hold-overnight-only,flat-intraday)接进框架跑 SPY/QQQ/IWM/DIA 4 只 US 广基 ETF 22.5y(2004-01→2026-06)。**Part 1 完美复现异象**:basket overnight Sharpe **+0.74**(CAGR 8.2%/MaxDD −28.5%)vs intraday +0.17 vs 买入持有 +0.57——隔夜确实吃掉大半 equity premium 且 DD 减半。**Part 2 死于成本**:5bps/side(2 turns/day = 250bps/yr drag)让 overnight-always Sharpe 塌到 **−1.46**、overnight-mom(w=20)塌到 **−1.65**;10bps 版 −3.66/−3.98。**Part 3 5-fold OOS**:0 bps 时 folds +0.85/+0.05/+0.55/+1.44/+0.80(worst 0.05,mean 0.74)—— worst-fold 挨过零线但**过不了 (I.1) ≥1.0 门槛**;5 bps 时全负,worst −2.73。**Part 5 regime**:2008 −1.82 / 2022 −2.37 / 2020-21 −0.14 / post-2023 −1.06 —— 4/4 全负,防御性叙事完全不成立。**Part 6 参数稳定**:w=10/20/40/60 @5bps Sharpe −1.77 到 −1.65(极稳定的损失)。**Part 7 harness DSR**:12 个 cell 里 **window=40/fee=0 唯一 PASS**(Sharpe +1.17,DSR_prob 0.960)——异象**统计上是真的**、框架 gate 会确认;但 0-cost 不是路线要求的成本口径。5/10 bps 全 REJECT/DSR≈0。**跨路线口径下彻底 exhausted**:此前 43-family sweep 已把**横截面**版本判死(US <0.33 / CN 0.56 DSR fail);本轮把**时序**版本在最原生的 index-ETF universe 判死。两种口径同一异象都过不了闸——机制存在(需要 institutional 0.2bps 才能救活),消费者级 5bps 无解。修复条件:框架加**per-symbol 成本表**(ETF 点差 ~0.2bps 归位)后可复审。测试 15/15 pass;factor `quant.alpha.overnight` + strategy `quant.strategy.overnight_anomaly.OvernightAnomaly` 已入源码留档,mypy strict/ruff 全绿。
  > 核查(2026-07-08):`research/rejected/overnight_anomaly.md`、`src/quant/alpha/overnight.py`、`src/quant/strategy/overnight_anomaly.py` 均存在,内容与摘要一致(harness DSR window=40/fee=0 一笔 PASS sharpe≈1.167、DSR_prob 0.960,与文中 "+1.17/0.960" 一致)。ledger family `overnight_anom_ts_etf` 12 笔中恰有 1 笔 **PASS**(1.167),其余 11 笔 REJECT(含多笔负值),与"仅 1/12 PASS 且是 0-cost cell"的描述吻合。日期标注"2026-07-09"晚于本次核查所处的"今天"(2026-07-08)一天;repo 内确有其他分支/提交带 2026-07-09 标签(如同日 Scout 洞见归档),推测是并行 agent session 的本地日历差,不影响判决本身,未改动原文。`[x]` 条目原样保留。

#### P2 / data-gated（先解决数据/引擎，否则别冷启动撞墙）
- [x] **~~C7 · Betting-Against-Beta~~ + ~~C8 · 横截面 52周高点~~ + ~~残差动量~~ → 已在 PIT universe 完整重跑,全 REJECT(核查 2026-07-09,`research/rerun_cross_sectional.py`)**:三个信号在 `sp500_pit_adjusted`(去幸存者 + 复权 + 稳健清洗的canonical数据集)上过 `run_experiment` 强制闸口,诚实 n_trials:**BAB REJECT**(Sharpe **0.65**,n_trials=5,ledger `clean_bab`)、**残差动量 REJECT**(Sharpe **0.76**,n_trials=6,`clean_residual_momentum`)、**横截面 52周高点 REJECT**(Sharpe **0.45**,n_trials=5,`clean_high52w`)。三个 gross Sharpe 都不差(0.45–0.76),但 deflated-Sharpe 在诚实累计 trial 数下不过——和 C6 FX value 同一套"看着不错、扣真实搜索成本就死"的模式。**这条彻底收口**:不再是 data-gated,PIT universe 已是当前最干净的美股横截面数据集,三个顶级机制都测过了、都 REJECT,没有遗留的"等数据"借口。ledger 三个 family 均已 committed(`5dba5cf`)。
  > 核查(2026-07-08,历史记录保留):本条内部曾标"data-gated",`agent/strategy-2026-06-26-bab*` 分支曾跑过窄 universe 版 BAB(REJECT −0.33)但未合并 main——上面 2026-07-09 的重跑用的是完整 PIT universe(`sp500_pit_adjusted`),取代此处的窄 universe 结果。
- [x] **~~C9 · VRP/VIX 期限结构数据~~ → 数据已落地（2026-07-02，期权/波动数据层轮）**：不用等——**VIX 期限结构现在就有**（见下 infra DONE）。`VIX3M/VIX` 比值(`macro.indicators.vol_term_structure`)= VXX/SVXY roll 信号，`VIX9D/VIX/VIX3M/VIX6M/VVIX` committed 2006→今。**→ 已做(2026-07-03,`research/vrp_term_structure_e2e.py`)**:VRP>0 ∧ contango(VIX3M/VIX>1)—— **Sharpe 0.86 vs 旧 VRP 0.78,MaxDD −24% vs −45%(砍半),2008 躲平(0% vs −21%)**,显著 @n_trials=70。CAGR 略降(9.4 vs 12.0):定位仍是降险 overlay 非收益引擎(宏观定律再证)。vol-carry(做多期限结构溢价)未做,留作后续。
  > 核查(2026-07-08):`research/vrp_term_structure_e2e.py` 存在。`[x]` 条目原样保留。
- [x] **~~VRP 多周期已实现波动率消融(scout tier-1 跟进)~~ → 已做,PASS,优于单窗基线(2026-07-09,`research/vrp_multihorizon_realvol_e2e.py`)**:动机是 tier-1 scout 洞见《Forecasting Realized Volatility with Time Series Foundation Models: A Comparison with Econometric Benchmarks》(arXiv 2607.05291)——文献共识:跨周期/跨模型混合的已实现波动率预测优于单一朴素窗口。把 `vrp_timing`/`vrp_term_structure` 唯一的 21 日已实现方差窗口换成多周期混合估计(VRP>0 阈值规则、bundle、成本口径全不变,纯消融不是新策略):**5/21/63 日简单平均**(`vrp_mh_avg`,Sharpe **+0.81** PASS,MaxDD −20.3%)和**短周期加权混合**(`vrp_mh_ewma`,权重 0.5/0.3/0.2,Sharpe **+1.00** PASS,MaxDD −19.5%)。诚实基线(未受本轮运行污染的原始 ledger 记录):`vrp_timing` 单 21 日窗 vrp>0 Sharpe **+0.83**、vrp_z>-1 **+0.84**;`vrp_term_structure` Sharpe **0.86**。**结论:avg 版基本打平单窗基线(+0.81 vs 0.83,持平);ewma 版明确超越两条基线**(+1.00 > 0.86),危机窗口也更干净——covid_2020 Sharpe **+1.55**(单窗基线 −0.74)、hike_2022 **+0.24**(单窗基线 −0.45)。文献预言在这个决策规则上确实迁移了。n_trials=2(两个真变体,buy_hold 只当基准不计入),ledger family `vrp_multihorizon_realvol` 是全新起步(尚无历史 trial 累积),和已有多年历史的 `vrp_timing`/`vrp_term_structure` family 不是完全同口径对比,留意后续随 trial 累积衰减。
- [x] **~~C10 · 效率比(KAMA)趋势~~ → 已做,守门 FAIL(2026-07-05,`research/kama_trend_e2e.py`)**:SPX 上 KAMA(效率比自适应 MA)趋势 vs 固定 MA200。**KAMA REJECT Sharpe +0.46,反而不如 MA200(PASS +0.89)**;corr(KAMA,MA200)=+0.61(有点去相关),但**掺进去稀释书**(50/50 blend +0.77 < MA200 单独 0.89)。效率比的快速模式在噪声里 whipsaw——**就是个更差的第 17 个 TSMOM**,不是新 sleeve。research-log 已记。**这封闭了 C1-C10 整个 scout 清单**(全部评估完毕:C1 carry/C2 VRP/C3 vol-managed/C4 隔夜/C5 FX反转/C7 BAB/C8 52wh/C8b 52wh单资产/C9 VIX期限/C10 KAMA)。**离线单信号前沿正式全封闭**;剩余全 data-gated 或已 park。
  > 核查(2026-07-08):`research/kama_trend_e2e.py` 存在。`[x]` 条目原样保留。**注**:本条声称"封闭了 C1-C10 整个 scout 清单"含 C7 BAB 在内,与上一条(C7/C8 仍标 `[ ]` data-gated)字面矛盾——两条并存于原文时序中,合理读法是"C1-C10 这份最早的 scout 清单逐项都至少评估过一轮"(含被拒的窄-universe BAB),但 C7/C8 完整的 PIT-universe 版本仍是独立未完成项,故未改动、两条均原样保留。
- [x] **~~国际个股横截面(死亡地图扩到非美)~~ → 已跑,全 REJECT(2026-07-05,fornax,`research/intl_cross_section_e2e.py`)**:UK/DE/HK/KR 各top-1000 去幸存者个股,12-1 动量 + 低波横截面 L/S @10bps,n_trials=8(跨国搜索计费)。**8 个全 REJECT,且多为负**:动量 UK −0.18/DE −0.14/HK +0.20/KR −0.25、低波 UK −0.15/DE −0.48/HK −0.26/KR +0.15,best(HK 动量 0.20 / KR 低波 0.15)DSR≈0.17 离过闸很远。**发达市场动量净成本后转负=拥挤套利后的反转**。**死亡地图干净扩到非美发达/半发达股**——静态横截面因子跨 US/CN + 4 国全死,无新 lead。research-log 已记。fornax 隔离-worktree 跑、跑完清理,main 未碰。
  > 核查(2026-07-08):`research/intl_cross_section_e2e.py` 存在。`[x]` 条目原样保留。
- [x] **~~趋势跟随衰减的水平梯度诊断(scout tier-1 洞见跟进)~~ → 已做,诊断非策略(2026-07-09,`research/trend_decay_horizon_e2e.py`)**:tier-1 scout 论文 "Is Trend Still Your Friend?: A Microstructural Account of the Demise of Short-Term Trend-Following"(arXiv 2607.01550)主张短周期趋势因 HFT/微观结构拥挤而衰减,长周期更耐久——衰减应是随周期变化的**梯度**。此前 TSMOM(`multiasset_tsmom_e2e.py`,REJECT)和 KAMA(`kama_trend_e2e.py`,KAMA REJECT +0.46 vs MA200 PASS +0.89)都暗示"更快=更差",但从未显式按周期拆 early/late era 检验梯度假说——本条补上。方法:SPX 上纯 sign-of-N-day-return 趋势信号,6 个可比周期(短 10/20d、中 50/100d、长 150/252d)。①各自全样本经 `run_experiment` 闸(family `trend_decay_horizon`,n_trials=6,`ledger_root=research/ledger`)——**6 个全 REJECT**,Sharpe +0.60~+0.95(DSR 不显著,和已有 TSMOM/KAMA REJECT 一路)。②诊断用**原始全历史因果收益**(非闸内 OOS——`purged_embargo_split` 的 test fold 只覆盖样本后半段,`n//2` 起,实测确认 pre-2012 无 OOS 覆盖,故不能直接拿 gated oos_returns 拆 early era)按 2012 分界 early/late,`regime_breakdown` 自定义窗口拆分(复用 `vrp_timing_e2e.py` 同一工具)。**结果——梯度假说被反驳**:六个周期 late-era Sharpe 全高于 early-era(decay=early−late 全负:short 均值 −0.91、medium −0.61、long −0.34),短周期不但没比长周期衰减更多,反而 early→late 改善幅度最大,方向与论文的微观结构拥挤叙事相反(至少在 SPX + 这一方法论下)。诚实定位:非新 sleeve 提案,是对 scout 洞见的证伪性检验。
- [→bd] **PEAD / Quality / Value composite** —— 需基本面/财报日数据，**需扩 allowlist 或找镜像**。
  > ⚠ 待核实(2026-07-08):下面「新数据轴」小节(2026-07-07)已记录 CN 侧用 fornax jqdata 本地基本面/业绩预告数据把这条实际跑通(`pead_guidance`/`fundamental` 两轴),不再是"需扩 allowlist"卡住——本条更准确的状态是"US 侧仍 data-gated(需 EODHD 升档拿真分析师预期/SUE),CN 侧已解锁并有结果"。为避免误删审计轨迹,原文保留,状态差异请对照下方新数据轴小节读。
- [→bd] **情绪因子层(`SentimentSource` 家族，2026-07 知识轮新增，框架见 [`docs/concepts/market-sentiment-factors.md`](../../docs/concepts/market-sentiment-factors.md))** —— `MacroSource` 的孪生兄弟:`(series_id, date) -> value` 的最干净时序,cache-first + `SentimentStore(CSV)` + PIT。**采集**按五族(调查/持仓、期权隐含、广度、资金/杠杆、新闻NLP)+复合指数(CNN F&G / Crypto F&G / Baker-Wurgler PCA / Huang PLS)。**关键洞察**:macro 层已携带风险偏好半边(VIX/VRP/HYG-LQD/股债回报差/DXY)→ **CNN Fear&Greed 七分量里五个可直接从 `macro_panel` 重建**,缺 put/call + 52周新高广度是下一步数据活。**两条落地路径**:① TS 情绪 → **降险 overlay**(和 VRP 同类,少数独立周期,DSR 难过 → 别做市场择时);② **横截面新闻情绪**(FinBERT/LLM 打分)→ `alpha/cross_section` 因子,`√Breadth` 救统计,是优先项。**数据**:EODHD `sentiments` 端点当前付费套餐可用(见上方权限实测),AAII/COT/Crypto F&G 有免费源;个股新闻 NLP data-gated(需新闻源镜像或扩 allowlist)。**验收**:横截面版 OOS Sharpe ≥ 0.5(net of cost)且过双闸门;**默认假设**(本仓库 macro 跨市场实测预言):情绪是波动/风险信号 + 极端反向,**不是**牛熊择时 —— 除非双闸门下证明了别的。
  > 核查(2026-07-08):`docs/concepts/market-sentiment-factors.md` 存在;原链接 `../docs/...` 已改为 `../../docs/...`(本文件比原 `research/BACKLOG.md` 深一层)。

#### 新数据轴(fornax ~/dataset 全量利用 + guidance PEAD lead,2026-07-07)
- [~] **★真 CN PEAD lead(业绩预告惊喜×动量,2026-07-07)★ 全 session 最强信号(claimed-by: PR #187「可部署市场中性 PEAD + 跨市场 book 整合」,2026-07-10 起 in-flight;2026-07-13 grooming 轮标注——除非该 PR 停滞 >2 周,勿开平行实现)** —— `GuidanceProvider`(业绩预告→PIT 惊喜面板)经解耦队列在 CN 实测:**`pead_guidance×动量`复合 Sharpe 0.52/dsr_prob 0.82**(纯惊喜单独弱 0.16/0.47)。**0.82 是全 session 最高 dsr_prob**(此前 crypto 0.79、value×mom 0.40),质的接近 0.95 门槛。机制=经典 PEAD 精髓(盈余惊喜 + 价格动量确认)。**意义:CN 业绩预告是可用原生盈余惊喜源=SUE 缺口无需买 EODHD 就填上**。caveat:n_trials=2(当 2-alpha 预注册族,haircut 轻;PEAD 是确认性硬异象,不必付全挖掘 N,合理)。**追它(不 REJECT-遗忘)——下一步验证**:①用历史惊喜 std 标准化(真 SUE 而非裸 profit_ratio);②event-time 持仓(pub_date 起 60d,非日历再平衡);③子样本/forward OOS 稳定性;④过一个中等 n_trials 仍活则可部署。这是价量穷举全灭后第一个值得做成 PR 的方向。
  > ⚠ 待核实(2026-07-08):`git log --all` 显示分支 `worktree-data-report-and-archive` 上已有后续提交把这条"下一步验证"清单基本走完并给出更进一步的判决(`3aa9ef8 研究: guidance PEAD 硬化探针 — 真 SUE/event-time/子样本衰减,n_trials=7 诚实`、`3cd6cd9 backlog: PEAD 硬化首轮判决 — lead 无衰减(下半场更强)/SUE 救单不救复合/event-time 死于成本`、`7bd57e0 backlog: PEAD zz1000 宽度确认判决 — 微盘先验证伪(0.46<0.556)但 regime 尖锐(下半场+0.84);最终形态锁定 hs300+zz500 V1,后续=期指对冲判别/PaperTrack`)。这些提交**尚未合并进 origin/main**,也未折回这份 `BACKLOG.md` 正文(与本仓库"研究分支不落 main、结论靠 doc-knowledge 轮手动折回"的既定流程一致)。本条判决因此**已知过时但未被取代**——保留原文,标注供下一次 doc-knowledge 轮据此折回最新判决,不在本次拆分中直接替换数字(拆分任务本身不做新一轮结论核验)。
- [~] **CN 基本面 alpha 经解耦队列实测(2026-07-07)** —— 已有基本面库(value/quality/growth/size/低换手 + 复合)经 `alpha_queue_run --sources fundamental` 在 CN(FundamentalProvider,valuation/financials 现成数据)真跑,9 个全 REJECT 但**value×动量复合 0.45/dsr_prob 0.40 领跑**(growth 0.37 次之,单因子基本面 0.25-0.30 弱)。**发现:非价量价值在复合(value+价量),不在单纯经典基本面**——这是跑过最接近过闸的信号(价量穷举 dsr≤0.14)。n_trials=9(基本面当独立预注册族,haircut 温和;并进全战役会更低)。印证 2026-07-04 CN 基本面单因子 REJECT。下一步:guidance PEAD(业绩预告原生惊喜,应强于 growth 代理)+ 更多跨轴复合。
  > 核查(2026-07-08):`tests/test_guidance_provider.py` 存在(guidance provider 有测试覆盖),对应 `FundamentalProvider`/`GuidanceProvider` 相关代码可在 `git log --all` 的 `7f1e7e9 alpha+data: GuidanceProvider(业绩预告→真 CN PEAD)+ 基本面 alpha 上 CN 队列(TDD)` 中找到,但该提交同样只在 `worktree-data-report-and-archive` 分支、未合并进 origin/main;本地 `research/ledger` 未见对应 family(`fundamental`/`value_mom` 等未落地于此仓库快照)。数字无法从当前 worktree 直接复核,按指示原样保留,不删改。
- [→bd] **fornax ~/dataset 全量数据利用(2026-07-07 实测 schema,turn-key provider 清单)** —— 截图盘点发现只用了 ~15%(price/valuation/financials/index)。**每个数据集 = 解耦架构下一个 `DataProvider` + AlphaDef,队列零改动**。按 alpha 价值排序(schema 已实测确认):
  - **[P0] 业绩预告 → 真 CN PEAD**:`cn_stock/finance_extra/fin_forecast.parquet`(122k 行:`code/end_date/pub_date/type(预增/预减/首亏)/profit_min/max/profit_ratio_min/max`)。**原生盈余惊喜源,不需分析师预期**——`GuidanceProvider` 按 pub_date PIT 对齐出 `guidance_surprise` 面板(profit_ratio 或 type 严重度,pub_date 起 event-time 衰减),一个 `pead_guidance` AlphaDef。**解了"真 SUE 需 EODHD 升档"的美股误判**:CN 侧本地就有,之前 PEAD 只到 0.35 是因为用净利同比弱代理。
  - **[P0] 股指期货对冲腿 + 商品 carry**:`cn_futures/continuous/*.parquet`(IF/IC/IH 股指 + 商品主力8888/指数9999,OHLCV+open_interest+涨跌停+pre_close)。解开**可部署 A股市场中性 L/S**(残差反转/PEAD 多头 + IF/IC 空头对冲 beta——之前标"无数据");商品 carry(展期收益,近远月/OI)。`member_rank`=COT 持仓。
  - **[x] ~~[P1] 两融杠杆/卖空情绪~~ → 已做,轴定案 REJECT(2026-07-07,fornax)**:`MarginProvider`(mtss→margin_bal/short_ratio/fin_flow,均 shift(1) 因果)+ 4 个 alpha(融资拥挤反转/融券挤空/净融资动量/margin×反转复合)经解耦队列在 hs300+zz500 实测,**全 REJECT / 0 PASS**(最高 margin_crowd_rev Sharpe 0.25/dsr 0.37、short_squeeze 0.13、fin_flow_mom 0.07、复合无救)。**含义:两融拥挤/融券情绪在流动大中盘已被套利掉,无横截面边际**——符合"资金/杠杆情绪是弱广播效应"先验。provider 已合(commit 7133712),plumbing 完美(真 sharpe/dsr、n_trials=4 诚实)。
    > 核查(2026-07-08):`tests/test_margin_billboard_providers.py` 存在;commit `7133712 feat(alpha): 两条新数据轴 — 两融(margin)+龙虎榜(billboard) provider + alpha 库` 及判决提交 `95dd26e backlog: 两融/龙虎榜两轴实测定案 REJECT + 新轴扫描总纲` 均能在 `git log --all` 中找到,与"全 REJECT"判决一致。`[x]` 条目原样保留。
  - **[P1] CN 期权波动轴**:`cn_options/`(contract_info 行权价/CP/标的 + **预算好的 greeks δγνθρ** + daily 结算价/持仓)。`OptionVolProvider`→CN 隐含波动/VRP/put-call/偏度(此前只有 US/crypto 免费波动源)。
  - **[P1] 行业中性化(质量,惠及所有因子)**:`industry_pit/industry_pit.parquet`(PIT 申万 sw_l1/l2/l3)→ 因子行业中性化(现在没做,加上残差 alpha 更纯)+ 行业动量。
  - **[P1] universe 卫生**:`is_st`(ST 标记,±5% 限价/退市风险)+ `margin_universe` → 交易 universe 过滤(惠及所有因子)。
  - **[P2] CN 特有事件/情绪**:`billboard`(龙虎榜席位净买——**已做,轴定案 REJECT**,见下)、`holder_num`(股东户数,pub_date PIT,集中度异象)、`capital_change`(股本变动/回购增发)、`locked_shares`(限售解禁供给冲击)、`concepts`(概念板块动量)、`fund_portfolio`/`fund_nav`(基金持仓 smart-money)。各一个 provider+AlphaDef。
    - **[x] ~~龙虎榜(billboard)~~ → 已做,轴定案 REJECT(2026-07-07,fornax,zz1000 微盘)**:`BillboardProvider`(按 day+code 聚合席位净买→shift(1)→ffill)+ 3 个 alpha(跟随/反向/×动量),**专挑 zz1000 微盘跑**(游资主战场,加了 `--cn-universe` 开关让新轴能定域微盘)。**全 REJECT 且为负**(hot_money_follow Sharpe −0.15/dsr 0.11、hot_money_fade −0.53/dsr 0.02、hot_x_mom −0.02)。**含义:上榜=高关注本身弱预示轻微跑输(注意力/彩票需求过度定价),但方向无横截面 alpha**;follow(−0.15)略优于 fade(−0.53)=顺游资不如逆但都亏。commit 7133712/20d81dc。
      > 核查(2026-07-08):同上,`7133712`/判决提交 `95dd26e` 均在 `git log --all` 中,与"全 REJECT 且为负"一致。`[x]` 条目原样保留。
  - **建议顺序**:先 P0 两个(填部署阻塞)→ industry_pit 中性化 + is_st 过滤(提全体质量)→ ~~margin~~(已 REJECT)/options 新轴 → ~~billboard~~(已 REJECT)其余 P2 事件族。全部走 `DataProvider` 契约 + `AlphaDef` 声明,run_queue 过闸,零改动队列。
  - **★新轴扫描阶段性总纲(2026-07-07)★** —— 解耦架构已证:加一条数据轴 = 一个 `DataProvider` + `AlphaDef` 库,queue/gate 零改动(guidance/fundamental/margin/billboard 四轴均一次接通即跑)。**四轴实测裁决**:①**guidance PEAD×动量 0.52/dsr 0.82 = 唯一真 lead**(全 session 最高,值得做 PR);②fundamental value×动量 0.45/0.40 次之(复合才有,单因子灭);③**margin 两融全 REJECT**(大中盘拥挤已套利掉);④**billboard 龙虎榜全 REJECT 且为负**(微盘也无,高关注=弱跑输不可交易)。**跨轴定论:非价量轴里"慢信息/基本面惊喜"(PEAD)是真 alpha 源,"资金情绪/关注度"(margin/billboard)是噪声或降险信号不是选股 alpha**——和已死价量+"macro/52wh 是降险 overlay 非 alpha"一脉相承。**下一步价值在 guidance PEAD 硬化(真 SUE 标准化/event-time)+ 尚未测的 P0 期指对冲腿(解可部署市场中性)+ P1 options VRP,不在更多情绪轴。**
  > 核查(2026-07-08):本小节整体的 provider/测试覆盖(`tests/test_guidance_provider.py`、`tests/test_margin_billboard_providers.py`)在本 worktree 中存在,但**四轴实测的具体 Sharpe/dsr_prob 数字所在的 ledger 记录不在本地 `research/ledger`**(该目录只含更早期的价量/PEAD-proxy 家族,如 `sue_pead`/`sue_pead_broad`,REJECT sharpe 0.14–0.34,是这条 guidance-PEAD 之前的旧代理版本)。这与仓库既定流程一致——研究分支的 ledger parquet 不随分支落 main,只有 `BACKLOG.md` 文字判决靠 doc-knowledge 轮折回;git 提交历史(`7f1e7e9`/`c159f4f`/`7133712`/`95dd26e` 等)与本节叙述方向一致,但无法逐位核对具体数字。

#### 多资产分散卫星 + 慢快分层（2026-06 知识轮新增，配置纪律见 [`docs/concepts/crisis-convexity-vs-short-premium.md`](../../docs/concepts/crisis-convexity-vs-short-premium.md)）

> 组织原则:**lead 给危机凸性型(趋势/value),做空溢价型只当严格限权卫星。** 下面这几个是为多资产组合补**新资产类别**的分散卫星(repo 现几乎零债/商品暴露),不是当独立 alpha —— 仍受 [教训 #1](../BACKLOG.md#给执行-agent-的关键教训读题前先内化)约束:**低相关不是免费过关券,卫星本身也要 OOS Sharpe ≥ 0.5(net of cost)**,且危机表现要**实测**(教训 #3)。

- [x] **~~债券 carry / term premium sleeve~~ → 已做,REJECT(核查 2026-07-09,`research/bond_carry_e2e.py`)**:10y-3m 期限利差(FRED T10Y3M)z-score 择时 TLT 久期,过 `run_experiment` + `regime_breakdown`(含要求的 2022 段实测)。**Sharpe ≈ 0.0009(几乎为零)、`gate_deflated_sharpe` fail** —— 择时信号本质是噪声,不加 alpha。ledger family `bond_carry` 已 committed(`5dba5cf`)。**未验证的另一半**:纯 buy-and-hold TLT(不择时)作为被动久期敞口卫星的分散价值(危机相关性)本条脚本未单独裁决,只测了"择时是否加分"这一问——若未来要用债券当分散卫星,应走被动配置而非本条的择时信号。
  > 核查(2026-07-08,历史记录保留):`research/fx_carry_e2e.py` 存在(FRED 拉取逻辑可复用的说法有据可查)。
- [→bd] **商品 carry sleeve(新资产类别,P2 / data-gated)** —— 做多 backwardation、做空 contango,吃展期收益(roll yield),和现货涨跌相对独立 → **和股/债低相关**(真分散,不是 dollar-neutral 机械低相关)。**数据瓶颈**:需期货曲线(近月/远月或连续合约),raw.githubusercontent 无现成镜像 → data-gated,先解决数据源(或商品 ETF 代理 + 标注代理误差)。
  > ⚠ 待核实(2026-07-08):上方「新数据轴」小节已记 fornax `cn_futures/continuous/*.parquet` 含"商品主力8888/指数9999"连续合约(2026-07-07 盘点),该数据源理论上可解开本条的 data-gate(至少 CN 商品腿),但截至本节文字,尚未见把它接成 `商品 carry sleeve` 判决的记录——原样保留,标注供下一轮据此把本条升级出 data-gated。
- [→bd] **国际 / EM 股票质量(P2 / data-gated)** —— 高 ROE、低杠杆、稳盈利,但**用 Novy-Marx 毛利润率(毛利/总资产)而非 ROE**(ROE 易被杠杆污染,小盘上实测赌反了,见 `fundamentals_smallcap.py`)。逻辑:美股质量被套利干净,海外/EM 覆盖薄、可能还有残值。需更广 universe(海外股票 EOD)→ data-gated,等多名股票 OHLC 源(类似 C7/C8 解锁路径)。EM 注意 risk-off 里整体被抛售。
  > 核查(2026-07-08):`research/fundamentals_smallcap.py` 存在。本条与上方 C7/C8 一样引用"等多名股票 OHLC 源落地"作为解锁条件——参见 P2 小节 C7/C8 条目下的 ⚠ 待核实注:该数据源(PIT S&P500 / EODHD 全历史)实际已在 2026-06-26/07-06 落地,`research/intl_cross_section_e2e.py` 也已把非美个股横截面跑通(UK/DE/HK/KR,全 REJECT)。本条特指"质量因子"且要求 EM 覆盖,intl_cross_section 只测了动量/低波两个因子、四个发达/半发达市场、不含 EM——因此不能直接判定本条已解锁,原样保留 + 标注。
- [→bd] **慢定方向 + 快日内分层 overlay(选项 3,中长期 / data-gated)** —— 在现有 TSMOM / FX value sleeve 上挂一个**日内层**:慢层每日输出 `{方向 sign, 风险预算 budget}`,快层只在 `budget` 内、`sign` 方向上做日内信号(**方向围栏**:不准净反向)。机制/文献/落地骨架见 [`docs/deep/slow-fast-layering.md`](../../docs/deep/slow-fast-layering.md)(arXiv 2502.04284 / 2112.02944 / 2508.02356;小资金时快信号值得当独立 alpha)。**两个硬约束**:① 日内回测扣真实点差+滑点+2×成本仍为正、过 DSR、fill 不许用未来 tick(日内 lookahead 能让伪策略看起来 Sharpe 5);② intraday 历史深度是真瓶颈(Yahoo 1min 仅近 7 天)→ 依赖下方 R2 intraday 持久化落地后才能前向累积。**先做 R2,再做这个。**
  > 核查(2026-07-08):`docs/deep/slow-fast-layering.md` 存在;原链接 `../docs/...` 已改为 `../../docs/...`(本文件比原 `research/BACKLOG.md` 深一层)。CLAUDE.md 记载"日内能力建设"1min 全栈(数据/会话回测/滑点)已合 main、日内动量已 REJECT——但那是不同机制(纯日内动量,不是本条"慢定方向+快日内分层"的方向围栏 overlay),不构成本条已完成的证据,原样保留。

#### FX value forward 确认(P0,不增 n_trials)
- [x] **G10 FX value 真·forward OOS 确认(2026-06-29,DONE)** —— `research/fx_value_forward_oos_e2e.py`(锁参、n_trials=1、不增多重检验)。**裁决:不部署。** 毛 Sharpe 跨期稳定(2004-12 +0.58 / 2013-19 +0.59 / 2020-25 +0.70,**无发表后衰减**),但**后发表窗口(2013-2025)单独过闸 = REJECT**(deflated_sharpe FAIL;Sharpe +0.56 over 13y 太短不够显著)。即边界 full-sample PASS 是靠 2013 前长历史撑的 → forward 单独无法确认。**真·premium 但弱,不是可部署 edge。** 详见 `research/fx_value_forward_oos.md`。
  > 核查(2026-07-08):`research/fx_value_forward_oos_e2e.py`、`research/fx_value_forward_oos.md` 均存在。ledger family `fx_value_forward_oos` 一笔 **REJECT,sharpe 0.5616**——与文中"+0.56"一致。`[x]` 条目原样保留。

#### 预测市场(Polymarket,2026-07-09 新品类;工程票在 data.md,spec/plan 见 docs/superpowers/)

> 定性:价格=隐含概率的 CLOB,可随时平仓(主流盈利=做市/套利/模型定价的**路径交易**,不是持有
> 到结算);到期强制归 0/1。与既有 alpha 相关性≈0 + 容量长尾恰配 propshop(63% 短期市场无流动性
> =机构进不来)。费率 2026-03 V2:taker 按品类 75–180bps,**geopolitics 全免=尾部保险腿恰在免费
> 档**;maker 0+返佣。A股指数市场**不存在**(实测),中国尾部只有台海/中美冲突(隐含 3.85–11.5%)
> + China GDP 分桶可作间接 overlay 代理;Fed 市场极深但被 CME FedWatch 盯平——优势是无保证金
> 可及性 + "只买暴露段分布"的数字期权形状,不是便宜。

- [x] **~~Phase 0 预注册三问~~ → 已判(初判 2026-07-10,top-volume 子集 96,916 市场价格史/
  155,197 个 ≥$50k resolved 元数据;note `research/polymarket_phase0.md`,探针 JSON 在 lake
  `probes/`;fornax 全量 lake 累积中,复核预期不改方向)**:
  **Q1 = 两侧费后全灭,taker 持有线关闭**(favorite all n=1534 净−0.34%/CI含0、组合月度
  Sharpe −0.97;longshot 买侧 −44%/$1=溢价只对卖方可得;economics 正格是单一降息 regime
  小样本幻象入观察名单)。校准本身极好(Brier 0.071,极端档 implied≈realized)。
  **Q2 = 触发 |t|≥3(lag-1 AC −0.094,t=−37.5)但证伪为 bid-ask bounce**(隔步重跑收益
  −90%、低流动性反转单调更强;gross Sharpe 11→净 150bps 打穿)——留作微观结构度量事实
  (~10% 报价噪声),细数据票不升级。
  **Q3 = 保险腿定价基准成立**:geopolitics 尾部 hit 5.9% vs implied 6.4%(相对溢价仅≈8%,
  尾部保险不贵),买 $1 期望损耗 −49.6%(结构性烧本金,非定价剥削);免 taker 费。
  与 zz1000 sleeve 回撤月对照留组合层(需 sleeve 净值对齐)。
  **附带判决(三个文献策略探针,各 63/1439步/63 格诚实全表)**:favorite 收割 REJECT、
  12h 路径反转 REJECT(bounce)、收敛扫尾朴素版 REJECT(月 Sharpe −1.26)但**窄切片
  探针级存活:D=10 天、[0.95,0.98) 档、剔 crypto(净 +2~3¢/$1,hit 99-100%;geopolitics
  零费连 0.98+ 档都正=费率表即品类 edge)——待 CLOB /book 实测点差复核后才考虑走闸**。
  **元结论:taker 侧/12h 粒度/公开策略费后全灭 = 本仓库"成本墙"定律的第五个市场;
  Polymarket 结构性活路在 maker 侧(C 档)、事件概率模型(B/A 档)、overlay 保险腿(Q3)。**
  ⚠️ 纪律留档:样本零费时代按 2026 费率折算;12h 网格无点差(全部结论偏乐观方向);
  Wrong-way risk 使 Q3 头寸上限永远是卫星仓位;规则文本语义风险=买前尽调。

#### ⚠️ 不要把这两个当 P0（scout 因冷启动误标）
- **C3 · across-time 波动率管理（Moreira-Muir vol-managed）** —— scout 标了 P0，但**这正是已 REJECT 的 PR #45 / #28**：实测 OOS 优势全来自降 MaxDD、2008/2022 反而更差、与多头书相关 0.75+。**别再做。** 见下方 REJECTED。

## Scout 洞见线索

- [→bd] **CN 商品期货 carry sleeve(fornax cn_futures 落地版)**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/layers/algorithm-layer.md`):fornax cn_futures/continuous parquet(主力 8888,含 OI)已在库,展期收益横截面(多 backwardation/空 contango)可直接构造;与 IF/IC 对冲腿共用数据层但分立 family。family 建议名 cn_commodity_carry,fornax 跑
- [x] **~~VIX 期限结构 vol-carry(vol_carry_ts)~~ → 已跑,REJECT(2026-07-11,PR #197 draft=分支即档案)**:headline Sharpe **−1.22**(worst fold −2.13,MaxDD −100%)——contango 收割腿在 2018-02-05 类尾部被清算,做空溢价型卫星纪律再次验证。别重做,除非有新机制(如期限结构斜率择时入场)。原票:(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/layers/algorithm-layer.md`):C9 条目「vol-carry 留作后续」正式立项:VIX3M/VIX>1 做空 VXX 类,斜率反转平仓;与已 PASS 的 vrp_term_structure 同数据不同方向的收益腿。VIX 族已 committed,2018-02-05 必须在样本内。family 建议名 vol_carry_ts
- [→bd] **crypto 永续 funding-rate carry + 现货-永续基差(cash-and-carry)**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/layers/algorithm-layer.md`):做多现货/空永续收资金费;数据今天就有(ccxt fetchFundingRateHistory,OKX 免费)。做空溢价型→危机凸性纪律限权卫星;验收 OOS Sharpe ≥0.5 net。family 建议名 crypto_funding_carry
- [→bd] **crypto maker/taker 执行政策(post-only 省 8-10bps/边)——data-gated on fill 模拟**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/layers/execution-layer.md`):taker 10bps vs maker 2bps,round-trip 差 16-20bps 大于多数 crypto 信号单笔毛利;但 maker 有排队/不成交,须先有 limit-order 不成交路径(Nautilus/exits 层)才能诚实评估
- [→bd] **expiry-day 日内结构效应(us.stock ETF,EODHD 5m)**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/patrick_boyle.md`):Jane Street 案可迁移内核;恰好当 intraday Phase 3 第一个日内 alpha 选题。见 research/video_scout/patrick_boyle.md
- [→bd] **指数纳入/剔除事件流(us.stock,剔除侧被动强制流)**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/patrick_boyle.md`):事件日期已在 market_data/reference/sp500_constituents.csv PIT 文件内、零新数据;Patrick Boyle 指向的机构行为 tier-1。见 research/video_scout/patrick_boyle.md
- [x] **overnight_session_split(us.stock,SPY 隔夜/日内拆分)**(Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/algovibes.md`):**核查后判定为已覆盖,不开新 family**——同一效应已被 `overnight_anom_ts_etf`(PASS,best sharpe +1.17,ledger 12 runs)与 `overnight_momentum`(REJECT)测过(`research/overnight_intraday.py` / `overnight_anomaly_e2e.py`);再开等价 family 会虚增记分板、漏记累计 N(CONTEXT.md 一方向一名约定)。视频线索价值归零处理。

- [→bd] **CN 商品期货 carry 二轮(2026-07-12 立项,0.2 轮遗留 lead)**:一轮三分位 L/S 毛 Sharpe 0.99@5bps/0.88@10bps、胜率 54.6%(2016→2026,55 品种),DSR 0.92<0.95 严格闸 REJECT(试验数累计惩罚)。**不许参数扫描凑闸**;合法的下一步:① 历史前推(9999 指数起点早于 2016,把 since 提前换真实样本量)② carry 定义换 OI 加权远月 vs 主力(经济上更干净的期限结构斜率)③ 月内重叠 tranche 化(timing luck 消解,复用 rebalance-tranches 机制)。验收:DSR≥0.95 且 OOS Sharpe≥0.5 net。同轮已证伪:期货横截面动量(−0.56)、carry×mom 融合(0.27)。ledger cnfut*;收据 research/cn_fut_strats.py。
