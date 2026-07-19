# 执行层蒸馏:成本 / 滑点 / 做市 / 微观结构(video scout 跨频道横切)

> 蒸馏日期 2026-07-10 · 视角:**执行层**(点差/冲击建模、订单类型与拆单、做市商对手方知识、
> 执行时机、小资金执行优劣势、A股 T+1/涨跌停执行)
> 输入:`research/video_scout/data/catalog.csv`(15 频道 4139 条)+ 已采转录
> (`data/transcripts/`,本轮真读 3 条:quantpy 做市访谈 7UY6Yg53R2Q 55.8k 字符、
> Kirilenko 延迟讲座 --a-3FvfxG0 38.4k、Quantopian 交易成本建模 2w48B3U87a8 37.7k)
> + 各频道调研文档(quantpy/quantinsti/patrick_boyle/kevin_davey/algovibes.md)
> 本仓对照基线:`src/quant/backtest/costs.py`、`backtest/slippage.py`、`core/cost_model.py`
> (cost_profile 三档)、`backtest/nautilus_engine.py`、`strategy/exits.py`、
> CLAUDE.md「资金规模约束」(成本模型是**不能**因资金小而放宽的两条之一)。

---

## 1. 相关视频清单(执行层视角,18 条)

| # | 频道 | 标题(video_id) | 为什么相关 |
|---|---|---|---|
| 1 | quantpy | A 20-Year Veteran Reveals the World of Options Market Making(7UY6Yg53R2Q,104k) | **本轮主矿**:20 年期权 MM 匿名访谈,对手方如何看我们的单子、点差如何定价风险、危机时报价行为——转录已真读,详见 §2.1 |
| 2 | quantopian | Modeling Transaction Costs for Algorithmic Strategies(2w48B3U87a8,5.9k) | 对冲基金从业者的 TCA 方法论全景:三类成本、Method A/B、五条黄金法则——正好是本仓 cost_model 的镜像,转录已真读,§2.3 |
| 3 | quantopian | "Latency in Automated Trading Systems" by Dr. Andrei Kirilenko(--a-3FvfxG0,2.2k) | Flash Crash 官方调查者讲交易平台延迟:延迟是随机变量、预测波动率——定义了我们**不该打**的仗,转录已真读,§2.2 |
| 4 | quantpy | Market Makers ‖ Payment for Order Flow Explained(LtniMCE9uTA,11k) | PFOF 机制 = 我们经 Alpaca 下的单在美股市场结构里被如何分类/定价(零售流分层) |
| 5 | quantpy | Understanding Market Makers ‖ Optiver Realized Volatility Kaggle(_2wa9ldwi5A,142k) | 做市商公开出题暴露其短窗 RV 预测特征口径,"对手在看什么"的最短路径样本(quantpy.md 已记) |
| 6 | chat_with_traders | Meet the Market Makers on the Other Side of Your Trade · Erik Swanson(PRdd_LW2fpQ,81k) | 标题即本任务问题域:MM 眼中的对手方流分类(informed vs benign) |
| 7 | chat_with_traders | The mechanics of a dark pool · Dan Aisen, IEX(dbw4wFtC9II,33k) | IEX 联合创始人讲暗池撮合与 speed bump——美股 lit/dark 路由格局 |
| 8 | chat_with_traders | Exposing the "cheats" on Wall St w/ Haim Bodek(vIXkEjTGynk,45k) | 订单类型套利(order type games)第一手:特殊单型如何决定队列位置 |
| 9 | chat_with_traders | The Technology Edge · Josh Greenwald (HFT market maker)(xkhLZXLb8mU,16k) | HFT MM 的技术栈边界——界定小资金在速度维度的不可竞争区 |
| 10 | chat_with_traders | Inside the black box and HFT w/ Rishi Narang(D6pjFHe_qhY,43k) | 《Inside the Black Box》作者,执行/alpha/风险的工业分层 |
| 11 | chat_with_traders | Good Execution: Making Strategies Come to Life w/ Andres Granger(3G0pOTGCLNY,3.2k) | 社区讨论专门讲"策略→成交"落差,即 implementation shortfall 实务 |
| 12 | janestreet | How to Build an Exchange(b1e4t2k2KJY,306k) | Jane Street 经典撮合引擎讲座:price-time priority、队列、风控 gateway——理解成交机制的底座 |
| 13 | janestreet | A Jane Street Trading Mock Interview(NT_I1MjckaU,481k) | 做市报价的教学级演示:如何为不确定性定宽度、adverse selection 直觉 |
| 14 | citadel_securities | How does technology drive success in the options market?(cjhL8tDHKJM,73k) | 期权 MM 的技术叙事(该频道多为品牌内容,执行干货以此条与 Rubner 市场结构短评 95xDOutfMQk 为最) |
| 15 | citadel_securities | The Rise of Retail: From SPYs to Alts(WnRI0jHQ9tg,933) | 零售流结构变化——PFOF 时代我们这类小单的市场地位 |
| 16 | flirting_with_models | Jeff Yan – High Frequency Crypto Market Making & Hyperliquid(HqCksxcX49w,13k)+ John Gu – Crypto MM & The Cold Start Problem(S1r6Jpdeomk)+ LightSpringFox – Crypto MM(17AIvA6R7JY) | crypto 做市三部曲:长尾交易所/新市场冷启动是**小资金反而有执行优势**的少数场景 |
| 17 | quantinsti | EPAT 市场微结构大课 3.6h(aoGbc2euL8I,4.4k)+ Order book dynamics in HFT(PL8aVde9c2w,10k)+ VWAP Explained: The Right Way to Buy 30,000 Shares(Ot0GY2JPkEM) | 教育级但系统的微结构/拆单大纲,quantinsti.md 已归档为 slippage.py 假设的背景校验材料 |
| 18 | kevin_davey | Algo Trading – Do Slippage & Commissions Even Matter?(Is6mcIyAXR4)+ Selecting Broker/Platform(DnKzcyz69-A) | 冠军期货交易者的零售端成本纪律:回测里成本假设错一档,walk-forward 全白做 |

