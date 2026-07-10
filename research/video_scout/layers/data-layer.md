# 视频情报蒸馏 · 数据层(data)视角

- **日期**:2026-07-10 · 输入:`research/video_scout/data/catalog.csv`(15 频道 4139 条元数据)、
  `data/transcripts/*.txt`(21 条已采转录:16 条 Jane Street 技术讲座 + 5 条 QuantPy)、
  5 份种子频道调研文档(quantpy/quantinsti/algovibes/kevin_davey/patrick_boyle)。
- **问题域**:数据源/数据轴(别人有我们没有的输入)、PIT/生存偏差、数据质量、另类数据、
  期权链/订单流/基本面/事件数据、跨市场数据。
- **诚实声明**:转录覆盖极薄(21/4139,且多为 Jane Street 工程讲座)。凡情报来自转录或
  已蒸馏调研文档的注明出处;仅凭标题+元数据推断的一律标注**「标题级推断」**,不得当实现依据。

---

## 1. 数据层相关视频清单(按 catalog 标题筛,34 条)

筛法:pandas 对 title 跑数据关键词正则(data/dataset/survivorship/tick/order flow/options
chain/IV/sentiment/news/fundamental/earnings/alternative data/universe/split/delisted/
prediction market/intraday DB/api/feed 等),命中 288 条,人工去掉纯教学/营销后留数据层真相关:

