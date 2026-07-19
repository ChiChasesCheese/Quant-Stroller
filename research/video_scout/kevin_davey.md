# 频道调研:Algo Trading With Kevin Davey

- **数据**:`research/video_scout/data/kevin_davey.json`,359 条视频元数据(video_id/标题/时长/播放量;无发布日期、无简介)。
- **总播放** ~879K,中位播放 1,500,中位时长 ~9.3 分钟;最高单条 45K(Strategy Factory 广告)、37K(My 5 Favorite Entries)。
- **转录状态(如实记录)**:2026-07-10 尝试转录 6 条精选视频,首条即触发 `ScoutNetworkError`
  (YouTube 封锁云厂商 IP,非 sandbox allowlist 问题),按预案**停止转录、改用标题+元数据分析**。
  第 3 节的深读基于:① 标题与时长/播放量;② Davey 已出版的公开方法论(《Building Winning
  Algorithmic Trading Systems》, Wiley 2014,其 Strategy Factory 流程是频道全部内容的骨架)。
  凡属推断处均已标注,未冒充转录内容。

## 1. 频道概览

Kevin Davey 是 World Cup Trading Championships 三连冠(2005–2007,实盘期货账户年度 100%+
收益,频道多条视频标题直接引用此事),此后转型做零售期货算法交易教育,核心产品是
"Strategy Factory" 工作坊。频道定位:**用 TradeStation/EasyLanguage 在 CME 期货(mini/micro
合约)上做中低频(日线/小时线持仓数天)系统化交易**,反复输出同一套方法论——简单策略 +
walk-forward 验证 + incubation(孵化期)+ 多市场多策略小仓位组合;近两年大量内容转向
"AI/ChatGPT 能不能写策略"的实测。

## 2. 内容类别盘点(359 条)

聚类为 10 类(关键词启发式,计数为约数;"综合教学"为兜底类,含长播客/入门指南/杂项 tips)。
价值档位用 `src/quant/scout/insights.py` 六档:tier 1 = data_axis/capacity_niche/structure_window,
tier 2 = who_knows_what/execution,tier 3 = formula_space(存档不追)。

| 类别 | 约数 | 代表视频(播放) | 价值档 |
|---|---|---|---|
| 综合教学/入门/长播客 | ~95 | Algo Trading For Beginners Definitive Guide (6.0K);How To Create Profitable Algo Trading Strategies (6.3K) | 档外(教学,无新输入) |
| 心理/错误复盘/防骗("cringe moments"、5 Trading Scams) | ~53 | The HARSH Reality of Making it in FUTURES Trading (6.5K) | 档外 |
| Entry/Exit/Filter 实测(含"一个 entry 通吃 30/40 个期货市场"系列) | ~33 | My 5 Favorite Algo Trading Strategy Entries (37K);Which Exit is Best Pt1 (16K) | tier 3 formula_space;但**跨市场鲁棒性检验的流程本身**有 tier 2 级流程价值(见 §4) |
| AI/ChatGPT 造策略实测(2023 起,近期主线) | ~32 | ChatGPT Trading Strategy 893% Returns (7.4K);I Let An AI Algo Trade My Money For 30 Days 系列 | tier 3(变换空间自动化,恰是我们 282 判决证伪的方向) |
| 完整策略公开(小麦/白银/瑞郎/10Y 国债/mini S&P/原油,"Fully Disclosed") | ~31 | +6511% Return From This Mini S&P Algo (14K) | tier 3(公开即衰减的活教材) |
| **策略验证方法论**(walk-forward/优化陷阱/backtest 深坑/checklist/incubation) | ~23 | Walkforward Testing (8.5K);Manual Walkforward Example (8.2K);5 Backtest Back Breakers (3.8K) | **档外但最高交叉验证价值**——与本仓闸门体系直接对表(§3) |
| 指标/形态检验(RSI/MACD/Bollinger/Keltner/ADX/MFI/蜡烛图) | ~21 | 5 Price Action Patterns That Work TODAY (6.1K) | tier 3 |
| 资金管理/仓位(Kelly 之争、martingale 实测与 2024 翻车、risk of ruin、equity-curve trading) | ~21 | Anti-Martingale Position Sizing (7.9K);Position Sizing Controversy (5.2K) | tier 2 execution 邻域(sizing 层) |
| **实盘组合透明披露**(每月 "What I'm Trading"、年度实盘绩效、micro 期货组合) | ~16 | My Trading Performance For 2022 (7.7K);The Micro Futures Portfolio I'm Trading in 2026 (1.2K) | tier 2 who_knows_what(实盘存活策略的免费追踪面板) |
| TradeStation 平台 tips / 招生促销 | ~34 | Strategy Factory Roadmap Ad (45K) | 无价值(不用该平台) |

