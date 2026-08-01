# Algovibes 频道调研(video scout)

- **日期**: 2026-07-10
- **数据**: `research/video_scout/data/algovibes.json`(310 条视频元数据,含 video_id/时长/播放量;description 字段为空)
- **转录情况**: 仅 1 条转录成功(`0Y6RUjJnFao`);第 2 条(`XFocx6K4Ers`)触发 `ScoutNetworkError`(YouTube 云 IP 封锁),按纪律立即停止转录,其余深读基于标题 + 时长 + 播放量元数据,**均已标注**。
- **tier 方法论**: `src/quant/scout/insights.py` 六档 —— tier 1: data_axis / capacity_niche / structure_window;tier 2: who_knows_what / execution;tier 3: formula_space(存档不追)。

## 1. 频道概览

Algovibes(12.8 万订阅,310 条视频)是"Python + 金融/加密实操"教学频道:2020–2023 以 Binance 实盘 bot、SQL 行情库、指标策略回测教程起家(峰值单条 110 万播放:Binance API 简易实盘 bot),2024 起转向"大规模回测打假"叙事(I Tested 100,000/350,000/1,000,000 Strategies、Rayner Teo 系列打假),2025–2026 商业化(加密 bot 课、期权课、$29/月的 LLM 回测 SaaS),近期视频播放量降至 1–6k。定位是**零售级教学与 mythbusting**,不是 alpha 生产者——对本仓的价值主要在执行层实操细节和"什么已被证伪"的负面信息,而非策略思想。

## 2. 内容类别盘点(310 条)

分类为关键词启发式聚类(与本仓 `insights.classify` 同风格),同一视频只归一类,数量为约数(±2)。

| # | 类别 | 数量 | 代表视频(播放量) | 价值 tier(六档) |
|---|---|---|---|---|
| 1 | 技术指标策略教程(momentum/RSI/MACD/BB/Fibonacci/Renko/Grid/pairs) | ~53 | MOMENTUM on NASDAQ multiple lookbacks(74k)、Mean Reversion BB/RSI(37k) | tier 3 formula_space |
| 2 | 加密交易所 API / 实盘 bot / 云部署(Binance/Bybit/KuCoin/CCXT/GCP/AWS) | ~51 | Simple Binance Live Bot(1.1M)、Binance REAL money intro(135k)、CCXT 100+ 交易所(20k) | tier 2 execution |
| 3 | 大规模回测(500+ 股票 / 200+ 币 / "I Tested N Strategies" 系列) | ~21 | RSI over 500 stocks 70% winrate(101k)、I Tested 100,000 Strategies(58k) | tier 3(方法论姿态可借鉴,结论=负面信息) |
| 4 | 网红策略打假(Rayner Teo ×6、Data Trader ×4、TradePro、viral Claude Code 策略) | ~22 | Rayner Teo 1689% BB Part II over 1K stocks(118k) | tier 3(负面信息,与本仓 282 判决先验一致) |
| 5 | ML/AI 预测(lin/logistic regression、随机森林、fbprophet、ChatGPT/Claude 建策) | ~22 | Linear Regression 预测股价(30k)、ML on crypto intraday(21k) | tier 3 |
| 6 | 组合优化与资产定价(MPT/efficient frontier/矩阵代数/Fama-French/CAPM/VaR/vol targeting) | ~18 | Fama French Regression(22k)、MPT efficient frontier(21k) | tier 3(教材级,本仓 F1–F5 已超越) |
| 7 | 数据工程(SQL/MySQL/SQLite 行情库、intraday DB、Parquet+DuckDB、DB 增量更新) | ~15 | Pandas↔SQL(57k)、Intraday Stock DB(23k)、Parquet+DuckDB(1.6k) | tier 2(与本仓 DuckDBStore/IntradayStore 同构,可交叉验证) |
| 8 | 另类数据/链上/预测市场(Polymarket API、Uniswap 池、Solana memecoin、Twitter、Fear&Greed) | ~7 | Twitter official API(69k)、Polymarket API 完整走查(3.9k) | **tier 1 data_axis(唯一高档类)** |
| 9 | 期权(BSM 定价、put-call parity、期权链、BTC vol smile) | ~6 | Option Basics 定价(8.2k) | tier 3(教学);期权链数据源指引有 data_axis 边角价值 |
| 10 | Python 基础/职业/工具杂项(pandas 系列、IDE、Streamlit 面板、quiz、课程广告) | ~82 | SPYDER IDE(190k)、R 教程(72k) | 无 |

