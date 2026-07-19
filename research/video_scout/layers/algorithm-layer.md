# 算法/信号层(alpha)· 跨频道视频情报蒸馏

- **日期**:2026-07-10(video scout 层视角轮;本文档为算法/信号层视角,与按频道的 `../<channel>.md` 调研文档互补)
- **输入**:`data/catalog.csv`(4139 条,15 频道)+ `data/transcripts/`(27 份,janestreet 16 / quantopian 6 / quantpy 5)+ 已有 5 份频道调研文档 + `research/backlog/strategy-research.md` + `research/backlog/done-and-rejected.md` + `research/ledger/`(69 个 family 判决)
- **方法论**:`src/quant/scout/insights.py` 六档定价(tier 1: data_axis / capacity_niche / structure_window;tier 2: who_knows_what / execution;tier 3: formula_space 存档不追)+ CLAUDE.md 资金规模约束(<$0.5M propshop)
- **富矿频道**:flirting_with_models(120,买方基金经理访谈,信息密度全 catalog 最高)、top_traders_unplugged(791,CTA/overlay 密集)、cornell_cfem(55,在职买方 seminar)、two_sigma(24,少而精)、quantminds(274,多为会议宣传短片,可用 <10%)。这五个频道**均无转录**(YouTube 云 IP 限流),以下频道级判断基于标题+时长+播放量元数据,需转录后回填核实的已标注。
- **核心结论先行**:4400 条里 90%+ 是 formula_space(教学/定价/会议宣传),与 2026-07-08 因子库战役(282 判决、公开公式无一过闸)互证。真正的算法层增量集中在三处:**① crypto 微结构/carry 角落(FWM S4-S7 从业者访谈反复出现,是 propshop 容量适配的唯一"活水"方向);② carry/期限结构族的系统性空白(本仓 fx_carry 死于无利率表、vol-carry 留白、商品 carry data-gated、crypto funding 从未测);③ overlay 层的"凸性 vs 溢价"配置纪律(TTU 全频道就是这一个主题,与本仓 docs/concepts/crisis-convexity 框架逐条对得上)**。

---

## 1. 相关视频清单(按 tier 分组,共 38 条)

### tier 1 — capacity_niche(容量角落:propshop 的结构性庇护所)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| I4n3KX4zYPA | flirting_with_models | Scott Phillips - Finding Ugly Edges in Crypto Markets (S7E15) | 标题即方法论:"ugly"=大钱不碰的角落;11k 播放,访谈类罕见高位 |
| 5qo5gxmGEt8 | flirting_with_models | Macrocephalopod - Managing a Mid-Frequency Crypto Prop Desk (S6E5) | 与本仓同物种(中频 crypto prop),运营边界一手信息 |
| Xza88ZbW80I | flirting_with_models | Sam Trabucco - Perpetual Swaps, Liquidation Cascades, and the USD-BTC-YEN Triangle (S4E8) | 永续/清算瀑布机制,funding carry 的对手盘叙事(Alameda 前联席 CEO) |
| jtTl_QKxyq4 | flirting_with_models | Annanay Kapila – Perpetual Futures Everywhere and All the Time (S7E24) | 永续合约扩张到万物 = structure_window 与 capacity_niche 交点 |
| HqCksxcX49w | flirting_with_models | Jeff Yan - HF Crypto Market Making & the Hyperliquid Exchange (S6E2) | 新场所(Hyperliquid)开窗期;13k 播放 |
| S1r6Jpdeomk | flirting_with_models | John Gu – Crypto Market Making & The Cold Start Problem (S7E30) | 新品种冷启动=流动性溢价窗口 |
| 17AIvA6R7JY | flirting_with_models | LightSpringFox - Crypto Market Making (S5E2) | 匿名从业者,做市角落实务 |
| GtCg6ZCQg04 | flirting_with_models | Thao Tran – Market Making Illiquid, Non Fungible Assets (S7E14) | 非同质化/低流动性资产做市=容量角落极端形态 |
| DKQA3RaREzw | flirting_with_models | Giuliana Bordigoni - Alternative Markets & Specialist Strategies (S5E14) | 另类市场(冷门期货)专营策略,Man AHL 视角 |
| Li_L04RmdGg | flirting_with_models | Vivek Viswanathan - Quant Equity in China (S4E10) | 直接对标本仓 CN 线(散户驱动市场的横截面残值),优先转录 |
| Dv0CmHbsD38 | top_traders_unplugged | Inside Calculo Capital: Crushing Commodity Markets with ML (Open Interest 15) | 小型 CTA 在商品上的 ML 实务(niche 品种选择) |

