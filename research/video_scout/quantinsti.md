# Video Scout:QuantInsti(YouTube 频道调研)

- 日期:2026-07-10
- 数据:`research/video_scout/data/quantinsti.json`(478 条视频元数据)
- 分析框架:`src/quant/scout/insights.py` 六档方法论(tier 1: data_axis / capacity_niche / structure_window;tier 2: who_knows_what / execution;tier 3: formula_space)+ CLAUDE.md「资金规模约束」(propshop <$0.5M,小资金有效优先,成本与最小粒度不放宽)
- **转录状态:0/6 成功。** 首个转录调用即命中 `ScoutNetworkError`(YouTube 屏蔽云 IP,`youtube-transcript-api` 提示 IP block),按规则立即停止转录,本文全部基于标题 + 元数据分析。第 3 节改为「精选候选清单 + 标题级预读」,已明确标注推断层级。

---

## 1. 频道概览

QuantInsti 是印度孟买的量化交易教育机构(EPAT 认证课程 + Quantra 在线课 + Blueshift 回测平台方),频道 478 条视频、累计约 226 万观看,但**中位数观看仅 1,100、中位时长约 5 分钟**——体量靠少数爆款(前 8 条 = 86 万观看,占全频道 38%)和海量课程宣传短片撑起。内容两极:约六成是 EPAT 招生素材(学员访谈/毕业典礼/职业 FAQ 短片,<5 分钟的短片有 238 条),约一成半是有真干货的嘉宾长讲座(≥1 小时的有 44 条:Ernest Chan、Thomas Starke、Euan Sinclair、Yves Hilpisch、Lawrence Harris 等),近期(2025–26)转向 AI/LLM 工作流与印度市场(Bank Nifty 期权、Zerodha API)实战。

## 2. 内容类别盘点(478 条全量,标题聚类)

聚类为有序关键词规则、首中即分(脚本内联于调研过程,规则:课程宣传 → 职业问答 → 平台 API → ML/AI → 期权 → 微结构 → 策略回测 → 组合风险 → 数据 → 其他)。