## 3. 精选视频深读

### 3.1 `0Y6RUjJnFao` — "I Built a Tool That Tells You If Your Trading Strategy Actually Works"(✅ 已转录,唯一成功)

- **内容**: 他做了一个回测 SaaS:上传 CSV + 英文描述策略 → LLM 生成回测($29/月,"every backtest costs me in API calls")。输出:总回报、回撤、Sharpe、buy-and-hold 对比、**单一 train/test split 的 IS vs OOS Sharpe**、"过拟合风险"标签、风险画像(过拟合/流动性/尾部/参数敏感四象限)、月度热力图。
- **他自己的实证结论(值得记录)**: RSI(30/70) 均值回归在 S&P 500 日线上被 buy-and-hold "steamrolled"(76% vs 基准,仅 13 笔交易);EMA 12/26 交叉 140%、仍跑输基准但 Sharpe 略优、参数敏感性被标"高";BTC 15 分钟动量"absolute bloodbath"。原话:"crypto is even harder to trade than stocks on a systematic basis"。他公开挑战观众找出能跑赢 buy-and-hold 的策略。
- **与本仓对照**: 他的验证栈 = 单次 train/test split + 启发式风险标签;本仓 `run_experiment` = purged/embargo CV + DSR + PBO + 双引擎(VectorEngine 统计闸 AND NautilusEngine 执行闸)+ cost_profile。**方向一致(零售也开始卖"验证"而非"信号"),严格性差一个数量级** —— 佐证本仓统计闸门是差异化资产,无需借鉴其实现。产品形态(CSV 即插即用 + 10 秒出报告)对 web console 的 UX 有一点参考价值。

### 3.2 `Tbo_QgYY6Tw` — "Backtests Too Slow? Fix Your Data Layer with Parquet + DuckDB"(未转录,标题+时长 199s)

零售教学圈也已收敛到 Parquet+DuckDB 数据层——与本仓 `DuckDBStore`/`IntradayStore`(partitioned parquet)完全同构。无新增量,但确认技术选型是行业共识。同系列 `H6B8Tbnlfxw`"9 Million Bar Stock Database (AI Kept Breaking It)"(522s,3.1k)是 AI 辅助建库的踩坑记录,主题与本仓 L0→L1→L2 分层纪律(`DATA_SOURCES_REPORT.html`)呼应。

### 3.3 `5WyGWsAN8p0` / `sREna8Ivf80` — Binance 三角套利:Profit or Myth? / Live Arbitrage Bot(未转录,1297s/576s,8.8k/18k)

三角套利的 Python 轮询实现 + 盈亏实测。标题"Profit or Myth"暗示结论偏否定。执行层(tier 2)知识,但零售 Python REST 轮询在延迟竞争里无位置,fee+滑点吃光理论价差是已知定论——**存档,不追**(见 §5)。CCXT 系列(`0qBrOBeRUDQ`、`sj9cqfct4Ac` 100+ 交易所拉价)与本仓 `CCXTSource`/okx 链路重合。

### 3.4 `rSLZ401ijMM` — "When the S&P 500 Actually Makes Money (It's Not During the Day)"(未转录,571s,2.3k)