### tier 1 — data_axis(新数据轴)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| B3EG2k6G29M | flirting_with_models | Angana Jacob - Data as the True Competitive Moat (S7E26) | 论题=insights.py 方法论原文("alpha 来自输入不是变换") |
| MWxqhPCEQmk | flirting_with_models | Kai Wu - Mining Unstructured Data for the Intangible (S5E6) | 无形资产(专利/人才/品牌)NLP 横截面,慢信息轴 |
| PtzCJvdWdJc | cornell_cfem | Achintya Gopal (Bloomberg): GNN 发现供应链边 | 供应链关系数据→横截面传染 alpha,US 侧 data-gated |
| pOGG30R6_x8 | cornell_cfem | Vineel Yellapantula: Quantifying Text in SEC Filings | filings 文本轴,与「情绪因子层」backlog 条目同族 |
| lFE2davEmVs | cornell_cfem | Yuyu Fan (AllianceBernstein): NLP for Stock Selection | 买方在产 NLP 选股(who_knows_what 双重价值) |
| YXb4-YWTlhc | flirting_with_models | Benjamin Hoff – Commodity Futures Surfaces and the Cash-and-Carry Glue (S7E17) | 期货曲面=carry 族的数据形态定义 |
| iyA6cVmShC0 | two_sigma | Deep Learning for Sequences in Quantitative Finance (Kriegman) | 两 Sigma 公开讲序列建模;25k 播放,该频道唯二技术正片 |
| 2bE2iyRBK1E | two_sigma | Machine Learning Models of Financial Data | 同上(50k 播放);两条一起看=机构级 ML 姿态基准 |

### tier 1 — structure_window(结构变化窗口)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| KvQXeZ-DgHQ | flirting_with_models | Michael Green - The Active Impact of Passive Investing (S5E1) | 被动化=最大的一场缓慢结构变化;流驱动错定价的总纲 |
| k8GZYi2mR9E | flirting_with_models | Aneet Chachra - Surfing Flow for Fun and Profit (S5E4) | 机械流(指数再平衡/ETF 申赎)前置——支撑已登记的「指数纳入/剔除」线索 |
| Zi5_WrGMpVk | flirting_with_models | Moritz Heiden & Seibert – Trend-Following Spreads (S7E25) | 价差(而非 outright)趋势=拥挤度更低的同族变体 |
| FIzbeY2TQh4 | quantminds | The Evolution of Automated Option Trading | 期权自动化做市演进史=结构窗口如何开合(4.1k 播放长片) |

### tier 2 — who_knows_what(机构在用什么)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| GiP_kNOJeXU | flirting_with_models | Ben Wellington – Complex Feature Engineering at Two Sigma (S7E32) | 两 Sigma 特征工程组织方式一手叙述 |
| yxqTervPZe8 | flirting_with_models | Giuseppe Paleologo - Multi-Manager Hedge Funds (S7E11) | 23k 播放;pod 模式/风险中性化纪律,对本仓 pod/book 层直接可借 |
| CExrfbPIaL0 | flirting_with_models | Kevin Cole - Systematic Multi-Strategy from 100+ Models (S5E12) | 多模型集成的工业形态(vs 本仓 3-5 个低相关方向的克制路线) |
| npA8sI-k328 | cornell_cfem | Marcos Lopez de Prado: The 7 Reasons Most ML Funds Fail | 本仓 DSR/PBO 闸门的思想源头;当校准片不当新知 |
| w__p7uL5Mtk | flirting_with_models | Richard Craib - Crowd-Sourced Alpha with Numerai (S7E28) | 众包元模型=公式空间被套利干净后的一种组织形态回应 |
| _On7A7-xoyU | flirting_with_models | Bin Ren - text2quant (S7E2) | LLM 进研究管线的买方实践(对照本仓 scout/qlib 自动化) |

