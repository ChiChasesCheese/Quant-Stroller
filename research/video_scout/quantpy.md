# 频道调研:QuantPy

> 调研日期 2026-07-10 · 数据:`research/video_scout/data/quantpy.json`(全量 92 条视频元数据)
> 分析框架:`src/quant/scout/insights.py` 六档 tier(data_axis / capacity_niche / structure_window /
> who_knows_what / execution / formula_space)+ CLAUDE.md「资金规模约束」(propshop <$0.5M)。
>
> **转录状态:0/6 成功。** 计划转录 6 条(OF230bS6yo8 / Hrs9CWb92_g / ZrXM0KizUsM /
> b7gP1UW8zzE / gPPyJZnFNHg / aazoO0Db-MI),第一条即遇 `ScoutNetworkError`
> (YouTube 封禁云端 IP,youtube-transcript-api RequestBlocked),按规则立即停止转录。
> 因此本文「精选深读」一节为 **标题 + 系列结构 + 领域公开常识的推断**,已逐条标注,
> 未引用任何未经证实的视频内文细节。后续若在非云 IP 环境重试,优先补这 6 条转录。

## 1. 频道概览

QuantPy(频道 ID `UClT4BTqePQDxFHsnrSWQ8Wg`)是一位澳洲背景的量化从业者做的
**衍生品定价 + Python 实现向教学频道**:92 条视频,主体是期权定价(BS/二叉树/Heston)、
蒙特卡洛方法、随机微积分、组合与风险度量的"公式推导 + notebook 逐行实现"。头部流量
是职业科普(What is a Quant 59.3 万、How Financial Firms Actually Make Money 40.5 万),
硬核内容多在 1–4 万观看。近期(与 ThetaData 合作后)转向 **期权逐笔数据 / 日内波动率面 /
订单流方向推断** 这条数据轴,这是频道对我们唯一有 tier-1 价值的部分——其余绝大多数
内容落在「公式空间/教学」档。

## 2. 内容类别盘点(全量 92 条)

| 类别 | 数量 | 代表视频(观看数) | 对我们的价值 tier |
|---|---|---|---|
| 期权数据/波动率面/订单流(ThetaData 时代) | 5 | Real-Time Streaming of Every Option Trade (26k)、Inferring the Aggressor using Options Data (14k)、Can You Compare Intraday Volatility Surfaces? (19k) | **tier 1 data_axis**(唯一高价值簇) |
| 波动率/价差交易策略 | 6 | Trading stock volatility with the OU process (37k)、Optiver Realized Vol Kaggle (142k)、Spread Trading Nasdaq vs S&P500 (5.3k) | tier 2/3(OU-vol 与 VRP 线重叠;Kaggle 属 who_knows_what) |
| 研究方法论/回测诚实性 | 3 | Why Most Trading Strategies are Fake (53k)、Is your Sharpe Ratio Lying to you? (10k) | tier 3(我们的 DSR/PBO/purged-CV 闸门已是超集) |
| 天气/温度衍生品(OU + Fourier 去季节) | 7 | Detrending and deseasonalizing with Fourier (30k)、Risk Neutral Pricing of Weather Derivatives (8.7k) | tier 2 capacity_niche(冷门品种,但执行通道存疑) |
| 金融 ML/数据结构 | 2 | Standard Price and Volume Bars (24k,López de Prado tick/volume/dollar bars) | tier 3(需逐笔数据才有意义) |
| 期权定价基础(BS/二叉树/Greeks/IV 反解) | 10 | Binomial Option Pricing Model (39k)、BS Implementation in Python (36k) | tier 3 formula_space(教学) |
| 蒙特卡洛定价与方差缩减 | 10 | MC Simulation for Option Pricing (60k)、Antithetic/Control Variates、Importance Sampling、Sobol | tier 3(定价工具箱,非 alpha) |
| 随机微积分/GBM | 5 | Understanding GBM using Itô (118k)、Brownian Motion for Quants (107k) | tier 3(教学) |
| 随机波动率/Heston | 3 | Heston Calibration in the "Real" World – SPX options (38k) | tier 3(校准流程可参考,非 alpha) |
| 组合理论/风险度量(MPT/有效前沿/CAPM/VaR/CVaR) | 13 | MPT Explained (101k)、MC Simulation of a Stock Portfolio (208k)、VaR Explained (51k) | tier 3(我们的 F1-F5 风险层已是超集) |
| Python 基础/零售投资 | 8 | pandas datareader (92k)、DCA Backtesting (8.7k)、Buffett Value Investing scraping (11k) | 无 |
| 基础设施/工程(Raspberry Pi SLURM 集群、mpi4py、OpenAI 自动化) | 4 | Raspberry Pi Cluster (29k) | 无(我们有 fornax) |
| 行业/职业/访谈/频道事务 | 9 | What is a Quant (593k)、How Financial Firms Make Money (405k)、Options MM veteran 访谈 (104k)、PFOF (11k) | tier 2 who_knows_what(仅两条访谈) |
| Options for Beginners 系列 + 澳洲期权 | 7 | p.1–p.8 中 7 条独立计数外的入门 + How to Trade Australian Options (31k) | 无 |