隔夜收益 vs 日内收益拆分(overnight effect):学术上有 Cliff Asness/Bryan Kelly 等大量文献,SPY 长期回报几乎全部来自 close→open。**本仓当日可测**:committed baseline 的日线有 open/close,`overnight = open/prev_close − 1`、`intraday = close/open − 1`,零新数据需求 → §4 experiment 候选。

### 3.5 `Nkfya65vTlM` — "Polymarket API with Python [COMPLETE WALKTHROUGH]"(未转录,706s,3.9k)

预测市场数据 API 完整走查。这是全频道唯一 tier 1 data_axis 素材:Polymarket 赔率是事件概率的实时市场定价(选举/宏观事件/加密事件),可做宏观 overlay 的事件风险输入或加密事件驱动信号。数据本仓目前没有 → §4 backlog(data.md)。同类:Uniswap 池数据 ×2(`ZigcEBbLZJI`/`vJTVpNUEhHM`)、Solana 链上直读(`5fW_LfSq3bs`)。

### 3.6 `wzYL-L0Z6ZU` — "How Bad Crypto Days Lead to Gains"(未转录,1184s,4.5k)+ `pWm4fFsJXt4` "Real Ethereum Reversal Strategy (Hourly, 2025)"(1193s,4.7k)

加密短期反转两个变体:日线大跌后买入、ETH 小时线反转。formula_space 档,但**本仓数据全备**(okx 日线 + EODHD 1h intraday)且 intraday Phase 3(第一个日内 alpha)仍是 TODO——ETH 小时反转可以当 Phase 3 的低成本试刀选题,用 `VectorEngine(session_aware=True)` + `intraday_cost_bps` 走闸,预期大概率 REJECT 但能把 intraday 管线跑通。

### 3.7 `U_jhKw7rdB8` — "I Backtested 5,679 Bitcoin Candlestick Trading Strategies"(2026-07-19 转录)

- **方法**: 43 个文档化蜡烛图形态(单/双/三 K 线)× 5 个时间框架(5m/15m/1h/4h/daily)× 5 年 Binance BTC 数据,5 段顺序 walk-forward 窗口,共 5,679 次回测。作者特别指出蜡烛图形态"几乎没有可调参数"(锤子线就是锤子线),所以这是比他前三期(指标策略,60 组参数网格搜索)干净得多的负面结果——**不能把失败归咎于过拟合**,信号有没有边际本身就是答案。
- **结果**: 8/5679 通过 walk-forward,**0 个通过全套过滤**(IS/OOS 一致性等)。5m/15m/1h 三个时间框架 OOS 正收益比例**恰好 0%**,5m 档热力图 Sharpe 低至 -30~-90——BTC 5 分钟典型波动 0.1%–0.3%,而一次round trip 手续费+滑点约 0.1%,形态需要显著高于 50% 胜率才能覆盖成本,蜡烛图形态精度远达不到。4h 开始转正(14% 为正),daily 是唯一有正 OOS 的档(59% 为正),但仅存的几个"通过"形态(stick sandwich/hanging man/tweezer top/evening star)IS Sharpe 为负、OOS 转正——典型"运气窗口",不是边际。
- **与本仓对照**: 与 §5 已有先验(公开公式策略无一过闸)完全一致,但这次有具体数字可引用:**成本地板经验值** BTC 5m round-trip ≈0.1%,可用作我们 `cost_profile` 合理性速查(任何 5m 频段策略如果预期 edge 低于这个数量级,不值得开 `run_experiment`)。已发 `post_insight`(origin=curated,2026-07-19,formula_space)。
- **结论**: 不开新 experiment(信息量 = 已有先验的量化确认,不是新增量);若未来要碰蜡烛图方向,必须是"形态 + regime 过滤 + 跨资产"这类非朴素变体,单纯形态本身已被这次测试和我们自己 282 判决双重证伪。

### 3.8 `XFocx6K4Ers` / `YB45lDG3FTc` / `XA5EI0rmYeA` / `YFRJ_9RVrz4`（2026-07-20 转录，4 条深读）