## 3. 精选视频深读(标题+公开方法论对照;转录被封,见文首说明)

### 3.1 Walk-forward 系列(`4FBUZNGCf1E` 8.5K / `A5izhMLirBE` 8.2K / `7tsv8frNnXE` 6.9K / `oTnsNcDXOyw` / `Tw5dw2JXrWI` / `zVN7PxW1GWk`)

频道最重的方法论投资(6 条专题,含手动 walk-forward 逐步演示)。Davey 的公开流程(书中定义,
标题印证):in-sample 窗口优化参数 → 紧接的 out-of-sample 窗口只交易不调参 → 滚动前推 →
把所有 OOS 段拼接成一条"净 OOS 权益曲线"作为唯一评判对象;判据是 walk-forward 拼接曲线
自身可交易(而非 walk-forward efficiency 比率单独达标)。

**与本仓对表**:
- 他有我们没有:**参数随时间滚动重估**。我们的 `run_experiment` 是一次性拟合 + purged-CV
  评估,参数不随窗口滚动;他的 WF 天然回答"这组参数半年后还灵吗"。
- 我们有他没有:**多重测试校正**。WF 只防单策略的时序过拟合,不防"试了 200 个变体挑最好"
  ——DSR/PBO 正是补这个洞。他的补法是社会性的("只试少量简单想法"),不可审计。
- purged/embargo 对他不适用也不被他处理:期货日线单标的 WF 天然无横截面泄漏,但他从不谈
  label 泄漏/重叠样本——我们的 purge 在横截面场景严格更强。

### 3.2 `wIVynB0xld8` "3 Steps After Backtesting"(2.0K)+ checklist(`VtSCDbqczKc`)

Davey 流程的独门一环:**incubation**——回测通过后,策略束之高阁 3–6 个月,期间用真实到来
的新数据 paper 跟踪,不许改任何参数;存活才上小仓位实盘(书中标准流程,标题印证)。checklist
视频对应他公开的入围硬指标(书中:WF 拼接 OOS 曲线为正、Monte Carlo 破产概率低于阈值等)。

**与本仓对表**:这是我们闸门体系**唯一结构性缺口**。purged-CV/DSR/PBO 全是对历史数据的
重采样,没有任何一环消耗"真实时间流逝"这一无法过拟合的资源。`promote()` 目前是
`confirmed = research AND execution` 两闸;incubation 是天然的第三闸(见 §4)。

### 3.3 `ZYmxCzwNsSU` "Why Trading Strategy Optimization No Longer Works"(2.2K,近期高热度)

标题立场 = 他多年一贯主张(`749mBqDuj2U` "Why Algo Optimization Can Be Bad"、`nnXDLjb0dLo`
同题):参数网格越细、优化轮次越多,WF 存活率越低;替代方案是粗网格 + 参数邻域稳定性
(plateau 而非 peak)。**对表**:与 DSR 的 trials 惩罚是同一件事的手工版;"参数高原"检验
我们没有显式实现,但 PBO 的 rank 稳定性部分覆盖。

### 3.4 `tNWdJeHRZNE` "5 Algo Trading Backtest Back Breakers"(3.8K,28 分钟)

标题+他书中固定清单(推断):滑点/佣金低估、限价单成交假设、数据质量、过拟合、仓位过大。
**对表**:我们的 `audit_bars`(数据)+ `intraday_cost_bps`/NautilusEngine(成本与成交)+
DSR/PBO(过拟合)逐条有对应物且更系统;他强调的"期货按 tick 计固定 $/合约滑点"是我们
bps 成本模型没有的粒度(期货线若开需要)。