(计数覆盖全部 92 条:5+6+3+7+2+10+10+5+3+13+8+4+9+7 = 92。)

## 3. 精选视频深读(转录未得,基于标题/系列结构推断,已标注)

以下 6 条是按「对我们最有用」选出的转录目标。转录全部失败,故每条给出:该标题
指向的公开已知方法、值得核实的细节(留待补转录)、与本仓能力对照。**凡未标
「已核实」的方法细节均为推断,不得直接当实现依据。**

### 3.1 Inferring the Aggressor using Options Data(OF230bS6yo8,14k)
- **推断论点**:对期权逐笔成交做主动方(aggressor)分类——经典做法是 quote rule
  (成交价贴近 ask ⇒ 买方主动)/tick rule(Lee-Ready 变体),从而把逐笔流聚合成
  有方向的期权订单流(净 delta 需求、净 vega 需求),这是 GEX/dealer-positioning
  类信号的原料。
- **待核实细节**:用的是 ThetaData 哪个端点(逐笔 trades + NBBO quotes?)、分类规则
  的具体阈值、聚合窗口。
- **本仓对照**:我们**完全没有**期权逐笔/报价数据(macro 层只有 VIX 族指数与 DVOL);
  分类算法本身是公开的、实现成本低——瓶颈 100% 在数据轴。这是本频道对我们最有
  信息量的一条线:它演示了 **零售价位订阅(ThetaData)就能拿到全市场期权逐笔流**,
  即 data.md「期权/波动率数据层」条目"还缺(gated):逐行权价 IV 历史"之外的另一档
  更细数据(逐笔)其实也是可付费可达的。
- **价值档**:data_axis(tier 1)+ execution(分类算法属微结构工具)。

### 3.2 Real-Time Streaming of Every Option Trade(Hrs9CWb92_g,26k)
- **推断论点**:用 ThetaData 的 websocket/流式端点订阅全美期权逐笔成交,Python 端
  实时消费。属"数据可得性演示"而非策略。
- **待核实细节**:订阅档位价格、历史回填深度、消息 schema。
- **本仓对照**:我们的实时层只有 ccxt/alpaca 行情;期权流完全空白。对 <$0.5M propshop,
  期权卖方/事件对冲类策略是否值得开数据线,取决于 ThetaData 订阅价 vs EODHD 升档
  ($99.99 All-In-One 无期权逐笔)的对比——这条待办应挂进 data.md(见 §4)。
- **价值档**:data_axis(tier 1)。

### 3.3 Historical vs Implied Volatility with 10yrs Options Data(ZrXM0KizUsM,23k)
- **推断论点**:用 10 年期权历史对比 IV 与后验已实现波动率——即 **VRP(波动率风险
  溢价)** 的直接测量,大概率展示 IV 系统性高于 RV 的长期溢价。