### tier 2 — execution(执行层)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| MI42T7IxFbY | cornell_cfem | Rama Cont & Capponi: Cross-Impact in Equity Markets | 横截面组合的真实冲击成本(本仓 costs.py 是单票 sqrt 模型) |
| 7She6jj8-cA | cornell_cfem | Kevin Webster: How Price Impact Distorts Accounting P&L | 冲击污染 P&L 归因——纸面收益与真实收益之差的定量化 |
| j_0Wh0y0I3I | cornell_cfem | Michael Sotiropoulos: Smart Order Router Allocation | 订单路由;超出当前规模,存档待成本墙另一边 |
| --a-3FvfxG0 | quantopian | Kirilenko: Latency in Automated Trading Systems(已转录) | 延迟经济学;结论支持"不打延迟战"的物种定位 |
| diLtyRg6cl4 | quantminds | Universal features of intraday price formation (Deep Learning) | Cont 组日内价格形成普适特征;日内 Phase 3 的背景读物 |

### tier 2 — overlay 选题(vol-target / 危机凸性;TTU 密集区)

| video_id | 频道 | 标题 | 为何入选 |
|---|---|---|---|
| CNR4PWWeibA | top_traders_unplugged | How to Deliver Convexity (Koulajian & Harris, TTU 133) | 凸性作为可交付物:与本仓「危机凸性 lead」框架同题 |
| 4DSBW2r6jew | top_traders_unplugged | The Art of Buying Cheap Volatility (Dave Dredge, GM 31) | 便宜凸性的筛选纪律(cross-asset tail hedge) |
| 2ySu499wb1o | top_traders_unplugged | Trend Following vs. Volatility (Cem Karsan, SI 215) | 趋势与 vol 两种凸性来源的互补/互斥边界 |
| ZQguNE5KDd0 | flirting_with_models | Roni Israelov – High Frequency Factors, the VRP, and Re-Thinking… | VRP 精细化(本仓 vrp_timing/vrp_term_structure 双 PASS 的延伸阅读) |
| JbYv9hDit84 | quantminds | Artur Sepp: Diversifying cyclicality risk of quant strategies | 策略周期性分散——scoreboard 按 stack 分段的理论版 |
| dztHBs9WSy8 | quantminds | Chris Cole at Global Derivatives 2012 | 危机凸性原教旨(Dragon portfolio 前身叙述) |
| DYKutUyD7eY | flirting_with_models | Corey Hoffstein - Rebalance Timing Luck (S2E11) | 再平衡时点运气:对本仓所有月频 family(含 zz1000 sleeve)是免费方差削减 |
| MCp01sHxog4 | top_traders_unplugged | Trend Following as a Return Enhancement Overlay (SI 297) | 趋势当 overlay 不当独立 alpha——与本仓 TSMOM 16 次 REJECT 后的正确用法一致 |
| BNE6VxTakzI | top_traders_unplugged | Stacking Returns with Trend Following (SI 200) | return stacking/portable alpha 的散户可达版本 |
| sLwYTNU4Uec | flirting_with_models | Andrew Beer - Replicating Hedge Fund Beta (S5E9) | CTA 复制 ETF:买凸性 beta 而非自建第 17 个 TSMOM |
| FDgisi4uFfc | flirting_with_models | Otto van Hemert - Seasonality Everywhere (S7E6) | 季节性系统盘点(对照本仓已拒 turn-of-month 族,读边界不读信号) |
| trHgNoUGp40 | flirting_with_models | Roberto Croce - Trend and Carry Within/Across Assets (S6E8) | trend+carry 双溢价配置——carry 是本仓的系统性空白 |

### tier 3 — formula_space(存档,举代表不罗列)

