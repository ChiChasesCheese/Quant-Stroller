# Patrick Boyle 频道调研(video scout)

- **数据**:`research/video_scout/data/patrick_boyle.json`(463 条视频元数据,抓取于 2026-07-10)
- **分析框架**:`src/quant/scout/insights.py` 六档方法论(tier 1: data_axis / capacity_niche / structure_window;tier 2: who_knows_what / execution;tier 3: formula_space)+ CLAUDE.md「资金规模约束」(<$0.5M propshop,capacity 只报不淘汰,成本与最小交易粒度不放宽)
- **转录情况**:计划转录 6 条(Jane Street India / Prediction Markets / LME Nickel / Vol Arb / Merger Arb / Kelly),**第 1 条成功后即被 YouTube IP 限流**(ScoutNetworkError),按纪律停止转录,其余 5 条改用标题+元数据分析。

## 1. 频道概览

Patrick Boyle 是前衍生品交易员、量化对冲基金创始合伙人、伦敦高校金融学教授(频道内有他完整的大学课程录像),102 万订阅。频道有明显的两个时代:**2020–2021 是教学频道**(期权定价/希腊字母/互换/VaR/GARCH 等约百条教科书式短课 + 19 条大学整讲),**2021 至今转型为每周金融时评/纪录片**(中位数 19 分钟、24.1 万观看,全频道累计 1.73 亿观看)。对本仓的价值**不在公式**(教学部分全是教科书内容,formula_space 档),而在他作为业内人对**机构行为(who_knows_what)与市场结构事件(structure_window)**的解读——Jane Street 印度案、LME 镍撤单、负油价 ETF、指数纳入机制这类"结构如何决定谁赚钱"的一手叙事。

## 2. 内容类别盘点

463 条按标题关键词启发式聚类(与 `insights.py` 的 `classify` 同一思路;边界±5% 噪声,如 SpaceX IPO 系列按关键词落入"市场结构"但实为时评):

| 类别 | 数量 | 代表视频(观看数) | 价值 tier |
|---|---|---|---|
| 宏观/地缘/科技时评 | ≈191 | Neom - The Line(300 万)、Canada is a Warning(110 万)、Tech Bros Inventing Things That Already Exist(200 万) | tier 3(叙事,无信号;本仓宏观层已有实证结论:macro 是波动律不是择时信号) |
| 衍生品与期权教学(2020 短课系列) | ≈76 | What Are Financial Derivatives?(6.4 万)、Volatility Arbitrage - How does it work?(5.4 万)、The Volatility Smile(3.9 万) | tier 3 formula_space(教科书;若日后开期权线可当入门参考) |
| 公司崩塌/危机事件解读 | ≈44 | WeWork(220 万)、Evergrande 系列(约 10 条)、Silicon Valley Bailout(92.9 万)、Credit Suisse ×3 | tier 2 who_knows_what(强平/挤兑/保证金机制的一手叙事) |
| 欺诈与骗局 | ≈42 | Epstein - Follow The Money!(470 万)、Charles Ponzi 纪录片(210 万)、FTX 系列(约 6 条)、Wirecard、Archegos | tier 3(娱乐为主;副产品:欺诈红旗=数据质量思维) |
| 市场结构/机制事件 | ≈41 | Jane Street India(29.2 万)、Cancelled Nickel Trades on the LME(21.8 万)、Negative Oil Prices/USO ×3、GameStop/WSB ×4、Index Adds & Deletes、Do Companies Pay For Index Membership? | **tier 1 structure_window + tier 2 execution(全频道最高价值桶)** |
| 对冲基金/量化实务与人物 | ≈28 | How They Got Rich!(180 万)、Soros Broke the BoE(120 万)、James Simons/RenTech(23.6 万)、Quant Trading - A History(18.7 万)、Merger Arbitrage(12.1 万)、Risk Parity | tier 2 who_knows_what |
| 大学课程整讲 | 19 | Applied Portfolio Management Class 1-7(Class 1 达 30 万)、Financial Derivatives Class 7-10、复习课 ×6 | tier 3(系统性参考;Hedge Fund Strategies 两讲是策略分类学好材料) |
| 统计与风险工具 | ≈14 | Kelly Criterion(18.4 万)、Probability in Finance(10.9 万)、VaR/CVaR/GARCH ×5、Monte Carlo、Chart Crimes | tier 3(本仓已有更强工具:DSR/PBO/purged-CV 超出其覆盖) |
| 金融史纪录片 | ≈8 | Hard Times - The Great Depression(110 万)、John Law/Mississippi Bubble(53.7 万)、South Sea Bubble(70.5 万)、1987 Crash(64.6 万) | tier 3(危机 regime 的定性素材,呼应本仓「危机凸性」框架) |