| # | 频道 | 标题(video_id) | 为什么相关 |
|---|---|---|---|
| 1 | quantpy | Inferring the Aggressor using Options Data(OF230bS6yo8) | 期权逐笔流→主动方分类(quote/tick rule),期权订单流数据轴的演示 |
| 2 | quantpy | Historical vs Implied Volatility with 10yrs Options Data(ZrXM0KizUsM) | 10 年逐行权价 IV 历史 = 我们 vrp family 已判决线的真数据缺口 |
| 3 | quantpy | Can You Compare Intraday Volatility Surfaces?(b7gP1UW8zzE) | 日内 IV 面数据可得性(ThetaData) |
| 4 | quantpy | Standard Price and Volume Bars \|\| Financial Data Structures(c6_cW8-wBIk) | López de Prado 式 tick/volume/dollar bars——依赖逐笔数据 |
| 5 | quantpy | Statistical Analysis of Temperature Data … Weather Derivatives(4zV-ZyQHl7s,**有转录**) | 免费另类数据轴样本:气象局 150 年温度序列 |
| 6 | hudson_thames | Financial Data Structures: Tick, Volume, and Dollar Bars(vxIc34xhMKI) | 同上,mlfinlab 官方实现方 |
| 7 | hudson_thames | Information Driven Bars (Run and Imbalance)(WOkbYim0DR8) | 信息驱动 bar——采样口径即数据层设计决策 |
| 8 | hudson_thames | Financial Data Structures: Futures Roll(AXrHjhnHGZw) | 期货连续合约展期拼接——期货数据线的核心工程 |
| 9 | hudson_thames | Synthetic Financial Data Generation with MlFinLab(rRscFvpKb2s) | 合成数据作稳健性检验素材 |
| 10 | algovibes | MOMENTUM on NASDAQ … SURVIVORSHIP BIAS FREE(OHYExP6RVFU) | 零售圈也开始处理生存偏差——对照我们 PIT sp500 universe |
| 11 | algovibes | Polymarket API with Python [COMPLETE WALKTHROUGH](Nkfya65vTlM) | 预测市场赔率数据轴(事件概率的市场定价) |
| 12 | algovibes | Backtests Too Slow? Fix Your Data Layer with Parquet + DuckDB(Tbo_QgYY6Tw) | 与本仓 DuckDBStore/IntradayStore 技术选型同构的行业共识信号 |
| 13 | algovibes | I Built a 9 Million Bar Stock Database (AI Kept Breaking It)(H6B8Tbnlfxw) | AI 辅助建库踩坑——分层纪律的反面教材 |
| 14 | algovibes | How To Build an INTRADAY Stock Price Database with Python & SQL(NYf2XyS_dxM 等 3 条) | 零售日内库的前向累积模式,与我们 intraday 前向累积同构 |
| 15 | algovibes | Deep Dive into Uniswap: Liquidity Pool Pricing & Transaction Data(ZigcEBbLZJI) | 链上 DEX 池数据轴 |
| 16 | algovibes | yfinance Update 2025: What You NEED to Know!(037_883wHGo) | 上游 schema/接口 drift 情报(我们 YahooChart/YFinance 双实现正是为此) |
| 17 | quantinsti | Seconds snapshot data Vs True tick-by-tick data(Rexui8FzKNU) | 快照 vs 真逐笔的口径差——日内数据质量的关键区分 |
| 18 | quantinsti | Intraday Implied Volatility: What Python + Options Data Reveal(ISVFhvECvzc) | 日内 IV 数据源与可得性 |
| 19 | quantinsti | Webinar on Futures Trading, Sourcing Data, and Challenges(BrUdMUx7VLY) | 期货数据采购的实务边界 |
| 20 | quantinsti | Where to get historical and real-time market data?(_pBYXEbPKfQ)/ Find Your Ideal Data Sources(f_noS2Tu7jI) | 散户可得数据源普查索引(弱,但是 vendor 清单) |
| 21 | quantopian | Universe Selection(oa5RhuHVbH0)/ Identifying Your Tradable Stock Universe(06NPWli7oko) | universe 构建方法论——对照我们 PIT 成分掩码 |
| 22 | quantopian | Seeking Alpha in Alternative Data(6Sp5ddiuow8)+ "The Book of Alternative Data" w/ Denev & Amen(xZpE14CPZ4k) | 另类数据尽调框架(书作者亲讲) |
| 23 | quantopian | Text Mining Unstructured Corporate Filing Data — Yin Luo(Z5I_45hIcv4) | SEC filings 文本→因子,事件/文本数据轴 |
| 24 | quantopian | Using Earnings Announcements In Your Trading Strategies(6_ett4fersc)+ Earnings Announcement Risk Framework(sDnRY1fAWeo) | earnings 日历数据轴(我们 PEAD 线的 gate) |
| 25 | quantopian | Beware of Low Frequency Data — Ernest Chan(m7IPbPg_ME8,12k) | 低频数据的统计陷阱(样本量/最小可检测 Sharpe——我们 audit_bars 已内置) |
| 26 | quantopian | Quant Radio: How Foreign Market Data Predicts US Stock Movements(KJHN31FRy8Q) | 跨市场 lead-lag 数据轴(我们 macro store 已有 SPX/EEM/EURUSD/BTC refs) |
| 27 | quantopian | Quant Radio: The Return of the Stock Split(xXceDil80ZU) | 公司行动(拆股)作为事件数据——呼应我们 MO spinoff 战役 |
| 28 | quantopian | Upload Your Custom Datasets with Self-Serve Data(uCurSq6JAKM)/ Use Your Custom Data to Find Alpha(NULfIn9f9kY) | 平台级"自带数据"契约设计——对照我们 vault/staging CSV 契约 |
| 29 | quantminds | Matt Napoli, 1010data: alternative data's past, present, and future(XOFM8NKvPeg) | 另类数据行业演化(vendor 侧视角) |
| 30 | quantminds | Carol Alexander on BITIX, crypto data(EI8bakJW76o) | 加密数据质量/指数构建(学界视角) |
| 31 | cornell_cfem | Using Graph Neural Networks to Discover Supply Chain Edges — Bloomberg(PtzCJvdWdJc) | 供应链图数据轴(momentum spillover 的原料) |
| 32 | cornell_cfem | Deep Learning for Market by Order Data — Oxford-Man(yqccDoujAUc,18k) | MBO 级订单流数据(机构级,超出我们资金档) |
| 33 | flirting_with_models | Angana Jacob — Data as the True Competitive Moat(B3EG2k6G29M);Kai Wu — Mining Unstructured Data for the Intangible(MWxqhPCEQmk);All About Alternative Data(vCtN6gjTsZs) | 买方视角:数据(而非公式)是护城河;无形资产因子=文本数据工程 |
| 34 | chat_with_traders | Manoj Narang: High-speed trading, alternative data, originality(Svh7ss93c34);Dark pool mechanics — IEX(dbw4wFtC9II);Fingerprinting the Big Players: Hidden Order Flow(v-0Hf2hd-qs) | 从业者讲 alt-data/暗池/订单流指纹——who_knows_what 级数据轴情报 |