- Fqpgoitfxis(FWM,Pim van Vliet 低波深潜)——低波 IC 的结构性本仓已在 CN 双市场证实,但 long-only 收割不到、利润在空腿(qlib vol 家族 REJECT 判决);视频不会改变数据结论。
- ttZlKcwJ3RU(FWM,Jack Vogel 动量理论与实践)——xs_momentum/eq_mom/crypto_xs_momentum 全 REJECT,存档。
- F1h-E0DMxa4(cornell,Gordon Ritter RL 套利发现)、sXYW0KgCKbE(cornell,Ernest Chan ML 优化)——公式空间自动化搜索,282 判决先验下不占 n_trials 预算。
- quantopian「Quant Radio」全系(AI 生成论文转述,已转录 5 条,见 §2)——论文级公式空间的音频形态;唯一价值是免读原文的快速排除。
- quantminds 274 条中 ~200 条为会议宣传/XVA/定价/量子计算——卖方定价栈,与 alpha 无关。

---

## 2. 转录 + 调研文档的具体情报(带出处)

### 2.1 端到端可核的转录情报

**End-of-Day Reversal(`data/transcripts/-7Msb3Y-0ds.txt`,quantopian Quant Radio,2024-11 论文转述)**
- 具体数字:日内输家组在**最后 30 分钟**跑赢赢家组平均 **3.49 bps**;在最大/最活跃股票上依然成立(排除流动性解释);剔除最后 5 分钟仍在(排除收盘竞价机制解释);与新闻发布时点无关联。
- 归因三件套:①做市商 **gamma hedging** 对冲流;②散户 **buy-the-dip** 集中在尾盘(用小单规模 + Robinhood 数据三口径验证);③空头因隔夜风险在尾盘**收缩**新空仓。开盘时散户反而是 extrapolative(追涨),尾盘转 contrarian——同一群体日内两种机制。
- **对本仓的价值是"归因"不是"信号"**:同机制信号(日内反转/尾盘反转)本仓已在成本口径下判死(见 §3 intraday_reversal 族 16 笔全 REJECT)。这份转录的增量在于:若日后做 expiry-day 线(已登记的 scout 线索),gamma hedging 流是候选机制解释之一,事前假设可写"效应在期权到期日应放大"——可证伪、不加 n_trials。

**Designing Robust Trend Following(`-CoTtK2ag-U.txt`,Quant Radio)**:核心是"用统计假设检验把趋势信号从噪声里分离"。本仓 trend_decay_horizon 6 笔 REJECT + KAMA 守门 FAIL 已在更严口径下走过这条路;纯 formula_space,存档。

**Latency in Automated Trading(`--a-3FvfxG0.txt`,Kirilenko,quantopian)**:延迟军备竞赛经济学。结论方向支持本仓物种定位(成本墙这一边,不打延迟战);执行层参考,无 alpha 输入。

**天气衍生品系列(`4zV-ZyQHl7s.txt` + `2uTVahxdqek.txt`,quantpy)**:HDD/CDD 指数期权定价全流程(悉尼 150 年温度数据、时序分解+AR 残差建模)。是教科书级"真容量角落"——但执行通道(CME 天气期货/OTC)完全缺失,quantpy.md 已裁决归档 `research/backlog/archive.md` 一行,不重复登记。

**janestreet 16 份转录**:全部为工程/语言讲座(Effective ML、Incremental、config-as-code、RustBelt 等),属**架构层**素材,不在本层视角内——留给 architecture-layer 蒸馏,此处只标注避免重复劳动。

### 2.2 调研文档中的算法层情报(转引,出处为各频道 md)