- **`XFocx6K4Ers`**"I Tested 100,000 Trading Strategies"（此前 §2 表格第 3 行仅有标题元数据，本次转录到位）：62 策略×31 标的×最多 100 组贝叶斯优化参数=131,441 次回测，walk-forward（70/30 滚动窗口），六道过滤（OOS DD 优于-35%、OOS Sharpe∈(0.5,2.5)、OOS 不超 IS Sharpe 30%、≥30 笔交易、IS Sharpe>0）后仅 65/131,441 存活。按大类存活率：Volume 38.7%、Mean Reversion 38.5%、Momentum 27.4%、Pattern 22%、Trend Following 18.2%(最低)。已发 `post_insight`(formula_space, 2026-07-20)记录六道过滤阈值和存活率数字，作为我们自己实验设计的经验 sanity-check 参考；不开新 experiment(与 §5 已有先验一致，此次只是量化确认)。
- **`YB45lDG3FTc`** BTC/ETH 比率均值回归(30 日滚动带,上轨+2std/下轨-1std)：单窗口(2023 至今)回测 final 2.13x vs buy-hold 1.8x,未计费用、无 walk-forward、单 pair 精选。经 idea 分诊 REJECT——是 pairs/cointegration 族的加密变体,`docs/reference/strategy-families.md` §1 已判决"~30 次尝试,除非突破性机制,别再做"。
- **`YFRJ_9RVrz4`** 加密横截面动量(300+币种,月度调仓,top-N trailing M 月收益)：与本仓 ledger family `crypto_xs_momentum` 完全重复(已 REJECT, Sharpe 0.21)。另外视频用"当前 300+币种列表"回测三年历史,存在生存者偏差/非 PIT 问题。经 idea 分诊 REJECT。
- **`XA5EI0rmYeA`** 日内动量突破(1h bar,过去 1h 涨幅≥1%触发,TP+2%/SL-2%)：单资产 BTC 单窗口演示,未计费用、无 walk-forward。三者中机制最新颖——不完全等同于 ledger 中已 REJECT 的 `ohlcv_micro_donchian_breakout`/`dc_crypto*`(那些是通道突破,这个是固定阈值+固定 TP/SL),数据和 TP/SL primitives(`src/quant/strategy/exits.py` xs_exits)都已具备。经 idea 分诊 **hold**(非 reject)：本 session `bd ready` 报 "no beads database found",无法走 accept→bd ticket 出口,留spec 待有 bd 访问的 session 按 `module=strategy-research` 立票、用 `run_experiment` 正式测。

四条 idea 均已 `record_raw_idea` + `apply_verdict` 归档至 `research/ideas/{raw,verdicts}/`。

### 3.9 `8NCrBzKeK54` — "Everyone Says Market Regimes Fix Trading Strategies. I Tested It."（2026-07-22 转录）