另记一档(工程而非数据轴):janestreet《Building a Data Warehouse From Scratch》(EnsZazeC1h4,25k)
——顶级 prop 自建数仓的公开讲座,催化剂见 §5;两条 Top Traders Unplugged(iobCK_0Cakg
"Do Alternative Markets Trend Better?"、gRhsPXwi-qk "Overlooked Markets")指向**冷门期货
市场数据**(alternative markets)= CTA 圈公认的 breadth 来源。

## 2. 已有转录 + 调研文档提炼的具体情报

**转录覆盖现状**:21 条 ok 转录里 16 条是 Jane Street 技术讲座(OCaml/ML infra,归架构层)、
5 条 QuantPy(期权入门/BS/VaR/MC/天气)。数据层真金主要在 5 份调研文档(其中
patrick_boyle 的 Jane Street India 一条有全文转录支撑)。

### 2.1 期权数据轴:零售价位即可达,且 crypto 有免费预演场(quantpy.md §3.1/3.2/4,标题级推断+系列结构)

- QuantPy 与 ThetaData 合作后的系列(Real-Time Streaming of Every Option Trade 26k、
  Inferring the Aggressor 14k、Intraday Vol Surfaces 19k)证明:**US 全市场期权逐笔成交+
  报价+历史链在零售订阅价位可达**——比 data.md「期权/波动率数据层」条目里列的
  Polygon/ORATS/CBOE DataShop 又多一个候选,且比 EODHD $99.99 All-In-One(无期权逐笔)更细。
- aggressor 分类算法(quote rule/Lee-Ready)是公开的、实现成本低——**瓶颈 100% 在数据轴**。
- quantpy.md 的关键路由判断:**crypto 期权是免付费试验场**——ccxt 逐笔 trades 自带 side
  字段、Deribit 期权链公共 API 免费(data.md 已有 `DeribitOptionChain` 待办),想预演
  「期权订单流」整条线应先走 crypto,优先级高于付费 US 期权数据。

### 2.2 印度案:结构窗口的数据侧教训(patrick_boyle.md §3.1,**转录已证实**)

- Jane Street 印度 43 亿美元:核心结构条件是「期权比现货好交易、现货比期权好推动」,
  衍生品/现货成交比 300+ 倍。**数据侧启示**:识别这类窗口需要的不是价格数据,而是
  **成交额结构数据**(衍生品/现货比、散户占比)——这类"市场体检指标"我们完全没有采。
- 摩擦成本决定物种分布:STT 挡住高频 → 高摩擦市场是慢策略庇护所——反向支撑 A 股微盘
  sleeve 的定位(印花税同构)。
- 诉讼/跳槽是最强 who_knows_what 数据源(JS v. Millennium 官司暴露策略位置)。

### 2.3 天气/温度:免费另类数据轴的完整样本(4zV-ZyQHl7s **转录全文**)

- 澳洲气象局(BOM)免费提供 **1859 年至今 150+ 年**逐日最高/最低温,双站拼接即用;
  HDD/CDD 指数 = max(0, T_ref − (Tmax+Tmin)/2) 的期间求和,OTC 期权按每 HDD 固定赔率
  + cap(常见 $500 至 $1M)结算。方法链:经典分解去趋势→Fourier 去季节→AR 建模残差。
- 判决(quantpy.md §4 已下):方法链完整、数据免费,但 CME HDD/CDD 流动性稀薄、
  无零售通道,**执行可达性存疑,不排队**。价值在于它是"免费官方另类数据轴"的范式:
  数据成本为零的轴,卡点永远在执行通道而不是数据。

### 2.4 零售数据工程已收敛到我们的选型(algovibes.md §3.2,标题级推断)

- Parquet+DuckDB 数据层、SQL 日内库前向累积、增量更新——零售教学圈的收敛点与本仓
  `DuckDBStore`/`IntradayStore`(partitioned parquet)/`load_bars` 缺口补取完全同构。
  **无新增量,但确认选型是行业共识**;差异化不在存储技术而在正确性层(PIT/对账/audit)。
- Algovibes 转录成功的那条(0Y6RUjJnFao,回测 SaaS):零售也开始卖"验证"而非"信号",
  但其验证 = 单 train/test split;数据质量维度为零。佐证我们 audit_bars + data-health
  + 双源对账是真差异化。