- **本仓对照**:**这条线我们已经做完并有判决**——`vrp` family(`research/vrp_timing_e2e.py`、
  `vrp_term_structure_e2e.py`、`vrp_multihorizon_realvol_e2e.py`、ledger `e2e_vrp_*`;
  `research/vrp_new_data.md` 结论:VRP>0 与 contango 过滤器作为 standalone 全 REJECT,
  期限结构是"快崩盘 tell"仅作 sizing/de-risk 用)。视频的增量仅在于**用真实逐行权价 IV
  面而非 VIX 指数代理**——那正是 data.md 已登记的 gated 缺口。**不要为此开新 family**
  (会虚增记分板);有了期权面数据后在 vrp family 内续跑即可。
- **价值档**:formula_space(方法已知)+ data_axis(逐行权价 IV 历史是真缺口)。

### 3.4 Can You Compare Intraday Volatility Surfaces?(b7gP1UW8zzE,19k)
- **推断论点**:日内多时点重建 IV 面并做面间比较(参数化如 SVI 或插值后比较),
  用于观察事件前后 skew/term 的日内迁移。
- **本仓对照**:无期权面数据 ⇒ 无法复现;且日内期权面研究对我们资金档的可交易
  策略(大概率是 0DTE/事件类)执行要求高。属"数据到位后再评估"的第二优先级。
- **价值档**:data_axis(tier 1,但优先级次于 3.1/3.3 的日频面)。

### 3.5 Trading stock volatility with the Ornstein-Uhlenbeck process(gPPyJZnFNHg,37k)
- **推断论点**:把(已实现或隐含)波动率建模为 OU 均值回归过程,估计 θ/μ/σ,
  在 z-score 偏离时做多/做空波动率(现实载体一般是 VIX 期货/期权或跨式)。
- **本仓对照**:数据侧我们**现成**(VIX/VIX9D/VIX3M/VIX6M/VVIX committed 2006→今,
  SPX 可算 RV);但"vol 均值回归择时"与已判决的 vrp family 是同一研究方向的换皮
  (IV−RV 价差本身就是均值回归标的),按 CONTEXT.md「一个方向一个 family 名」应
  并入 vrp 续跑而非新开。预期:公式空间,大概率复现 REJECT,但成本极低(数据全有),
  可作为 vrp family 的一个 OU-signal 变体一次性补测。
- **价值档**:formula_space(tier 3,可低成本补测)。

### 3.6 Is your Sharpe Ratio Lying to you? Use this instead(aazoO0Db-MI,10k)
- **推断论点**:标题指向 Probabilistic/Deflated Sharpe Ratio(Bailey & López de Prado)
  或 Sortino/尾部修正——即"样本 Sharpe 受非正态与多重测试灌水"。
- **本仓对照**:**已是超集**——`run_experiment` 闸门本就以 DSR(带诚实 n_trials)+
  purged-CV + PBO 为核心,2026-07-08 因子库战役 282 判决即此方法论的大规模实战。
  该视频(连同 Why Most Trading Strategies are Fake)对我们没有增量,但可作为
  向外解释我们闸门体系时的科普引用。
- **价值档**:formula_space(tier 3,已覆盖)。

## 4. 对本仓的可用点(按六档归类)

### tier 1 · data_axis(本频道唯一的真金)
- **ThetaData 作为期权数据 vendor 候选** — data.md「期权/波动率数据层」条目的
  "还缺(gated)①逐行权价 IV 历史"已列 Polygon/ORATS/CBOE DataShop/OptionMetrics;
  QuantPy 的 ThetaData 系列(3.1/3.2/3.4)证明该 vendor 以零售订阅价即提供
  **US 期权逐笔成交 + 报价 + 历史链**,应加入该条目的候选清单一并比价
  (注意新 vendor 默认走 `OpenBBSource` 薄 adapter 的 2026-07-09 架构裁定——OpenBB
  是否有 ThetaData provider 需核实)。→ **进 `research/backlog/data.md`**。
- **期权订单流 aggressor 因子(dealer positioning / 净 vega 流)** — 算法公开
  (quote rule/Lee-Ready),瓶颈纯在数据;数据落地前不可开 experiment。
  → 数据依赖进 `data.md`,策略构想一行进 `research/backlog/strategy-research.md`
  (标注 data-gated,验收标准照例 OOS Sharpe ≥ 0.5 net)。