另有背景补充:quantopian《Quant Radio: Minimizing Slippage at Market Open》(VpO0gDHi-c8)与
《Optimal Execution under Incomplete Information》(bG_uioqw3vs)、patrick_boyle《Order Types
Used by Traders and Investors》(qPbooOP19ac)、quantinsti《Slippage Explained (Latency & HFT)》
(wUtPEJGj9B4)。转录大多 pending,清单按元数据 + 各频道 .md 已有判断收录。

---

## 2. 转录与文档的具体情报(带出处)

### 2.1 quantpy 做市访谈 7UY6Yg53R2Q(55.8k 字符,全文已读)——对手方视角的八条

匿名 20 年期权做市商("John"),从 pit 手写 sheet 时代做到全自动报价。逐条摘录
(引文为转录原文,自动字幕,个别词有识别噪音):

1. **我们的方向性单子是 MM 的"最好朋友",不是猎物。**
   > "people making directional bets are usually your best friend … they're not playing
   > volatility they're playing direction … I sell you a call and I buy futures and
   > **I hope you win because then you're going to come back** and get out of the market
   > and I'm going to get edge back again."
   方向性风险 MM 一键对冲掉,赚的是两次过路费;真正"与 MM 对赌"的是交易波动率的人
   (straddle 买家)。**含义:我们日频方向性调仓属于 benign flow,预期成本≈点差+费用,
   不会被针对性 adverse selection——成本模型可以放心用"过路费"框架,不必加对抗性溢价。**

2. **"东西没有一个价格,有好几个价格。"** 新人最大的坑:
   > "things don't have one price, they have several prices … there's a bid and an ask and
   > if you want to buy it you can't necessarily buy the bid … **trading costs matter a lot**."
   从业者把"成交价 ≠ 决策价"当第一课。本仓 next-bar-open 成交 + fee_bps 面板已在框架上
   承认这一点,但见 §3 的时点偏差问题。

3. **点差 = 风险定价,不是固定摩擦。** 报价宽度是"上车欲望 vs 被碾压恐惧"的平衡:
   > "say the market's a buck at a buck ten … you can offer at 1.10 but you're behind other
   > people or you can offer a dollar five but maybe that's not enough edge for you to
   > compensate for your risk … appropriately charging for risk is the main idea."
   price-time priority 下 improve-or-join 的抉择,也是我们挂被动单时排队成功率的镜像。

4. **危机时点差不是"变宽",是"消失"。**
   > "I have seen markets where screens just went blank"(QE1 首次宣布、07-08)
   > "a certain market that's usually a dime wide and everyone's going to get 30 wide."
   > 以及只在极端时期出现的 **going unlit**(不亮报价、避免暴露自家 vol 面)。
   含义:执行成本的尾部不是 2×、是 3-30× 或不可成交。我们 cost_profile 的
   conservative 档是静态数字,接不住这种 regime 跳变(→ §3、§4 条目 5)。