| 类别 | 数量 | 合计观看 | 代表视频 | 对我们的价值(tier) |
|---|---|---|---|---|
| 课程宣传与学员故事(EPAT/Quantra/毕业典礼/testimonial) | 187 | 620k | Learning Algorithmic Trading with EPAT(228k) | 无(营销素材) |
| 职业与行业问答(#AlgoTradingAMA、career FAQ) | 44 | 77k | Is C++ used for Algo Trading?(13k) | who_knows_what 弱信号(tier 2 下限):反映印度散户量化生态在问什么 |
| ML/AI/LLM 专题(含 Ernest Chan Q&A 短片、GenAI 系列、agentic AI) | 54 | 310k | Thomas Starke on ML Trading(51k) | formula_space 为主(tier 3);少数工作流类(agentic 研究系统)对流程有参考 |
| 策略与回测实战(mean reversion / momentum / pairs / Donchian / 回测教程) | 39 | 332k | Ernest Chan mean reversion 双讲(80k+50k) | formula_space(tier 3):公开公式,发表即衰减 |
| 券商与平台 API 教学(Zerodha Kite 五集、IB/IBridgePy、Blueshift、MT5) | 27 | 272k | Zerodha Kite Connect Part 2(43k) | execution 边缘(tier 2 下限):平台绑定教学,我们已有 broker ABC + Alpaca/CCXT |
| 微结构与执行/HFT(order book、VWAP/TWAP、slippage、latency、3.6h 微结构大课) | 20 | 72k | Order book dynamics in HFT(10k) | execution(tier 2):教育级,可当成本模型背景材料 |
| 期权与波动率(Greeks、IV、0-DTE、Bank Nifty 短跨式) | 11 | 23k | Implied Volatility From Theory to Practice(5k) | data_axis 指向(tier 1 的*线索*):干货依赖期权链数据,我们尚无 |
| 组合与风险管理(组合优化、rebalancing、Monte Carlo、money management) | 9 | 16k | Understanding Portfolio Optimization(8.2k) | tier 3:我们的 F1–F5 风险层 + optimizer 已覆盖且更严 |
| 数据源与数据分析(where to get data、Excel vs Python) | 8 | 32k | Find Your Ideal Data Sources(9.1k) | who_knows_what 弱信号(tier 2 下限) |
| 基础概念与其他(入门科普、COVID 系列、心理学、杂项 webinar) | 79 | 502k | What does it take to be a successful algo trader?(287k) | 无 |

合计 478 条。结构性结论:**这是一个营销漏斗频道,不是研究频道**——真正的信号密度在 44 条 ≥1h 嘉宾讲座里,其余 90% 可整体略过。

## 3. 精选视频深读(转录失败 → 候选清单 + 标题级预读)

原计划转录以下 6 条(按「对本仓最有用」筛选,避开课程宣传与直播回放);全部因 YouTube IP block 未获转录。以下为**标题/时长/元数据级预读**,非视频内容转述——若后续在非云 IP 环境重试转录,按此优先级:

| 优先 | video_id | 标题 | 时长 | 观看 | 选它的理由(对照本仓) |
|---|---|---|---|---|---|
| 1 | `FuULrgRBEj4` | Market Regime Detection Using ML: Dynamic Capital Allocation | 38m | 4k | 与本仓已确认的「宏观状态是波动律,用于 sizing 不用于择时」结论(`research/macro_indicators.md`、`MacroRegimeOverlay`)同一条线;想比对其 regime 特征集与分配规则是否有我们没有的输入 |
| 2 | `ISVFhvECvzc` | Intraday Implied Volatility: What Python + Options Data Reveal | 25m | 2.3k | 唯一的 data_axis 线索:日内 IV 需要期权链数据——我们没有的输入空间,想确认其数据源与可得性 |
| 3 | `sFwyS-L-aDE` | Dr. Ernest Chan's Ultimate Guide to Mean Reversion | 49m | 80k | 频道信号密度最高的讲者;Chan 的 mean reversion 框架(平稳性检验/半衰期/Johansen)是成熟公开方法论,预期 formula_space,但其对何时 MR 失效的经验值得核对 |
| 4 | `c2j-zs8YN3c` | 10 Categories of Mean Reversion Explained: Pairs, VIX, & ML | 17m | 6.5k | 分类学视频,想用作 MR family 命名的查重清单(避免别名虚增记分板) |
| 5 | `IlzYR9ZwFXc` | The Portfolio Rebalancing Nobody Taught You | 35m | 13k | rebalancing band/频率的工程细节,可能对 book 层再平衡(手数-aware 权重那条线)有参数参考 |
| 6 | `-TObBHDcINw` | Agentic AI in Trading: Build a Multi-Agent Quant Research System | 9m | 6.8k | 非 alpha,纯工作流:与本仓多 agent 协作纪律对照,看外界怎么分工 research agent |

明确声明:上表「理由」列是基于标题与本仓上下文的假设,**不是**对视频内容的事实陈述;任何要进 experiment 的参数必须等转录或人工观看后再登记。

## 4. 对本仓的可用点(按六档归类)

### tier 1 — data_axis(新数据轴)
- **期权链/日内 IV 数据**(`ISVFhvECvzc`、`HAN7v7wMZcI` Bank Nifty 短跨式、`y8cbF81rIRw` IV theory→practice):频道反复演示「期权数据 + Python」类内容,提醒我们期权链是本仓完全缺失的输入轴。现状:EODHD 当前 $29.99 档无期权端点(见 `src/quant/data/DATA_SOURCES_REPORT.html`)。**去向:`research/backlog/data.md`**(期权链数据源评估;验收:能拿到 US 或 crypto 期权 EOD 链 + IV,成本 < 数据预算)。非「可直接开 experiment」。
- **新闻/情绪数据**(`JAk20F2IWJ4` sentiment 讲座、`vVZNse7xiSs` alt-data AMA):同样卡在数据不在想法——EODHD news 需升档,已是 DATA_SOURCES_REPORT 已知缺口。**去向:`research/backlog/data.md`**(已有条目则不重复登记)。

### tier 1 — capacity_niche(容量角落)
- 频道的印度本土内容(Bank Nifty 周期权、Zerodha 散户生态)本质是一个**我们进不去的容量角落**:印度市场对外资散户准入 + 数据 + 券商全缺。结论:承认它是别人的庇护所,不追。无 backlog 条目。

### tier 1 — structure_window(结构变化窗口)
- 无。频道内容几乎全是成熟品种教学,没有新品种/规则变更窗口类信息。

### tier 2 — who_knows_what(谁知道什么)
- 该频道是「全球散户量化教育在教什么」的现成代理:被大规模教学的策略(15 popular strategies、pairs、Bollinger MR、momentum)= 最拥挤的公式空间,与 2026-07-08 因子库战役(282 判决,公开公式无一过闸)互为印证。**用法:当负面清单用**——凡在此类频道成为教学标配的 family,experiment 预期收益直接按 formula_space 定价,不必再花预算重测。
- `_pBYXEbPKfQ`(where to get data)、`f_noS2Tu7jI`(ideal data sources)可当散户可得数据源普查的索引,价值低。

### tier 2 — execution(执行层)
- `aoGbc2euL8I` EPAT 市场微结构大课(3.6h)、`PL8aVde9c2w` order book dynamics、VWAP/TWAP/slippage 短片系列:教育级但系统,可作 `backtest/slippage.py`(Corwin-Schultz + sqrt impact)假设的背景校验材料,以及未来写 `docs/concepts/` 微结构页时的对照大纲。无需开票。

### tier 3 — formula_space(存档)
- Ernest Chan 两条 MR 讲座、Donchian/Bollinger/screener 教程、组合优化与 Monte Carlo 系列:全部存档不追。我们的 VectorEngine 门 + DSR/PBO 已比其教学内容严格一个量级。

### 可直接开 experiment 的候选 vs 缺数据

| 候选 | family 名(建议) | stack | 市场 | 数据 | 判定 |
|---|---|---|---|---|---|
| ML regime 检测 → 动态仓位(视频 1 的主题,与我们 macro 线合流) | `regime_ml_overlay` | overlay | us.stock / crypto.spot | **已有**(market_data/ 基线 + market_data/macro/ 全量) | 可开——但先查 `research/backlog/portfolio.md`、`risk.md` 与 ledger 里 macro/regime family 的已有判决,避免别名重测 `macro_risk_state` 已否掉的择时用法;只测 sizing 增量 |
| VIX/波动率均值回归(视频 4 的第 10 类) | `vix_reversion` | alpha | us.stock(VIX 相关 ETP) | **缺**:VIX 期货期限结构;现有 macro store 只有 VIX 现货水平 | → `research/backlog/data.md`(VIX 期货/ETP 数据);数据到位前不开 |
| 日内 IV / 期权卖方策略 | — | — | — | **缺**:期权链 | → `research/backlog/data.md`;不建 family |
| Rebalancing band 参数(视频 5) | 不单独立 family | book | — | 已有 | 并入既有 book/optimizer 线,如有增量记 `research/backlog/portfolio.md` 一行,不开新 experiment |

## 5. 不值得追的

- **187 条课程宣传/学员故事 + 44 条职业 FAQ**(共 231 条,48%):纯营销漏斗,零研究信息。
- **Zerodha/Blueshift/IBridgePy 平台教学(27 条)**:印度券商 + 厂商自家平台绑定,与我们 broker ABC 架构无交集。
- **COVID 系列(约 10 条,2020)**:事件早已过期,且为叙事型不是方法型。
- **15 popular strategies / pairs / Bollinger 类策略教程**:被教学即被套利,formula_space 定价为零。
- **HFT/latency 内容**:资金规模与基础设施均不在我们的物种范围(<$0.5M propshop,成本墙另一边)。
- **GenAI 营销短片群(2 分钟内的 "GenAI explains VaR" 类)**:标题党切片,信息密度为零;仅 38 分钟的 regime 检测长片值得等转录。

---

### 附:方法与数据说明
- 统计口径:478 条,总观看 2,257,837;观看中位数 1,100;时长中位数 ~306s;≥1h 长片 44 条,<5min 短片 238 条。
- 聚类为标题关键词有序规则(首中即分),粗粒度,类别间个别错分(如 "10 Categories of Mean Reversion…VIX" 落入策略类)不影响量级结论。
- 转录通道:`quant.scout.video_transcript`,2026-07-10 于本沙盒(云 IP)全部被 YouTube 屏蔽;如需补转录,在住宅 IP 环境按第 3 节优先级执行,每次调用间隔 ≥10s。