- **方法**: 从其131,000次回测研究中筛出walk-forward存活的两个family（momentum、mean reversion，各5组config；单独跑，无regime层，基线Sharpe分别为0.07/-0.23，接近零）。四个regime检测器（笨到精）：200日均线上/下、波动率历史分位、涨跌横盘稻草人（无拟合对照）、高斯HMM（每窗口重拟合）。用"20个随机日期+替换未来为噪声重打标签"验证无前视（20/20未变）。31标的×10策略×4检测器×3种用法=2,400次回测。
- **结果（两层，互不矛盾）**: (a) 平均而言4个检测器中3个（含最笨的200日均线）显示统计显著改善，p值极小；(b) 对2,400个具体config做严格多重比较校正后**0个存活**——没有一个具体recipe可以直接拿去交易。反直觉细节：最简单的200日均线检测器（Sharpe提升0.359）跑赢了拟合的高斯HMM（0.265），复杂度没有换来收益；naive稻草人检测器让两个策略都变差（分类分错方向是主动侵蚀，不是中性）。
- **与本仓对照**: 本仓已有200日均线regime滤波实践（Connors-Alvarez mean-reversion family，见 `docs/reference/strategy-families.md`）。此视频的方法论（aggregate显著 vs 具体config能否survive多重校正分开报告 + 主动反前视检验）与本仓 `run_experiment` 闸门（purged-CV/DSR/PBO + 禁cherry-pick）完全同构，是第三方交叉验证：方法论严谨如此仍然0/2400 config存活，佐证本仓"REJECT是交付物"纪律不是过度保守。已发 `post_insight`(origin=curated, formula_space, `research/insights/items/eac18ea94508.json`)。
- **结论**: 不开新experiment(本仓Connors-Alvarez之外没有新数据/新机制增量，属方法论确认)；已归档的经验教训是，本仓做regime-switching类实验时应把aggregate改善与单一config是否survive correction分开报告，不能因aggregate显著就直接promote某个具体规则。
### 3.10 `DHqtJgEvZdc` / `MbGJTUsQHkw` — 「70 strategy」系列续两集：组合优化 vs 单选 + 实盘部署（2026-08-01 转录）

- **`DHqtJgEvZdc`**"I Combined 51 Trading Strategies. Picking One Beat All of Them."：同一 70 策略池，51 个过数据质量闸（16 盈利/35 亏损）。51 个全集相关性仅 0.08（看似独立），但只取 16 个赢家后相关性跳到 **0.85**——原因是赢家几乎全是趋势跟随，只是套了不同指标的壳，不是 16 个独立机会，是同一笔交易重复 16 次。5 种组合法（等权/逆波动/风险平价/均值方差/最小方差，月度用过去一年数据重新配权，20 次 walk-forward 前视检查全过）在「混全部 51 个」和「只混 16 个赢家」两个测试里**全部跑输单选最佳策略**（后者最好的等权法也不例外），严格统计显著性检验两个测试都是 0/多 通过。核心机制：赢家池若本质是同一因子暴露，组合优化没有真正独立的原材料可分散。
- **`MbGJTUsQHkw`**"I Ran 70 Trading Strategies Live — The Simplest One Beat AI"：同 70 策略经 walk-forward+真实成本闸后仅 **19/70（27%）**部署实盘（$21k paper capital，11 路实时数据，5 分钟轮询）。分类存活率：5 种 AI 架构（GBM/RF/logistic/二次 boosting/bagging ensemble，含一个 regime 检测层）**0 存活**；7 个另类数据信号（哈希率 ribbon/稳定币流/DeFi 资金流/交易所价格溢价）**0 存活**；4 个日历效应存在但 edge 全部小于手续费；套利类（跨交易所/三角/资金费率价差）edge 全部小于成本；统计套利/因子模型 3 版本被一段历史极端行情全部击穿；**叠加在已盈利策略上的 4 种 overlay（regime gate/波动仓位/趋势强度 gate/资金费率 gate）无一例外让底层策略变差**；200+ 技术指标 × 660 币仅 6 存活；期权 5 个中 1 个存活（BTC 空波动率 scalp，资产特定）。18 天实盘净基本打平，走在最前面的反而是零预测的网格交易，四个互不相关策略在同一天集体失效——指向 regime 切换而非独立失败。
- **与本仓对照**：两条结论都不是新增量——组合优化在相关赢家池上无效，与本仓尚未做过的「screen_pool 幸存者组合优化」课题给出前置警告（先测相关性再决定组合法是否有意义）；overlay 拖累已盈利策略，与本仓 qs-be5w（overlay 与杠杆 beta 两条轴退役）、qs-32gd（尾部闸门槛与分辨力）独立结论方向一致，属交叉验证；diagnostic→live 的 73% 淘汰率+18 天净打平，进一步佐证 `promote`（research AND execution 双闸）+ papertrack 孵化流程的必要性。已发 `post_insight`(formula_space, 2026-08-01, `research/insights/items/31276d8bb472.json`)。不开新 experiment（确认性发现，非新机制）。