另有 6 条长访谈散落各桶(Hugh Hendry 4265s、Victor Haghani/LTCM 3486s、Jack Schwager 3056s、Adam Robinson 5690s、Zeke Faux 4358s、Manoj Pradhan)——tier 2,业内人讲"什么策略在什么容量下死掉",对 propshop 选型有参照价值。

## 3. 精选视频深读

### 3.1 How Jane Street Made $4.3 Billion in India—Then Got Banned!(ZzjfDS7y1aA,已转录,21k 字符)

**关键论点(全部来自转录):**

- **市场结构倒挂**:印度衍生品成交额是现货的 300+ 倍(有些天 350 倍),2024 年印度占全球股指期权成交量 89%。驱动力:散户+零佣金 App+0DTE 期权;散户常用 100 倍杠杆,9/10 散户亏钱,四年合计亏 330 亿美元——**在一个单边上涨的市场里**。
- **结构窗口的形成与关闭是可辨认的**:2010 年代印度对量化不友好(证券交易税 STT、外资盘中做空受限、杠杆管制、co-location 落后)→ 2010 年代末 NSE 升级 API/co-location + 外资衍生品松绑 + 散户爆发 → Jane Street 2020 设 Mumbai 实体,2023–2025.3 赚 43 亿美元(占其全球收入 14%)→ 2025 SEBI 禁入 + 追缴 5.66 亿。**从开窗到监管关窗约 5 年**,与 insights.py「结构变化后头 1-2 年 alpha 最肥」的定价一致。
- **被指控的机制本身是教科书级的 expiry-day 玩法**:SEBI 称之为 "Intra-Day Index Manipulation"——上午买入 BANKNIFTY 低流动性成分股/期货推高指数,同时在高流动性期权上反向建仓(买 put 卖 call);下午倒仓砸盘,期权端获利远超现货端亏损(2024-01-17 单日 8600 万美元,占部分成分股成交 25%)。第二个模式 "Extended Marking the Close":尾盘一小时用现货砸/拉收盘定价。**核心结构条件:期权比现货更好交易,现货比期权更好推动**——期权按现货定价结算,套利与操纵只有一线之隔(Matt Levine:当日期权对现货有 1.6% 溢价,卖贵买贱是教科书套利;且 JS 买现货时期权价在跌,与"拉指数抬期权"叙事矛盾)。
- **who_knows_what 的经典案例**:Jane Street 2024 年 4 月起诉跳槽 Millennium 的两名交易员窃取"高度专有策略",诉讼文件暴露策略在印度期权——**两大机构为一个策略打官司,本身就是最强的"这里有钱"信号**,SEBI 正是由此顺藤摸瓜。
- **摩擦成本决定物种分布**:STT 使高频策略在印度长期不可行,套利关不掉、点差常年偏宽——高摩擦市场是慢策略的庇护所(与 CLAUDE.md 资金约束条款"成本模型不放宽"同一逻辑的另一面)。

**与本仓能力对照**:我们没有印度数据源/交易通道(不可直接做);但「散户衍生品主导市场的 expiry-day 效应」可迁移到已有能力:EODHD intraday 1m/5m(`EODHDIntradaySource` + `VectorEngine(session_aware=True)` + `intraday_cost_bps`)覆盖 US ETF/crypto;A 股(jqdata 面板)同为散户主导市场但无个股期权。诉讼/招聘作为 who_knows_what 信号源可进 scout 习惯。

### 3.2 未能转录的 5 条(标题+元数据分析,IP 限流)

| 视频 | 元数据 | 为何入选/标题层判断 |
|---|---|---|
| Prediction Markets Are a Scam With a Chart(e0nsou-1Q2k) | 1861s,95.3 万 | 预测市场(Kalshi/Polymarket)是 2025-26 最典型的 structure_window 新品种;标题指其图表营销误导。新品种+散户涌入=Jane Street 印度案的早期形态 |
| Cancelled Nickel Trades on the LME(tHXF5LyLI4M) | 1234s,21.8 万 | 2022 青山镍逼空后 LME 撤销成交——交易所可以事后改规则,是尾部风险/场所风险的一手案例(配套 The Great Nickel Heist! 36.3 万) |
| Volatility Arbitrage - How does it work?(D1OKeE0N71Q) | 851s,5.4 万 | 教学桶里少数讲"策略如何赚钱"而非"工具怎么用"的;VRP 已在本仓宏观层(`quant.macro.indicators` 的 VRP) |
| Merger Arbitrage Hedge Fund Strategy(VnQs_HhfYKI) | 1407s,12.1 万 | 事件驱动策略分类学;并购套利数据(交易公告/条款)是我们没有的数据轴 |
| How Does Leverage Affect Trading Returns? Kelly Criterion(UjsC2sk7vVg) | 1205s,18.4 万 | Kelly/杠杆——本仓 sizing 层已有 ERC/逆波动率,教学价值为主 |