- **`../patrick_boyle.md` §3.1(Jane Street 印度案,唯一成功转录)**:①印度衍生品成交/现货 300+ 倍、散户 0DTE 主导——**散户衍生品化市场的 expiry-day 结构效应**是可迁移内核(已登记 backlog 线索);②结构窗口从开到监管关窗约 5 年,验证 insights.py "头 1-2 年最肥"定价;③**两机构为策略打官司=最强 who_knows_what 信号**(JS 诉 Millennium 暴露印度期权策略)——诉讼/招聘 JD 应成为常规 scout 输入;④STT 高摩擦市场是慢策略庇护所。
- **`../algovibes.md` §3.1(大规模负面信息)**:RSI(30/70) 均值回归被 buy-and-hold 碾压、BTC 15m 动量 "absolute bloodbath"、"crypto is even harder to trade than stocks on a systematic basis"——零售验证栈(单 split)都能测出公式空间已死,佐证 282 判决不是口径太严。
- **`../quantinsti.md` §4(拥挤度负面清单用法)**:凡进入大规模教学标配的策略族(pairs/Bollinger MR/momentum),experiment 预期收益按 formula_space 定价为零,不再花预算重测。这条纪律本文档 §1 的 tier 3 分档直接沿用。
- **`../kevin_davey.md` §4(第三闸)**:incubation(paper-track N 个月)应成为 promote() 的第三闸——TTU 大量"实盘与回测差异"访谈(如 O2QzYt6G43Q Understanding BIAS in Trend Following)从从业者侧支持同一结论。

### 2.3 元数据层的频道级判断(无转录,待回填)

- **flirting_with_models 是算法层单位信息密度最高的源**:S4-S7 明显向 crypto 微结构、商品 carry、QIS、多经理配置迁移——买方访谈的选题漂移本身就是 who_knows_what 信号(公开横截面因子话题在 S1-S3 后基本消失)。
- **top_traders_unplugged 791 条中 245 条命中 overlay 关键词**(trend/vol/convexity/carry/tail):它不是 alpha 源,是**配置纪律源**;对本仓价值集中在"凸性 vs 溢价"的边界案例(哪些 carry 在危机里变脸)。
- **two_sigma 24 条里只有 2 条技术正片**(ML models / DL for sequences),其余为品牌内容;cornell_cfem 55 条几乎条条是真 seminar,单位价值远高于 quantminds 的 274 条。

---

## 3. 与 ledger 已测 family 的对照(防重复的硬闸)

视频候选方向 → 本仓判决现状(`research/ledger/` 69 family + done-and-rejected.md):

| 视频里反复出现的方向 | 对应已测 family(判决) | 结论 |
|---|---|---|
| 尾盘/日内反转(§2.1 EOD reversal) | intraday_reversal_CS/TAQ/flat/realistic/costaware(16 笔全 REJECT,costaware 12 笔)、clv_reversal_*(4 笔全 REJECT) | **机制真、成本死**;不再以任何别名重测日内反转 |
| 趋势跟随全家族(TTU 主粮) | multiasset_tsmom REJECT、trend_decay_horizon 6 REJECT、KAMA 守门 FAIL、TSMOM 16 个 PR 已拒 | 自建趋势关死;视频的正确读法是 overlay 配置(MCp01sHxog4)不是信号 |
| 低波/BAB(Pim van Vliet 等) | clean_bab REJECT(0.65)、qlib vol 家族 CN/US 双市场 REJECT(利润在空腿,A股 long-only 收割不到) | 存档;唯一残路是期指对冲版(已在 backlog P0) |
| 横截面动量/反转/52wh | xs_momentum、xs_reversal、high52w、residual_momentum、intl 四国全 REJECT | 静态横截面死亡地图已横跨 US/CN/UK/DE/HK/KR,别名警惕 |
| 隔夜效应(市场结构叙事常客) | overnight_anom_ts_etf 12 笔(唯一 PASS 是 0 成本 cell)、overnight_momentum REJECT | 消费级成本下无解;overnight_session_split 线索已登记,合账历史 DSR |
| 季节性(Otto van Hemert) | turn-of-month 族 11 个 PR 已拒 | 存档 |
| VRP/vol overlay(Israelov/Karsan/TTU) | **vrp_timing 3 PASS、vrp_multihorizon 2 PASS、macro_vol_target 系 12 笔 PASS** | 本仓唯一整建制存活的 overlay 栈;视频是精细化素材不是新 family |
| carry 族(Croce/Hoff/Rushton/Osman) | fx_carry REJECT(代理版,死于无利率表)、bond_carry REJECT(择时版);**vol-carry / 商品 carry / crypto funding carry 从未测** | **这是对照表里唯一的系统性空白**,见 §5 建议 |
| crypto 方向 | 仅 crypto_xs_momentum REJECT、dc_crypto REJECT | crypto 微结构/carry/事件几乎未着墨,与 FWM 从业者密度形成反差 |
| ML 集成/因子挖矿(Ritter/Chan/Numerai) | vault_* 58 笔 REJECT、model_ic_combine REJECT、282 判决 | 公式空间自动化已付足学费,不再进 |