5. **报价即信息泄露。** MM vend 3 万条报价,任何人都能反拟合其 vol 面:
   > "if anyone has any kind of even mediocre software they can look at those values and
   > fit a smile to them … if I feel confident in my values I don't want to give them to
   > other people for free."
   对我们:taker 没有此烦恼——**小资金不挂持续双边报价,反而没有被反推仓位/意图的面**。

6. **慢 = 被动挨打的具体机制**:标的动了、你的报价没跟上,"they tell you you're off on
   that **by trading it with you**"——一笔被 pick off 的 delta 亏损可以抹掉一天利润。
   这是速度战争的真实标价,也是我们不做被动持续报价的理由。

7. **风险按时间层次管理**:span 风险秒级重算;"different risks have different time frames"
   ——盘中可以慢慢来,**隔夜 gap 风险必须收盘前处理**("I want to cover this before I go
   home")。与本仓 `session_returns` 把隔夜跳空从日内策略里 mask 掉的设计同源。

8. **市场逐年变紧**:"markets get tighter every year, they will continue to get tighter"
   ;单产品 12-18 家 MM、无人份额过 25%。**含义:taker 成本长期是下行的结构趋势,
   小资金吃点差策略的成本假设可以按年重测(seed_cost_profiles 的存在价值)。**

### 2.2 Kirilenko《Latency in Automated Trading Systems》(--a-3FvfxG0,38.4k,已读)

CFTC Flash Crash 官方调查者、前 MIT 教授,用 Bovespa(CME 同代技术)真实内部数据:

- **平台延迟是随机变量**:RTT 呈"对数正态主体 + 幂律尾"(中位 ~1100μs,可到 8000μs);
  确认回来之前**无法撤单改单**——你在随机时长里裸露。
- **延迟先行预测波动率与 vol-of-vol**(统计显著):机制之一是撮合引擎重算队列耗时,
  价格要动之前队列先"卡"。HFT 以 ~100:1 的消息/成交比实时估延迟分布,甚至**故意发
  残缺消息 ping gateway、发深书单测撮合延迟**。
- 对我们的推论(反向使用):(a) 速度维度连"测量"都已军备化,<$0.5M 不入场;
  (b) **延迟尖峰 = 波动来临 = 点差最宽、queue 最乱的时刻**——止损单/市价单恰恰在
  这种时刻触发,实际滑点系统性高于均值假设。这给 `intraday_cost_bps` 的
  `slippage_floor_bps=2.0` 提供了一个从业者机制解释:floor 兜的就是"你成交的时刻
  不是平均时刻"。

### 2.3 Quantopian《Modeling Transaction Costs for Algorithmic Strategies》(2w48B3U87a8,37.7k,已读)

对冲基金从业者(日内股票基金)讲 TCA 建模,几乎是 `cost_model.py` 的从业者对照本:

- **三类成本**:explicit(佣金/费,事前已知)+ benchmark slippage(决策价→实际成交均价)
  + **opportunity cost(限价单没成交的机会成本)**——第三类本仓完全没有表达(见 §3)。
- **三层算法栈**:investment algo(parent order)→ execution algo(拆 child orders)→
  smart order router(跨 40+ 暗池/交易所碎片成交)。我们只有第一层;Nautilus 撮合是
  对第二三层的近似替身。
- **Method A vs Method B**:A = 方程法(baseline price ± f(spread) ± f(size),引
  Almgren et al. 2005, Risk Magazine);B = 逐 child order 模拟成交(只有自研执行算法
  的机构才做得起)。**本仓 VectorEngine + realistic_cost_bps ≡ Method A,
  NautilusEngine ≡ 轻量 Method B——双闸架构与业界分层完全同构。**
- **量化红线(直接可抄的纪律)**:回避"纸面单笔盈利 < 2× 点差"的策略、回避快速
  alpha decay、假设**至少 1 分钟**才能完成成交、"**backtest at full scale**——按你想
  长到的规模回测,别做出一个只在 $500k 下赚钱的产品"(原话恰好点名了我们的资金档,
  但我们是 propshop,$500k 就是终局规模——这条对我们反而是**利好**:别人的容量
  天花板是我们的舒适区)。