### 2.5 生存偏差已下沉到零售意识(algovibes OHYExP6RVFU,标题级推断)

- 零售频道标题直接打出 "SURVIVORSHIP BIAS FREE"(NASDAQ 动量,10k 观看)——生存偏差
  处理已是零售常识。我们的护城河不再是"知道要处理",而是**工程化程度**:PIT 成分文件
  committed、非成员 NaN 掩码、退市票 EODHD 全史(lake)、缺失票保守退出标记。

### 2.6 期货数据线的两个独立指向(kevin_davey.md §3.5 + hudson_thames 标题级)

- Kevin Davey:CME micro 合约(MES/MNQ/MGC/MCL,名义 $5K–25K/手)让 <$0.5M 账户能跑
  5–15 个不相关策略×多品种——propshop 约束的期货版解法(已进 data.md Scout 小节)。
- Hudson & Thames《Futures Roll》从 mlfinlab 角度独立指向同一工程:**连续合约展期拼接
  (back-adjust)是期货数据线的第一道正确性关卡**,做错 = 每个展期日一个假跳空
  (与我们 MO spinoff 幻影亏损同构的病)。两个频道从"资金容量"与"数据结构"两侧
  夹出同一条待开数据线。
- Top Traders Unplugged 两条 "alternative markets trend better"(标题级)补充:CTA 圈
  的 breadth 来源是**冷门期货市场**(碳、电力、奶酪类)——期货线若开,品种广度
  本身就是数据轴价值。

### 2.7 快照 vs 逐笔:日内数据的口径陷阱(quantinsti Rexui8FzKNU,标题级推断)

- 「秒级快照 ≠ 真逐笔」:快照会漏 bar 内成交序列与真实高低点,order-flow 类特征
  (imbalance/run bars,hudson_thames 系列)在快照数据上是**未定义的**。对本仓的含义:
  EODHD `/api/intraday` 的 1m/5m 是聚合 bar,**够跑 session-aware 回测,不够做
  信息驱动 bar/订单流特征**——这个口径边界应显式写进数据文档,防止未来 agent 在
  聚合 bar 上伪造微结构特征。

### 2.8 文本/事件数据:Quantopian 遗产档案的密度(标题级推断)

- Quantopian 60 条数据相关讲座是免费的 alt-data 尽调档案:Yin Luo(SEC filings 文本挖掘)、
  Saeed Amen(Bloomberg 新闻+大数据)、《The Book of Alternative Data》作者亲讲、
  earnings 公告框架、self-serve 自带数据契约。结合 flirting_with_models 的
  Kai Wu(无形资产=文本工程)与 Angana Jacob(**数据是真护城河,不是公式**)——
  买方共识:2015 后的增量 alpha 大头在文本/事件/另类数据轴,不在价格公式空间。
  这与本仓 282 判决(公开价格公式无一过闸)形成互证。

## 3. 与本仓数据层现状的 gap 分析

### 我们已有(且多数视频内容是我们的子集)

| 能力 | 本仓现状 | 视频圈对照 |
|---|---|---|
| 日频多市场基线 | US ~90 票 committed 2004→今 + CN jqdata 5511 票(pre_close 全收益)+ crypto okx + FX/INDX(lake) | 零售圈还在教 yfinance 拉数 |
| PIT/生存偏差 | SP500 PIT 成分掩码 + EODHD 退市票全史(lake ~61k 含退市)+ LEH 保守退出 | 零售刚意识到(§2.5);Quantopian 遗产讲过同套方法 |
| 数据质量闸 | audit_bars/audit_universe + data-health CLI + 双源对账(EODHD vs Yahoo,已抓 MO spinoff/半日收盘打印差)+ 层间纪律 CI | **全网视频无一频道有对应物**——这是真差异化 |
| 宏观/波动率指数 | 5 条收益率曲线+VIX 族(9D/3M/6M/VVIX)+DXY+credit+DVOL_BTC/ETH,committed 2004(2006/2021)→今 | QuantPy 用 ThetaData 才能做的 vol 期限结构,我们指数级已免费覆盖 |
| 日内 bar | EODHD 1m/5m/1h(1m ~120d,前向累积,gitignored)+ session-aware 引擎 + intraday 成本模型 | 与 Algovibes 的 SQL 日内库同构且更完整 |
| L0 湖 | fornax data_lake:EODHD 全史归档(US 含退市/FX/CC/GBOND/INDX + div/splits + 新闻情绪 t3)增量+overlap 重述校验 | Jane Street 级数仓纪律的 propshop 版 |