**别名风险自查**:本文档建议(§5)刻意避开上表所有已判 family;「funding carry」「vol carry」「商品 carry」与 fx_carry/bond_carry 是**不同数据轴上的不同机制**(展期/资金费率 vs 利差代理/期限利差择时),按 CONTEXT.md 术语纪律各立 family 名,不挂靠。

---

## 4. 10 年框架:算法层最该投的两个结构性能力

**① carry/期限结构族的统一能力(数据轴 + 数学 + 卫星纪律)。** 全部视频证据收敛于同一事实:从业者(FWM S6-S7 的 Croce/Hoff/Rushton/Osman/Baltas,TTU 的 carry 系列)把 carry 当作与 trend 并列的两大耐久溢价之一,而本仓 69 个 family 里 carry 覆盖率≈0(两次尝试都死于**数据代理**而非机制:fx_carry 无利率表、bond_carry 是择时不是 carry)。carry 的共同数学是"期限结构斜率→展期收益",共同数据形态是"曲线/费率序列"——建一次能力(利率表、VIX 期货或 ETP 代理、fornax cn_futures 连续合约、crypto funding 费率),解锁 4 个独立 family(FX 真 carry、vol carry、商品 carry、crypto funding carry),且每个都天然带 TTU 反复强调的危机变脸风险标注(做空溢价型→严格限权卫星,配置纪律现成)。这是"一铲多矿"的典型,10 年内不会被套利掉的是**数据轴组合**而非任何单条 carry。

**② event-time 研究能力(从日历时间到事件时间)。** Boyle 的 expiry-day/指数事件、Chachra 的 flow surfing、Green 的被动化结构叙事、guidance PEAD(本仓当前最强 lead,0.52/dsr 0.82)的 event-time 验证需求、EOD reversal 的 gamma 归因——**五条相互独立的证据都指向"机械流在确定时点造成可预期错定价"**这一类,而本仓 VectorEngine/run_experiment 管线是纯日历时间的(月末再平衡、日频对齐)。缺的是一次性框架能力:事件窗对齐、event-time 累积收益、事件重叠去污、事件族的 n_trials 记账。这个能力同时服务已登记的三条 scout 线索(expiry-day、指数纳入/剔除、PEAD event-time 硬化),属于"框架修一次、所有事件族受益"的结构投资——且机械流的对手盘(被动基金/期权做市商合规约束)十年内只会变大不会消失。

(落选说明:crypto 微结构做市能力也是候选,但它跨过"提供流动性"物种边界,基础设施投入与 <$0.5M 资金不匹配;funding carry 以 taker 身份即可收割,归入能力①。)

---

## 5. 建议 backlog 条目(≤5,本文档不直接改 backlog;格式:模块 | 标题 | 正文 | 来源)

> 三关自查:均不在 done-and-rejected 已拒清单(§3 别名核对过);数据可得性逐条标注;容量均为 propshop 适配或明确标注卫星限权。