- **explicit cost 的魔鬼细节**:cost-plus 结构 ~$0.0024-0.0026/股/边;零售 all-in ~1c/股;
  **IB 每单 $1 最低票费、券商月度最低佣金($3k/月量级)会"直接把小资金的 P&L 压碎"**。
  → 映射到 A股微盘 sleeve:每单最低佣金(典型 5 元)对 100 股/手的小额单是 10-50bps
  级别的隐藏费用,本仓 cost_model 目前无此项(§3 гap 1,§4 条目 1)。
- **对 Quantopian 默认滑点模型的批评**(同样打在我们模型上):固定点差模型忽略
  **时段变化("spreads in the morning are very different from spreads in the afternoon")**
  与个股差异;volume-share 模型对小单给出零成本(漏点差)、对大单超线性(文献是
  凹函数/sqrt)。本仓 costs.py 恰好把这两个错都修了(CS 逐日逐票点差 + sqrt 冲击),
  但"时段"维度我们停在日频,开盘成交=最宽点差时段的问题仍在(§3 gap 2)。

### 2.4 频道调研文档中已归档的执行情报(出处 = 各 .md)

- `quantinsti.md`:微结构/执行 20 条(order book dynamics、VWAP/TWAP、latency war、
  3.6h EPAT 微结构大课)定档"教育级背景材料,可作 slippage.py 假设的对照大纲,无需开票"。
- `patrick_boyle.md`:市场结构/机制事件桶(Jane Street India、LME 镍撤单、负油价)是
  该频道最高价值桶——执行层教训:**交易所规则本身(撤单、限价、交割)是尾部风险源**,
  与 A股涨跌停同类,属 MarketStructure 层要因果内建的东西。
- `kevin_davey.md`:`confirmed = research AND execution` 双闸与其方法论对表;其
  slippage/broker 短片群是零售端"成本假设错一档、walk-forward 全白做"的纪律来源。
- `algovibes.md`:交易所 API/实盘 bot 51 条定档 execution(tier 2),增量只在部署运维;
  本仓 okx/ccxt + freqtrade 式 exits 已覆盖大半。
- `quantpy.md`:aggressor 分类(tick/quote rule)算法公开、瓶颈纯在数据;crypto 期权
  (Deribit 免费链)是"期权订单流"线的免付费试验场——执行工具箱与数据轴的交点。

---

## 3. 本仓成本/执行模型 vs 从业者说法对照

**总评:框架方向全对,三档结构成立;缺口集中在四个"从业者天天见、模型里没有"的项。**

| 维度 | 本仓现状 | 从业者说法 | 判定 |
|---|---|---|---|
| 成本分解 | `cost_model.py`:fee + spread + impact,三档(aggressive/central/conservative),committed 可重测,gate on conservative | Quantopian 讲座同款三分法(explicit/slippage/impact);Davey:成本假设是回测生死线 | **一致,结构无需动** |
| 点差估计 | Corwin-Schultz 逐日逐票,mega-cap 高估已知(docstring 自认),`spread_bps=` 可覆写 | "spreads vary dramatically by stock and by time of day";小单成本≈点差 | 截面维度已达标;**时段维度缺失**(见下) |
| 冲击 | sqrt 律 @ $100k/$1M/$10M clip 三档 | Almgren 2005 同源;"for small orders impact ≈ 0 is reasonable" | 一致;central/conservative 的 clip 是机构档,对 <$0.5M 是**故意偏悲观的上界**——与"capacity 只报不淘汰"纪律自洽,保留 |
| 双引擎 | VectorEngine(统计)AND Nautilus(执行,prob_slippage/commission_bps 可对齐成本基准) | Method A(方程)vs Method B(child-order 模拟)的分工 | **与业界分层同构**,这是本仓真资产 |
| **gap 1:每单最低费用** | fee_bps 全是比例费;cn.stock fee=5bps 假设无最低佣金 | IB $1/单、月度最低 $3k"压碎小资金";A股每单最低佣金 ~5 元 | **缺**。微盘 sleeve 单票 notional 小(100 股 × 低价股 ≈ 千元级),5 元最低佣金 = 10-50bps/边,比 stamp 还大;`lot_allocate` 解决了手数粒度,没解决**费用粒度** |
| **gap 2:成交时点 = 最宽点差时段** | VectorEngine/exits 均 next-bar-open 成交 | 开盘点差显著宽于午后(Quantopian);延迟尖峰=波动=点差最宽时刻(Kirilenko);Quant Radio 有专集"Minimizing Slippage at Market Open" | **缺敏感性**。日频策略天然可选 MOC/收盘价成交(竞价撮合零点差),回测却按最贵时段假设/成交——方向上我们把成本**记高了**,但也把可实现的"时机 alpha"藏没了 |
| **gap 3:危机成本 regime** | CS 随 H/L 变宽(部分自适应);cost_profile 三档静态 | "usually a dime wide → 30 wide"、screens blank、going unlit(MM 访谈);spread 是风险定价 | **缺压力档联动**。conservative 是"差的名字+大 clip",不是"2020-03 的同一个名字";macro 层已有结论"宏观状态是波动律"——cost × macro_risk_state 是现成的联法 |
| **gap 4:限价单机会成本** | `ExitPolicy/simulate_exits` 全部假设必成交(entry 下根开盘、stop/roi 盘内);无限价挂单不成交路径 | 三类成本之三;"forecast the cost of NOT executing" | **缺**,但目前策略群全是市价/下根开盘逻辑,伤害有限;若做 maker 侧省费(crypto)就必须补 |
| 对手方定性 | (无显式假设) | 方向性 taker 流是 MM 的"好朋友",不会被针对;PFOF 下零售小单常获价格改善 | **利好确认**:小资金 taker 的有效点差 ≤ 报价点差,aggressive 档(0.5bps)对我们不是幻想,是可实现下限 |
| A股执行 | MarketStructure(T+1/±涨跌停/无做空)因果内建;trade_mode 闸;lot_allocate 整手 | 涨跌停封板=流动性归零(Boyle 的 LME/规则事件同类);T+1 掐掉日内纠错 | 结构约束已内建、领先于所有视频教学内容;剩余缺口就是 gap 1 的最低佣金 |