### 我们缺、且视频反复指向的(按指向强度排序)

1. **期权链/IV 面/期权订单流**——五频道共同指向(QuantPy ThetaData 系列、QuantInsti
   日内 IV、Algovibes vol smile、Patrick Boyle 期权教学桶、Quantopian)。现状:只有
   VIX 族指数与 DVOL 两个"面的一维投影"。已在 data.md 登记(ThetaData/EODHD 升档 +
   Deribit 免费预演);**gap 不在登记而在动手顺序**:Deribit 链适配器免费、shape 已知,
   却一直排在付费评估后面。
2. **事件/日历数据**(earnings 日历、公司行动事件表、指数纳入剔除日、期权到期日)——
   Quantopian earnings 框架、Patrick Boyle 指数重构/拆股。现状:div/splits 已在 lake t2,
   spinoff 检查器有原料;earnings 靠 EODHD 升档一个月(data.md 订阅决策,仍开放);
   **指数纳入/剔除事件其实可从已 committed 的 PIT 成分 csv 免费导出**——零新数据的事件轴。
3. **期货数据线**(连续合约+展期拼接)——Kevin Davey(容量侧)+ Hudson & Thames
   (数据结构侧)+ TTU(冷门市场 breadth 侧)三向夹击。已挂 data.md,vendor 未评估;
   §2.6 的增量是把「展期拼接正确性」写成该条目的验收标准。
4. **逐笔/订单流**(tick、MBO、暗池、aggressor)——QuantInsti 快照 vs 逐笔、Cornell MBO、
   CWT 订单流指纹。对 <$0.5M 中低频 propshop,**明确不追**(基础设施与容量都不在我们
   物种范围);但「聚合 bar 上不得伪造微结构特征」的口径边界值得钉进文档。
5. **预测市场/链上**(Polymarket、Uniswap、Solana)——Algovibes/Patrick Boyle。
   Polymarket 已挂 data.md;链上微结构对我们容量意义存疑,维持低优先。
6. **文本/另类数据**(filings、新闻情绪、供应链图、无形资产)——Quantopian/FWM/QuantMinds。
   新闻情绪 t3 已在 lake 归档路线图内;filings/供应链图是 US 基本面轴的延伸,当前
   US 侧连结构化基本面都还没有(CN 侧 jqdata 有 pubDate 对齐基本面)——**US 基本面轴
   是比另类数据更前置的洞**,而它卡在同一个 EODHD 订阅决策上。

### 净结论

视频圈情报**没有推翻任何本仓数据层决策**,反而三处互证:①正确性层(PIT/对账/audit)
是全网视频无对应物的差异化;②期权数据轴是最被反复指向的缺口,且免费预演路径(Deribit)
已在自家 backlog 里排队;③"数据是护城河、公式不是"(FWM Angana Jacob)与 282 判决互证。
真正的新增量是三个小而硬的点:快照/逐笔口径边界、期货展期拼接验收标准、PIT 成分文件
可免费导出指数事件流。

## 4. 建议落账的 backlog 条目(≤5,供主线汇总;本文档不直接改 backlog 文件)

> 查重说明:data.md「Scout 视频线索」已有 ①micro 期货线 ②Polymarket ③期权链/日内 IV
> (ThetaData or EODHD 升档)三条,下列建议**不重复登记**,只补真缺的。