## 4. 对本仓的可用点

### 六档归类

| tier | 档 | 频道对应内容 |
|---|---|---|
| 1 | data_axis | **Polymarket API**(预测市场赔率)、Uniswap 池/交易数据、Solana 链上直读、Twitter API、期权链/BTC vol smile 数据源 |
| 1 | capacity_niche | 无(频道全部在 S&P500 大盘 + 主流币,零微盘/冷门内容) |
| 1 | structure_window | 无 |
| 2 | who_knows_what | 弱:打假系列反向告诉我们"零售在用什么"(指标组合),仅作拥挤度先验 |
| 2 | execution | Binance/Bybit/CCXT 实盘 bot 细节(testnet、WS+threading、TP/SL 挂单、云端 24/7)——本仓 okx/ccxt + freqtrade 式 exits 已覆盖大半;增量在**实盘部署运维**(见 backlog 映射) |
| 3 | formula_space | 其余 ~85% 内容(指标策略、ML 价格预测、MPT 教学、打假结论)——存档不追 |

### 可开 experiment 候选(数据当日可得,直接走 `run_experiment` 闸)

| family | 市场 | 数据可得性 | 备注 |
|---|---|---|---|
| `overnight_session_split`(隔夜 vs 日内收益拆分,§3.4) | us.stock(SPY/大盘 ETF) | ✅ committed baseline 日线 open/close 即可 | 有学术文献背书,不是纯零售拍脑袋;先做描述性拆分再决定是否做成 overlay |
| `crypto_st_reversal`(大跌后日线反转,§3.6) | crypto.spot(BTC/ETH, okx) | ✅ okx 日线随取 | formula_space,预期 REJECT,成本低 |
| `eth_hourly_reversal`(ETH 1h 反转,§3.6) | crypto.spot | ✅ EODHD intraday 1h | 真实动机是**跑通 intraday Phase 3 管线**,alpha 本身次要 |

### 缺数据/特性 → backlog 模块(`research/backlog/*.md`)

| 素材 | 缺什么 | 归属模块 |
|---|---|---|
| Polymarket 赔率(§3.5) | 预测市场数据源适配器(`DataSource` 或 macro 系列新 series) | `data.md`(新数据轴;先按 `DATA_SOURCES_REPORT` 新 source 检查单评估端点/历史深度) |
| Uniswap/Solana 链上数据 | 链上 RPC/subgraph 接入 + 存储 | `data.md`(优先级低于 Polymarket:链上微结构对 <$0.5M propshop 容量意义存疑) |
| 期权链/vol smile | 期权数据(EODHD options 端点需升档,见 DATA_SOURCES_REPORT) | `data.md` |
| 实盘 bot 24/7 运维(云部署、TP/SL 挂单监控、断线重连) | paper→live 部署基建 | `deployment.md`(paper_track 线) |

## 5. 不值得追的

- **指标参数策略全家桶(~53 条)**: 公式空间,282 判决实证公开公式无一过闸——他自己的大规模测试也反复得出同样结论。
- **打假系列本身(~22 条)**: 结论恒为"不 work",信息量 = 本仓已有先验,无需逐条看。
- **三角套利/交易所间套利**: 延迟竞争领域,Python REST 轮询无位置,fee 后无残余。
- **ML 价格预测教程(~22 条)**: 无 PIT 纪律、无成本模型、单 split,教学级。
- **MPT/efficient frontier 教学(~18 条)**: 本仓 F1–F5 风险层 + ERC/优化器已在其上。
- **他的 $29/月回测 SaaS**: 单 train/test split + LLM 生成代码,严格性远低于本仓双闸;只作竞品观察。
- **Python 基础/职业/IDE(~82 条)**: 与研究无关。