**一句话:cost_profile 三档"够用但不完备"——比例项(fee/spread/impact)业界对表全过,
缺的全是非比例项与条件项:每单最低费、时段、regime、不成交。四个缺口里对 propshop
真金白银影响最大的是 gap 1(A股微盘每单最低佣金),因为它专门惩罚"小资金 + 宽分散 +
低价股"这个我们主动选择的角落。**

---

## 4. 建议 backlog 条目(≤5,**未写入 backlog,待路由**)

> 按纪律本轮不改 `research/backlog/**`;下列条目格式对齐各模块文件,由后续 doc-knowledge
> 轮或认领者用 `append_backlog_entry` 落地。验收标准沿用全仓约定(涉及策略的:OOS Sharpe ≥ 0.5 net)。

1. **模块** `deployment` | **标题** 每单最低费用进成本模型(A股 5 元/单、IB $1/单、月度最低佣金)
   **正文**:`CostScenario` 只有比例 bps;微盘 sleeve 经 `lot_allocate` 后单票单笔 notional
   为千元级,5 元最低佣金 = 10-50bps/边,系统性低估微盘换仓成本。加 `min_fee`(按币种)
   字段并在 `resolve_fee_bps`/`lot_allocate` 层按单笔 notional 取 max(bps, min_fee);
   `seed_cost_profiles.py` 补测。验收:zz1000 微盘 paper_track 的 assumed vs realized
   费用差收敛。**来源**:Quantopian 2w48B3U87a8(ticket charges/monthly minimums 压碎
   小资金)× 本仓 `core/cost_model.py` 对照。