| 模块文件 | 标题 | 正文 | 来源 |
|---|---|---|---|
| `research/backlog/data.md` | Deribit 期权链适配器提级为期权数据轴的第一步(免费预演) | 既有 `DeribitOptionChain` 待办(挂在「期权/波动率数据层」条目"还缺②")应提级为期权轴动手顺序第一位:公共 API 免费、`get_instruments`+`ticker` shape 已知,先在 crypto 上把「链→IV 面→(可选)aggressor 净流」管线跑通,再决定 US 侧付费(ThetaData vs EODHD 升档)——付费评估以免费预演的实测产出为依据,不空转比价。验收:BTC 期权链 EOD 快照入 store、能重建单日 IV smile。 | quantpy.md §2.1/§4(ThetaData 系列证明数据可达 + crypto 免费预演路由判断) |
| `research/backlog/data.md` | 快照 vs 逐笔口径边界:intraday 数据能力标注 | EODHD `/api/intraday` 是聚合 bar 非逐笔:够 session-aware 回测与 bar 级成本模型,**不够**做信息驱动 bar(imbalance/run)与订单流特征——此边界写进 `DATA_SOURCES_REPORT` 新 source 检查单与 intraday 文档,防止未来 agent 在聚合 bar 上伪造微结构特征;tick 级数据明确不追(资金档不符)。 | quantinsti Rexui8FzKNU + hudson_thames 信息驱动 bar 系列(标题级推断,口径区分本身是公开常识) |
| `research/backlog/data.md` | 期货数据线验收标准补「展期拼接正确性」 | 给既有「Micro 期货数据线」条目补验收标准:连续合约必须 back-adjust 展期(展期日零假跳空),用类 MO-spinoff 的事件表核对法验证(展期日 |Δclose| 对账 raw 两腿价差);vendor 评估时「是否提供已拼接连续合约+拼接方法可查」作为一票否决项。 | kevin_davey.md §3.5 + hudson_thames AXrHjhnHGZw(标题级推断;展期跳空病与已付学费的 spinoff 病同构) |
| `research/backlog/data.md` | 指数纳入/剔除事件流:从 PIT 成分 csv 免费导出 | `market_data/reference/sp500_constituents.csv` 的成分变更日 diff 即事件表(加入日/剔除日/票),零新数据、零成本;导出为 `market_data/reference/sp500_membership_events.csv` 供 `index_reconstitution` family(patrick_boyle.md 已列为候选,剔除侧卖压过冲月频小容量友好)与 data-health 的 PIT 掩码交叉校验共用。 | patrick_boyle.md §4 候选 1 + quantopian 指数事件视频(标题级);数据侧属既有资产的免费衍生 |
| `research/backlog/data.md` | 市场体检指标轴:衍生品/现货成交比等结构比率 | Jane Street 印度案的可操作萃取:识别"散户衍生品主导"型结构窗口需要**成交额结构比率**(衍生品/现货成交比、期权名义/市值比)而非价格;先只做 US/crypto 两市场的月频比率序列(CBOE/CME 公开统计 + okx 成交额,免费),进 macro store 当 regime 特征。低成本、纯公开数据;若比率极端漂移即人工触发 structure_window 调研。 | patrick_boyle.md §3.1(**转录已证实**的机制,指标化是我们的推断) |

## 5. 10 年 Agent 原生框架视角:数据层最该投的 1–2 个结构性能力

1. **「正确性即闸门」的自校验数据契约**——把 PIT 语义、复权口径、快照/逐笔粒度、修订
   历史(as-of)做成每个 source/series 的机器可读元数据,接新源 = agent 写薄 adapter +
   自动过 audit/双源对账/层间纪律 CI,人不看一眼也不敢错。理由:agent 时代接数据源的
   边际成本趋近零(OpenBBSource 裁定已预见),于是**数据入口不再稀缺,错误检测才稀缺**
   ——MO spinoff、^TNX ×10、WMT 假崩盘都是这条路线已付学费的证据,视频圈(§3)全网
   无对应物,这是加深现有护城河而非开新线。
2. **带 PIT 时间戳的事件库(L1.5)**——在 bars 与 panel 之间立一张统一 schema 的事件表
   (公司行动/earnings/成分变更/到期日/监管窗口,每行带"何时可知"时间戳)。理由:
   转录、filings、新闻→结构化事件的抽取成本正被 LLM 压到近零,**未来十年民主化最快的
   数据轴是事件文本,而稀缺资产是"这件事何时可知"的诚实时间戳**(pubDate 对齐纪律
   我们在 CN 基本面已做过一次);§4 的免费事件流(成分变更、到期日历)就是这张表的
   前两列,video scout 管线本身也是它的上游。

---
*生成于 video scout 分层蒸馏轮(data 层);转录覆盖 21/4139,凡未注明「转录已证实」的
视频内容均为标题级推断,补转录后应回填核实。本文档不改 backlog 文件,§4 供主线汇总落账。*