## 4. 对本仓的可用点(按六档)

他的价值分布验证了 scout 方法论的预判:**几乎全部落在 who_knows_what 和 structure_window,公式层为零**(教学桶无一条超出教科书)。

### tier 1 — structure_window / capacity_niche / data_axis

**可开 experiment 的候选(数据可得,能进 `run_experiment` 闸门):**

1. **指数纳入/剔除事件流(family: `index_reconstitution`,us.stock)** — 源自 "Do Companies Pay For Index Membership?"、"Index Adds and Deletes"、"Tesla To Join the S&P 500"。本仓已有唯一关键数据:`market_data/reference/sp500_constituents.csv`(PIT 成分史)→ 事件日期免费拿到,价格走 `load_bars`。经典纳入效应已被文献宣告衰减(formula_space 风险),**值得测的是剔除侧/被动资金强制流一端**(卖压过冲+回复),月频、小容量友好。验收照仓规:OOS Sharpe ≥ 0.5 net。
2. **Expiry-day 结构效应(family: `expiry_day_flow`,us.stock ETF,intraday)** — Jane Street 案的可迁移内核:期权结算日现货端的系统性日内模式(pin/尾盘流)。数据:EODHD intraday 5m/1h(1m 仅 ~120d 深度,先用 5m);月度期权到期日历可硬编码(每月第三个周五)。恰好填 intraday Phase 3(第一个日内 alpha)的坑。风险:美股是机构主导市场,效应可能已被套平——但这正是闸门该回答的问题。

**缺数据/特性 → backlog 模块:**

- **预测市场(Kalshi/Polymarket)监控** → `research/backlog/data.md`(新数据轴):新品种上市即 structure_window,当前无数据源/无交易通道;先挂"待价格 API 可得"条目,不投研发。
- **并购套利事件数据**(公告/条款/spread)→ `research/backlog/data.md`:EODHD 当前档位无 M&A 端点(见 DATA_SOURCES_REPORT),纯数据瓶颈。
- **散户流/强平流代理**(GameStop/WSB、Archegos、印度散户 330 亿亏损的镜像)→ `research/backlog/strategy-research.md` 危机凸性框架下的"强制流"卫星:美股无免费散户订单流数据(印度案说明这个流很肥),数据轴未解。

### tier 2 — who_knows_what / execution

- **诉讼/跳槽/招聘 = 策略位置信号**:Jane Street v. Millennium 诉讼直接暴露"印度期权有 40 亿级策略"。可作为 `quant scout` 的低成本习惯(GitHub/arXiv 之外盯 quant firm 诉讼新闻),产出走 `post_insight(origin=curated)` 入 `research/insights/`。
- **场所风险进风控清单**:LME 撤单、印度追缴、交易所冻结(Bitcoin Is Crashing and Exchanges Freezing Up)——对 crypto 线(okx 单一场所)是真实尾部;`research/backlog/risk.md` 挂一条"场所/对手方风险段落进 book 层假设文档"。
- **高摩擦市场=慢策略庇护所**:印度 STT 叙事反向支持 A 股微盘线(印花税挡住高频,横截面慢信号的点差成本可控)——不新增工作,强化 zz1000 sleeve 的定位信心。
- **访谈桶(Haghani/LTCM、Hendry、Schwager)**:业内人讲容量与死法,给 propshop 选型定性参照;不开票,备查。

### tier 3 — formula_space(只存档)

- 全部教学内容(期权定价/希腊字母/VaR/GARCH/Kelly):本仓统计工具(DSR/PBO/purged-CV)已在其上;若开期权线,他的 2020 短课系列+Financial Derivatives 整讲是最快的团队入门材料(免费、体系完整)。
- 金融史纪录片(1987/大萧条/South Sea/John Law):危机 regime 定性素材,可在写 `docs/concepts/` 危机凸性页时引用,不产生实验。

## 5. 不值得追的

- **≈191 条宏观/地缘时评**(Neom、Brexit、Canada is a Warning、Epstein 系列等):叙事无信号,且本仓已有实证定论——宏观状态是波动律不是收益择时信号,听他讲宏观不会改变任何仓位逻辑。
- **欺诈/骗局桶的绝大部分**(Ponzi 纪录片、名人翻车):娱乐性内容,对研究漏斗零输入。
- **统计教学桶**:VaR/GARCH/Monte Carlo 是我们已经超越的工具层,重看是负时间。
- **他的个人投资建议类**(My Investment Plan For 2022!、Millionaire Habits):面向散户,与 propshop 无关。

---

*生成:2026-07-10 video scout(转录 1/6 成功后限流,余用标题分析);分类为标题关键词启发式,类别边界有 ±5% 噪声。*