### tier 1 · capacity_niche
- **天气/温度衍生品(7 条系列)** — 冷门品种、学界大钱少碰,方法链完整
  (NOAA 温度数据免费 + Fourier 去季节 + 修正 OU + 蒙特卡洛定价)。但对 <$0.5M
  propshop,CME HDD/CDD 期货流动性稀薄、无零售友好通道,**执行可达性存疑**,
  不建议排队;仅在出现可交易通道时重估。→ 一行存 `research/backlog/archive.md`。

### tier 1 · structure_window
- 无。该频道不追踪规则变更/新品种窗口。

### tier 2 · who_knows_what
- **Optiver Realized Volatility Kaggle challenge(142k)** — 做市商公开出题暴露了
  其特征工程口径(order book 快照→短窗 RV 预测);赛题数据与获胜方案 kernel 公开,
  是"做市商在看什么"的最短路径样本。若日后开 intraday alpha(Phase 3 TODO),
  该赛题的特征清单值得先读。
- **两条访谈(20 年期权 MM 老兵 104k;PFOF 机制 11k)** — MM 行为先验/零售单
  执行结构,背景知识,无直接行动项。

### tier 2 · execution
- **aggressor 分类(tick/quote rule)可先在 crypto 落地** — ccxt 逐笔 trades 自带
  side 字段,Deribit 期权链公共 API 免费(data.md 已登记 `DeribitOptionChain`
  适配器待办)。若想低成本预演"期权订单流"整条线,**crypto 期权是免付费试验场**,
  优先级高于付费 US 期权数据。→ 与 data.md 既有 Deribit 条目合并,不新开。

### tier 3 · formula_space(存档)
- **OU vol 均值回归变体** — 唯一"数据已全、可直接跑"的候选:并入 **vrp family**
  (us.stock / 宏观 overlay;数据 VIX 族 + SPX 全部 committed,零新增依赖),
  作为一次性补测变体,预期 REJECT 但把这条公开思路正式记入 ledger。
  **不要新开 family 名。**
- NQ/SPX 利率条件价差(BMr4VfpmeVc):QQQ/SPY/UST 系列数据已有,但"利率上行期
  做 NQ-SPX 价差"是单变量条件化的弱公式,282 判决先验下不值得占 n_trials 预算;存档。

**可直接开 experiment 的候选(汇总)**:仅 1 个——vrp family 补 OU-signal 变体
(市场 us.stock,数据已有)。其余全部 data-gated 或不值得。

**缺数据/缺特性 → backlog 归属(汇总)**:
1. ThetaData vendor 评估并入「期权/波动率数据层」条目 → `research/backlog/data.md`
2. 期权 aggressor 订单流因子(data-gated 构想)→ `research/backlog/strategy-research.md`
3. crypto 期权链免费预演路径 → 并入 data.md 既有 `DeribitOptionChain` 待办
4. 天气衍生品 → `research/backlog/archive.md`(执行通道缺失,一行存档)

## 5. 不值得追的(formula_space 存档档,一句话理由)

- **期权定价教学簇(BS/二叉树/Greeks/IV 反解,10 条)**:教科书内容,定价 ≠ alpha。
- **蒙特卡洛与方差缩减簇(10 条)**:我们不做定价业务,MC 精度工程无用武之地。
- **随机微积分/GBM 簇(5 条)+ Heston 簇(3 条)**:理论教学;Heston 校准是卖方技能。
- **组合理论/VaR 簇(13 条)**:MPT/有效前沿/VaR 均为 1990s 公开方法,本仓 F1-F5
  风险层 + ERC/逆波动率已是工程化超集。
- **回测方法论簇(3 条)**:结论正确但我们的 DSR/PBO/purged-CV 闸门已是其严格超集。
- **Python 基础/零售投资簇(8 条)、Pi 集群/自动化簇(4 条)、入门系列(7 条)、
  职业科普(9 条中除两条访谈外)**:受众不是我们。
- **金融 ML 数据结构(2 条)**:volume/dollar bars 需逐笔数据,且属 López de Prado
  原著的转述——真要做时读原著,不读视频。

---
*生成于 video scout 轮;转录被 YouTube IP 封禁全部未得(详见文首),深读一节全部为
标题级推断,补转录后应回填核实。*