2. **模块** `deployment` | **标题** 实测 TCA 闭环:每笔 fill 记三价(决策价/到达中间价/成交价)回填 cost_profiles
   **正文**:cost_model docstring 已留伏笔("realized live cost can be diffed against the
   assumed band")但 paper_track 只对账持仓漂移,不逐笔记 slippage。PaperTrack/LiveEngine
   fill 事件带上 decision/arrival/fill 三价,按 market×scenario 聚合出 realized 半点差与
   冲击,直接生成 cost_profiles.csv 的下一次测量。这是小资金唯一免费的执行研究数据源。
   **来源**:MM 访谈 7UY6Yg53R2Q("we missed it, now we figure out why we missed it")+
   Quantopian 五条黄金法则之"revisit assumptions"。
3. **模块** `experiment` | **标题** 成交时点敏感性:next-open vs MOC/close 双跑 + 单笔毛利 ≥ 2× 点差预检
   **正文**:日频回测目前唯一成交时点是次日开盘=全日点差最宽时段;给 run_experiment/
   VectorEngine 加 close-fill(MOC 竞价近似,点差≈0 但有冲击)变体,报表并列两条净值;
   同时在 summary 里加"平均单笔毛利 / round_trip_bps"比值,<2 直接 WARN(从业者红线)。
   **来源**:Quantopian 2w48B3U87a8(时段点差差异 + 2× spread 红线)、Quant Radio
   VpO0gDHi-c8(开盘滑点专集)。
4. **模块** `risk` | **标题** 危机成本压力档:cost × macro_risk_state 联动重估 promoted book
   **正文**:MM 危机行为 = 点差 3-30× 或撤光报价(going unlit),静态 conservative 档
   接不住;用已有 `macro_risk_state`(严格因果)做点差乘数(平静 1×/警戒 3×/危机 10×,
   参数事前定死不调参),对 promoted book 出"危机成本下净值还活着吗"的一页压力报表。
   不是新闸门,是报表——与"capacity 只报不淘汰"同精神。**来源**:MM 访谈 7UY6Yg53R2Q
   (dime→30c、screens blank)+ `research/macro_indicators.md`(宏观状态是波动律)。
5. **模块** `strategy-research` | **标题** crypto maker/taker 执行政策(post-only 省 8-10bps/边)——data-gated on fill 模拟
   **正文**:cost_profiles crypto 档 taker 10bps vs maker/VIP 2bps,round-trip 差 16-20bps,
   大于我们多数 crypto 信号的单笔毛利;但 maker 挂单引入排队/不成交(gap 4),必须先在
   NautilusEngine 或 exits 层有 limit-order 不成交路径才能诚实评估。先建 fill 模拟能力,
   再谈省费。**来源**:flirting_with_models crypto MM 三访谈(Jeff Yan/John Gu/
   LightSpringFox,做市方视角的队列成交率先验)+ 本仓 cost_profiles.csv crypto 档。

---

## 5. 十年框架:执行层最该投的两个结构性能力

先立边界(三份转录共同指向):**速度不是我们的仗**。Kirilenko 展示了延迟测量本身已被
HFT 军备化(ping gateway、100:1 消息比);MM 访谈展示了慢半拍在报价侧的代价(被 pick off)
——所以持续双边报价、日内抢队列,十年内都不属于 <$0.5M propshop。同时两个结构性顺风
属于我们:市场逐年变紧(taker 成本长期下行),且我们的方向性小单是 MM 眼中的 benign flow
(有效点差 ≤ 报价点差)。在这个边界内,值得投十年的是两个与任何单一 alpha 无关、
family 死光了也还在的能力:

**能力一:自有成交的测量闭环(realized TCA)。**
从业者的执行知识全部来自"看自己的成交"——MM 复盘每笔 miss,基金逐笔算 benchmark
slippage。我们买不起执行研究,但自己的每笔 fill 免费:决策价/到达价/成交价三点记录 →
realized 半点差与冲击 → 回填 cost_profiles 的下一次测量 → assumed band 与 realized 的
偏差本身成为告警信号。它把成本模型从"文献先验 + 一次性测量"升级为"自校准仪表",
且资金越小、单子越干净,测量噪音越低——这是小资金少有的规模优势。落点:§4 条目 2
(+条目 1 的最低费字段让测量口径完整)。

**能力二:执行时机与单型的政策层(when & what type,不是 how fast)。**
执行的可控变量里,速度我们放弃,剩下两个恰好日频策略全能吃:**时机**(开盘 vs 收盘
竞价 vs 盘中;竞价撮合是零点差成交,而我们的回测/实盘默认停在点差最宽的开盘)与
**单型**(taker vs post-only maker,crypto 一进一出差 16-20bps;限价+超时的机会成本
要能被模拟)。把这层做成 Strategy 与 Broker 之间的一等公民 seam(执行政策:成交时点、
单型、超时回退),回测端由 NautilusEngine 承接 fill 真实性,实盘端由能力一测量验证。
省下的每一个 bp 是**确定性的**——在 282 判决、绝大多数 alpha 线阵亡的现实下,执行层
的确定性 bp 是全仓少数"必然复利"的投入。落点:§4 条目 3、5。

两个能力互为犄角:政策层提出"换个时点/单型能省 X bps"的假设,测量闭环用自有成交
验证或证伪——执行层自己也长出一个小型 research AND execution 双闸。

---

*生成于 execution-layer 蒸馏轮(2026-07-10)。转录真读 3 条(7UY6Yg53R2Q / --a-3FvfxG0 /
2w48B3U87a8,前者与末者为本轮补采,已放 `data/transcripts/`,按 README 纪律不入 git);
其余视频为元数据 + 频道 .md 既有判断。backlog 条目仅为建议(§4),未写入任何 backlog 文件。*