1. **strategy-research | crypto 永续 funding-rate carry + 现货-永续基差(cash-and-carry)** | 做多现货/做空永续收资金费率(或按 funding 符号横截面选择),crypto 是 catalog 里从业者密度最高而本仓 ledger 覆盖最低的方向。市场:crypto(OKX)。数据:**今天就有**——ccxt `fetchFundingRateHistory`(OKX,免费),现货日线已在管线。容量:天然 propshop 适配(大钱做不动小币 funding)。风险预注册:funding carry 是做空溢价型,危机(清算瀑布,见 Trabucco 访谈)变脸,按危机凸性纪律只当严格限权卫星,验收 OOS Sharpe ≥ 0.5 net(含 taker 费+滑点)。family 建议名 `crypto_funding_carry`。| 来源:FWM S4E8(Xza88ZbW80I)、S7E24(jtTl_QKxyq4)、S7E15(I4n3KX4zYPA)
2. **strategy-research | VIX 期限结构 vol-carry(contango 收割,严格限权卫星)** | strategy-research C9 条目里"vol-carry(做多期限结构溢价)未做,留作后续"的正式立项:VIX3M/VIX>1 时做空 VXX 类(或等效 SPVXSTR 复制),斜率反转即平——与已 PASS 的 vrp_term_structure(降险 overlay)是同数据不同方向的**收益腿**。市场:us.stock(ETP)。数据:VIX9D/VIX/VIX3M/VIX6M 已 committed(market_data/macro/),VXX/SVXY 走 load_bars 即得;2018-02-05 volmageddon 必须在样本内。做空溢价型→卫星限权 + 尾部实测硬门槛。family 建议名 `vol_carry_ts`。| 来源:quantminds JbYv9hDit84(Sepp)、FWM ZQguNE5KDd0(Israelov)、TTU vol 系列
3. **experiment | Rebalance timing luck:月频 family 的 tranche 化与时点方差定量** | Hoffstein 的 rebalance timing luck 对本仓是免费增量:所有月频 family(尤其唯一 confirmed 的 zz1000 微盘 sleeve)目前单一月末时点再平衡,把同一策略跑 K 个错开日期的 tranche 取均值,可无 alpha 假设地削减时点方差;先在 zz1000 sleeve 上定量"时点运气带宽"(不同再平衡日的 Sharpe 极差),若带宽 > 0.2 Sharpe 则 tranche 化进 book 工程。零新数据、不占 n_trials(工程消融非新信号)。| 来源:FWM DYKutUyD7eY
4. **strategy-research | CN 商品期货 carry sleeve 升级出 data-gated(fornax cn_futures 落地版)** | 既有"商品 carry sleeve(P2/data-gated)"条目的解锁执行票:fornax `cn_futures/continuous/*.parquet`(主力 8888/指数 9999,含 OI)已实测在库,近月-连续价差/展期收益横截面(做多 backwardation/做空 contango)可直接构造;CN 商品与股债低相关是真分散。市场:cn.futures(fornax 跑)。注意与股指 IF/IC 对冲腿(已有 P0)共用数据层但分立 family;family 建议名 `cn_commodity_carry`。| 来源:FWM S7E17(YXb4-YWTlhc)、S6E15(_OR8geLOnm8)、S7E29(IJSg-SrMj18)+ backlog 2026-07-08 核查注的明示邀请
5. **data | who_knows_what 采集管线:13F 聚类 + 量化机构招聘 JD 关键词监控** | insights.py tier 2 定义了 who_knows_what 但无采集实现;Jane Street 印度案证明"诉讼/招聘=这里有钱"信号真实可用。最小版:SEC EDGAR 13F(免费,PIT)按季拉取头部量化机构持仓变化聚类 + 主要机构 careers 页 JD 的数据源关键词(satellite/credit card/order flow)月度 diff,产出走 post_insight(origin=curated)进既有洞见存储,不建 alpha family。数据:EDGAR 免费可达(沙箱需 allowlist,fornax 可跑)。| 来源:`../patrick_boyle.md` §3.1、FWM B3EG2k6G29M(Angana Jacob)

---

*生成于 video scout 算法层蒸馏轮(2026-07-10)。富矿五频道均无转录(云 IP 限流),§1/§2.3 的频道级判断为标题+元数据层推断,转录通道恢复后优先回填:Li_L04RmdGg(CN quant equity)、I4n3KX4zYPA(crypto ugly edges)、KvQXeZ-DgHQ(passive flows)、trHgNoUGp40(trend+carry)、GiP_kNOJeXU(Two Sigma 特征工程)。*