### 3.5 `BAndQMqOerI` "The Micro Futures Portfolio I'm Trading in 2026"(1.2K)+ 月度披露系列

CME micro 合约(MES/MNQ/MGC/MCL,名义 ~$5K–$25K/手)让 $50K–$500K 账户能跑 5–15 个
不相关策略×多品种组合——这正是我们 propshop 约束(<$0.5M、3–5 个低相关方向)的期货版
解法,且他**逐月公开实盘持仓与盈亏**(16 条披露视频 = 免费的策略存活率纵向数据)。
**对表**:我们的"手数-aware 权重"backlog 条目(A 股 100 股/手粒度)与他的"每策略 1 手
micro"是同一个小资金粒度问题的两个市场版本。

## 4. 对本仓的可用点(按六档)

**可开 experiment 候选(数据已可得)**

1. **跨市场鲁棒性作为闸门**(tier 2 execution/流程,源自他 "entry works in 40 futures
   markets" 系列):同一信号(如 breakout/day-of-week)在 us.stock + crypto.spot + cn.stock
   三条已有数据线上跑 `run_experiment`,把"跨市场存活数"记入 ledger 作为 DSR 之外的
   独立稳健性证据。family 建议:`xmkt_robustness`;数据:`market_data/` + okx 全可得。
2. **参数高原(plateau)检验**(tier 3 边缘但便宜):在现有 VectorEngine 网格上加"最优点
   邻域 Sharpe 衰减率"指标,与 PBO 互为印证 → `research/backlog/experiment.md`。
3. **周内效应/持仓日历类简单结构**(他 mini S&P "middle of week" 系列,tier 3):crypto 24/7
   数据可直接检验;预期大概率 REJECT,但成本一次实验,可归档进 done-and-rejected。

**缺数据/缺特性 → backlog 模块**

4. **Incubation 第三闸**(最高价值,流程):`promote()` 从两闸扩成
   `research AND execution AND incubation`——candidate 进 ledger 后强制 N 个月 paper-track
   (`research/paper_track.py` 已有雏形),期满自动回填判决 → `research/backlog/experiment.md`
   + `deployment.md`。不需要新数据,只需要纪律和调度(research routine 已是 12h 常驻)。
5. **期货数据线**(tier 1 capacity_niche 的载体):micro 期货是 <$0.5M 资金做多品种分散的
   结构性工具,但本仓无期货连续合约数据(EODHD 期货端点未验证;连续合约拼接/展期是独立
   工程)→ `research/backlog/data.md`。开线前所有期货策略候选一律挂起。
6. **期货式固定滑点模型**($/合约 per tick,而非 bps):随期货线一并进
   `research/backlog/experiment.md`(NautilusEngine 已支持 per-fill 佣金,缺 tick 级滑点档)。
7. **他的月度实盘披露作为 who_knows_what 数据源**(tier 2):16 条 "What I'm Trading" 视频
   构成一个可持续跟踪的"零售系统化交易者实盘存活面板";若日后转录通道恢复(住宅代理),
   可提炼"哪类 entry 在他组合里存活 >2 年" → `post_insight(origin=curated)` 存档。

## 5. 不值得追的

- **AI/ChatGPT 造策略系列(~32 条)**:自动化的公式空间搜索,恰是 2026-07-08 因子库战役
  282 判决证伪的方向;他自己的结论也多为"能出 idea、不能免验证"。
- **指标/蜡烛图形态检验(~21 条)**:RSI/MACD/Bollinger 全在 formula_space,发表即衰减。
- **"Fully Disclosed" 策略公开(~31 条)**:在 YouTube 公开的期货策略 = 已死 alpha 的定义。
- **TradeStation/EasyLanguage tips(~13 条)**:平台绑定,与本仓栈零交集。
- **Martingale/anti-martingale 系列**:他 2024 年自己实盘翻车复盘(`pFoTgZCPDf4`),娱乐价值
  大于方法价值;sizing 我们走 ERC/风险预算路线。
- **心理学/cringe moments/防骗/招生(~74 条)**:对自动化研究管线无输入。
