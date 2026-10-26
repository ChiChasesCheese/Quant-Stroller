# 策略思路库(随研究增长)

每个跑过的策略思路一篇讲解:背后的知识点、直觉、以及实测结果。随研究增长。

当前全局战况一眼看清(confirmed / 待验 / 证伪):

![research-status-map](../diagrams/research-status-map.drawio)

## 为什么有这个章节?

研究一个新策略,真正有价值的不只是"赚没赚钱",而是**理解它背后的那个金融现象**:为什么这个规律可能存在?谁在另一边亏钱?它什么时候失效?

所以本仓库的纪律是:**用到一个新思路 = 给它写一篇这里的讲解页。** 这样:
- 不懂金融的你,能从这里学到每个想法背后的知识点;
- 未来的 agent 能查到"这个方向之前怎么想、试出什么结果",不重复劳动;
- 整个文档库就成了一本**越长越厚的量化思路百科**。

## 每篇讲解长什么样?

统一模板见 [_template](_template.md)。核心是回答:这是什么(一句话)→ 背后的知识点(从零讲)→ 为什么可能有效(谁在另一边亏)→ 怎么变成信号 → 有什么坑 → **我们实测的结果**。

## 已有的思路讲解

| 思路 | 一句话 | 我们的结论 |
|---|---|---|
| [**多资产组合 book**](multi-asset-book.md) | 把多条不相关的弱因子+趋势按风险拼成一个 book | ⭐ **本项目最强结果**:样本外夏普 ~1.0、危机稳健;DSR 0.85 未认证(待新证据) |
| [**跨资产因子组合**](crossasset-factor-sleeve.md) | 把美股/A股/外汇/加密的同类因子按风险拼成一条 sleeve | **上面那条 book 的对照组**:跨资产分散是真的(相关 0.09–0.14、分散比 3.36 vs 同池 1.07),但**没有趋势腿**就只有 0.44、DSR 0.49 全 REJECT — 分散放大食材,不能无中生有 |
| [Betting Against Beta(押注低 Beta)](betting-against-beta.md) | 买"稳"的、卖"浪"的 | 干净 REJECT:旧 −0.356 测的是美元中性账本(实现 beta −0.54);正宗 F-P 腿加杠杆后 OOS +0.338(qs-5cu),再修残差 beta(qs-a0ek)后 **0.317**、DSR p 0.0675 @69;美元 + beta 双中性只剩 −0.06%/年 |
| [残差动量(特质动量)](residual-momentum.md) | 剔除大盘后自己涨的 | 裹糖衣的 beta,DSR 不显著 |
| [跨资产时序动量(趋势跟踪)](cross-asset-trend.md) | 涨的继续涨、跌的继续跌,十一个市场等风险 | 48 年 OOS 毛 0.61;按腿 carry + DTB3/股息补全后按实测 280 bar/年年化(qs-5sph,podY #742)净 **0.571**、DSR p **0.9606** → **研究闸 PASS,NOT confirmed**(未跑执行闸);2× 成本 p 0.912 FAIL;2006–16 ≈ 0.09、2010s ≈ 0 —— 家族因衰减退役,不作独立 sleeve 进 dry-run |
| [52 周高点](high52w.md) | 买接近年内高点的 | 动量换皮,不胜普通动量;beta 中性重跑(qs-5cu)OOS **+0.302**,真实但太弱,DSR p 0.069 @62 → REJECT |
| [zz1000 期指对冲](zz1000-index-futures-hedge.md) | 微盘 sleeve + 做空股指期货 = 市场中性 | 对冲修好构建但信号量级不够;PBO 0.87–0.91 近纯运气,NOT CONFIRMED。后续:podS 最低佣金不交易带 REJECT(family 累计 n_trials 14);[podR](cn-index-futures-basis.md) 给对冲定价 —— 做空 IM 每年约付 9.7% 基差 |
| [CN 预测 ST 排除过滤](cn-predicted-st-filter.md) | 用三季报 + 1 月业绩预告算出谁会被戴 *ST,2/1–4/30 从 zz1000 sleeve 里剔掉 | REJECT(n_trials 11):ΔSR **−0.0001**,CI ±0.006,差值跟踪误差 0.16%/年。sleeve 几乎不持有预测名(OOS 期间只删 4 只);预测器在 zz1000 上 precision 0.45 < 0.5。被预测名到 4/30 相对 −8.2%(t −1.74),但 OOS 只覆盖新规时期 |
| [CN 股指期货基差 roll-down](cn-index-futures-basis.md) | 不买中证500/1000 一篮子股票,改买 IC/IM 期货 + 现金,赚被迫做空的中性产品付出的贴水 | ⭐ **CONFIRMED —— 仅限可部署书**(IC 整手 + 510500 剩余,CNY 3.5M;qs-2ytu.4):研究闸 PASS(#734,n_trials 2)IC 超额 Sharpe **1.367**(+8.1%/年,5 折全正,2× 成本 1.355,2023+ 仍 +1.04,DSR p 0.997);执行闸 #741 E1 −132 / E2 −94 bps/年 PASS。纯期货书**不** confirmed(#736 裁窗后 E2 −224.7 > 200,已撤回);约 CNY 1.2M 以下买不起 1 手。IM 1.93(仅 2 年 OOS,report-only)。反面:zz1000 sleeve 做空 IM 对冲每年付约 9.7% |
| [G10 FX value](fx-value.md) | 发达货币回归长期均值,便宜买贵卖 | 旧 lead 在更长更干净数据上**证伪**(短窗口 artifact;9 格参数扫描亦全 REJECT,无隐藏甜点) |
| [中国商品期货 carry](cn-futures-carry.md) | 做多现货紧缺(backwardation)、做空仓储过剩(contango),赚套保盘的保险保费 | 三轮全 REJECT:二轮三条预注册路径(历史前推 0.67 / 瞬时斜率 −1.46 / tranche 化 1.15)全倒在累计 DSR 闸(0.83/0.00/0.15 << 0.95);三轮(podU #737,逐合约 2006+)OOS 净 **0.81**,DSR p 0.807 @k=15(需 1.07)仍 REJECT |
| [会员持仓排名(CN 期货)](cn-futures-member-positioning.md) | 交易所每日公布前 20 名会员的多空持仓;这些账簿以机构/自营为主,若有信息则其净倾斜应领先价格 | **预注册方向被证否**:跟随会员 −0.790(21.5 年、54 品种);反向 +0.253 是**声明过的符号检查**,不作数且低于 0.661 的闸 |
| [CN 商品期货交割月自然人强制离场](cn-delivery-exit.md) | 交易所不让散户交割,散户必须在规则日前离场;空近月 / 多次月,赚这股按日历可预知的卖盘 | **先验测量,不放行闸 pod**(票 qs-2ytu.30,podAR,0 trials,只用 2005-01 → 2013-06):820 个事件,毛 +6 bp / 净 −12 bp,净 Sharpe **−0.41**,2× 成本 −1.38,剂量 t **1.49**(三分位不单调);两条放行条件(≥ 0.44 且 ≥ 1.65)都没过。死因 = 成本吃掉效应;SHFE 2011 年前、ZCE 2014 年前的规则原文没找到 |
| [全球期货截面 carry(IB)](global-futures-carry.md) | 做多 backwardation、做空 contango 的滚动收益;价格指数结构上给不出这个信号,必须逐合约 | REJECT:净 0.675 看似最好,但**归因显示能源占 137%**,去掉两条能源腿变 −0.257 —— 2 品种赌注按 17 品种规模下注 |
| [全球债券期限 carry](global-bond-term-carry.md) | 长端 vs 短端的利差有多大就配多少,赚期限溢价(KMPV 2018 报 0.5–0.8) | **构造闸第三轮 VALIDATED,但信号仍一次都没跑过**(票 qs-sq7x)。换真·恒定到期基准(UTEN,只持在岸 10 年券)后 corr **0.9640** / vol_ratio **1.0081** 过闸 —— 但跑前声明的对照 C1 说改善来自**窗口**不是换基准(同窗 IEF 0.9651 更高);证书射程只有 2022-08 起 3.9 年。**卡点转移到宇宙**:GBOND 有 70 处孤立错价 + 44 条把多年空洞当连续历史(ES3M 跨度 37.8y 里 17.8y 是洞),"≥30 年"怎么数就给出 **6/2/5** 国,且那个"6"不是票面点名的六国(AU 出局)。重定宇宙 = 新预注册,票主定;累计 trials 仍为 2 |
| [内部人交易(Form 4)](insider-form4.md) | 跟着高管董事的真金白银买卖走(数人头不数股数) | mega cap 上 3 条预注册路径全 REJECT;长仓 0.69 是 beta 打包(与大盘相关 0.76);**[小盘复检](smallcap-orthogonal-evidence.md)也证伪**——长仓 0.44 相关 0.98 更彻底是 beta,中性化转负 |
| [EDGAR bulk SUE-PEAD](edgar-bulk-pead.md) | 用 SEC 全市场 bulk 财报数据,买盈利"惊喜"最大的、卖最失望的(月频,S&P 500 PIT) | REJECT(OOS Sharpe +0.06,DSR 0.37):大盘股经典 PEAD 已被套利干净;**管线验收达成**——bulk 摄取→契约→PIT mart→四闸整链跑通 |
| [上市后第一个月](post-ipo-first-month.md) | 美股新股上市后头一个月的截面行为 | **REJECT,但理由罕见地清楚**:截面信号是真的(discount −0.038 t−4.34 / pop −0.035 t−3.99 / drift +0.032 t+3.60,1845 天),池子却是往下漂的(等权 age2→22 税前 **−2.55%**),20 格全负、基准「全买」−1.88 —— IC 指向的那笔交易是**做空**,而次新股借不到券;Round 2 模型合成再 16 格 0 PASS(最好 ridge −0.26,累计计费 36) |
| [Crypto 永续 funding carry](crypto-funding-carry.md) | 收加密永续合约里杠杆多头每 8 小时付的"资金费"(横截面 L/S + delta 中性基差两种收法) | 双双 REJECT:横截面最好 OOS Sharpe 0.27(DSR 0.49);cash-and-carry −2.02——2023 后的费率水平养不活两腿成本 |
| [FINRA 空头数据](finra-short-data.md) | 跟着知情空头做:半月空头存量 Δ / 回补天数拥挤度 / 日度卖空流量尖峰 | 三条预注册路径大盘股上全 REJECT(ΔSI −0.40 / DTC +0.89 但 DSR 0.78 / SVR −0.17);ΔSI 清洗前的 +0.79 是数据伪影活教材 |
| [美股小盘 universe](us-smallcap-universe.md) | 把大盘上死掉的因子(反转/低波/非流动性/size)搬到 survivorship-free 小盘复检(11,787 名、中位 1,721/日) | 8 个全 REJECT,但小盘**把低风险簇符号救活**:52w-high +0.66 / 动量 +0.59 / 低波 +0.58(大盘上死/负),累计 DSR 最高 0.887<0.95 差一口气;反转/非流动性负号(成本墙) |
| [小盘低风险簇 combo](smallcap-lowrisk-combo.md) | 把 #238 转正的 5 个低风险 sleeve 正确去相关拼成一本,看能否把差一口气的 DSR 0.887 补过 0.95 | 三个组合全 REJECT:52w高点/低波/size 相关 ρ≈0.9 是**同一根轴**,无独立广度;逆波动率(0.68)还输给朴素等权(0.86)因为它堆权进冗余低波三胞胎;降换手把换手砍 46% 但 DSR 不动——瓶颈是缺正交证据不是成本墙 |
| [小盘正交证据(SUE-PEAD / 内部人)](smallcap-orthogonal-evidence.md) | 把两条**价格外**证据源(盈余惊喜 SUE / 内部人净买入)放到小盘,给低风险簇找第二根轴 | 两 family 全 REJECT,但意义相反:**SUE-PEAD 被小盘救活**(大盘 +0.06→小盘 **+0.55**,真市场中性相关 −0.25,DSR 0.848 差一口气)=美股侧第一个正且正交的 lead;**内部人净买入证伪**——长仓 +0.44 与小盘大盘相关 **0.98** 是 beta 打包,中性化转负(−0.20) |
| [小盘双轴 combo(低风险 × SUE-PEAD)](smallcap-xaxis-combo.md) | 把两根**真正交**的小盘轴(高52周动量 × SUE-PEAD,月度相关 **−0.05**)拼成一本,问真去相关能否把差一口气的 DSR 补过 0.95 | 两组合全 REJECT,但败因和 [#240](smallcap-lowrisk-combo.md) 相反:去相关这次**是真的**(ρ=−0.05,非假广度),√广度前提第一次成立;可组合仍没过——因**两轴强弱悬殊**(gross Sharpe 0.79 vs 0.30),拼起来是稀释非放大,净 Sharpe 0.67~0.76、**连孤立 DSR@1(0.91~0.94)都 < 0.95**(不是搜索惩罚压的,原始 edge 就不够);逆波动率又输等权。**美股侧仍无可部署 lead** |
| [Alpha-Jungle(LLM+MCTS 挖公式因子)](alpha-jungle-llm-mcts.md) | 让 LLM 提公式、MCTS 搜索、回测打分,把"人写公式机器筛"变成"AI 提假设人验证"（AAAI2026） | 论文六条种子搬到美股大盘全 REJECT、\|rankIC\|≈0（CN 中小盘挖的 alpha 不迁移）；落地的是可复用的**评估器 + 算子 DSL**;自建挖矿器(`quant.alpha.jungle`)在 CN 挖出论文量级 \|rankIC\| 0.04–0.05,但按 n_trials=150 付 DSR 后 10 条全 REJECT(挖出的是 size) |
| [SIT(签名 Transformer 端到端配置)](sit-signature-transformer.md) | 路径签名特征进注意力、CVaR 当损失,Transformer 直接输出组合权重(arXiv:2510.03129,官方代码复现) | 换 seed 后 SIT≈等权(官方数落在我们 seed 分布顶部),三池全 REJECT(deflated Sharpe,P(real) 0.56–0.68,且是幸存者 universe+零成本顺风);落地的是可复用的**签名特征 + 端到端训练管线**(`research/sit_reproduction/sit/`,qs-6yyk.13 迁出 src) |
| [Relief-Gated 相对轮动(宏观门控 QQQ/DIA)](relief-gated-rotation.md) | 用宏观/波动率/信用"松口气"分门控 QQQ vs DIA 的相对轮动;裸动量拥挤会死,卖点是**门控带来的增量**(必须打赢无门控孪生 baseline) | REJECT(票 qs-i2c):门控 0.788 vs 无门控孪生 0.789,**Δ−0.0007、相关 0.9955 = 纯噪音**;那 0.79 Sharpe 与 QQQ 相关 0.957 全是科技 beta。**证伪"门控是前沿"** |
| [CN 指数期权 VRP 降险 overlay](cn-option-vrp-overlay.md) | 用波动率风险溢价(IV−RV)给 50/300/500 指数多头仓踩刹车降险 | REJECT(票 qs-v0j):VRP 溢价真实(mean +0.03)但**做不成 overlay**——与买入持有相关 0.93、OOS −0.29、**2022 熊市 −1.60(防御性被证伪)**、扣成本前已负 |
| [指数纳入/剔除强制流事件](index-reconstitution.md) | 提前站到被动基金调仓"被迫下单"的踩踏前面(纳入侧做多) | REJECT(票 qs-wkf):**做空约束砍掉半个机制**,long-only 残余 Sharpe 0.065、与市场相关 0.79(拿的是 beta)、持有窗放长即归零、data_quality+DSR 双闸 FAIL;西方 index effect 被 A 股**做空约束+高成本双杀**(ledger 镜像行记的是 Sharpe 0.978 / DSR 0.80,与 note 数字出处不同,判决一致,见页内对账注记) |
| [CN 融资融券余额流因子](cn-margin-flow.md) | 买"借钱加杠杆买入最凶"的股,赌融资盘看好=会涨 | REJECT(票 qs-0ap):残差 OOS −0.16(残差比裸 +0.056 但不过零)、与市场相关 **0.98(纯 beta)**;真发现是**融资流入是弱反向信号**(残差 rank-IC −0.012)=散户杠杆拥挤→未来跑输 |
| [CN 龙虎榜 informed-flow 事件因子](cn-dragon-tiger-flow.md) | 买"龙虎榜机构席位净买入最多"的股,赌跟机构买=会涨 | REJECT(灾难,票 qs-zyh):OOS **−2.20**、全 regime 负、long-only **爆仓 −100%**;**机构席位净买强烈预测下跌**=证伪"跟机构买",经典**龙虎榜接盘陷阱**(机构在榜上"买"常是对倒/出货);改成 zz1000 剔除筛(podM)后机制是真的(被标记票每天约 −17 bps),但超额 Sharpe −0.07、输给免费的动量对照,REJECT(family `cn_billboard_screen`) |
| [CN 业绩预告漂移因子](cn-earnings-preannouncement.md) | 买"提前预告净利大幅上升"的股,赌财报前的剧透还没被消化会继续涨 | **永久 REJECT**(票 qs-1f9,三刷,累计 n_trials 41):一刷 OOS **0.28**;二刷(podF2)只做大惊喜 \|z\|≥1.5 超额 **1.05**、2× 成本 0.865,卡最差 fold −1.21;三刷(podL)查明那一折是**符号翻转**(区间 rank-IC −0.004 vs 区间外 +0.039),尾部降险层修不了 |
| [CN 股东户数变化因子](cn-shareholder-count.md) | 买"股东户数减少(筹码集中)"的股,赌有人吸筹会涨 | REJECT(票 qs-h4s / ledger 落盘 qs-07y):OOS **0.04≈零**、2× 成本 −0.02、与市场相关 **0.98(纯 beta)**;ledger `podG_*_cn_shareholder` |
| [美/全球商品 carry(data-gated)](us-commodity-carry.md) | 吃商品期货曲线 roll yield 作股债卫星 | ⛔ DATA_GATED(票 qs-9o3):US/全球缺多到期/front-back 面板，现货与单 FUT 不能诚实估 roll — 见 `research/us_commodity_carry_data_gate.json`。后来 IB 逐合约档案(仅 2.85 年)补测了[全球期货 carry](global-futures-carry.md):REJECT(能源占 137%);CN 腿见[中国商品期货 carry](cn-futures-carry.md)(三轮 REJECT) |
| [Expiry-day 日内结构](expiry-day-intraday.md) | 期权到期日 ETF 5m 尾盘结构 | REJECT(票 qs-16q):成本墙过(尾盘 \|ret\| 13.2bps > 2× half-spread)，long Sharpe **+0.185** / short **−0.449** 均不过闸；ledger `expiry_day_*` |
| [逃顶(注意力/资金流顶部检测)](bull-top-detection.md) | 不看技术面基本面,用新股供给潮/搜索热度/利好推不动股价判牛市顶,到顶就给动量 book 降仓 | ❌ 四市场全 REJECT:美股发行 ΔMaxDD **+0.0%**、新闻弹性 +0.2%、加密资金费 +1.4%、A股上市潮 **−1.3%(更差)**;笨基线 MA200/波动率目标反而降 15.6%/18.1%。取证结论:该轴排序的是**尾部**不是均值(最热档前向126d 收益 5% 分位 −34.94%),线性减仓等于用中位数买只在尾部兑付的保险 |
| [XS 新闻情绪极端+反向](xs-news-sentiment.md) | PIT 新闻情绪横截面：极端档反向（+顺势对照） | REJECT(票 qs-b4b): 8/8 不过闸；最好 attn-gated reverse Sharpe **+0.479**<0.5；ledger `qs_b4b_*` / family `qs_b4b_news_sentiment` |
| [**CN 限售解禁供给冲击**](cn-lockup-expiry.md) | 回避即将有大批限售股解禁(供给洪水)的微盘股 | ❌ **机制 confirmed / 可部署形态 REJECT**(v1 票 qs-lockup,v2 票 qs-2ytu.1):剂量-反应十档 spearman **−0.84** 单调、v1 在 1000 只上超额 Sharpe 2.00 过研究闸;但 **v2 在整手可行的 500 只篮子上超额只剩 +0.195%/年、Sharpe 0.86 @86 trials,DSR P=0.35**(门槛 1.706),2× 成本 0.668,配对执行超额 e2e **−0.04%/年**(向量 +0.20%),2025-26 regime 0.12 衰减。死因 = DSR(edge 在可部署篮子上太薄) |
| [美股隔夜异象(及其降级)](overnight-anomaly.md) | 只在收盘到次日开盘持有 ETF,白天空仓 | ❌ **DEMOTE,已执行**(票 qs-z2m8 已关,#522 撤销 promoted 身份,ledger 全行 REJECT):原 +1.17 是**零成本档且是 12 组配置最大值**;一致成本口径下 0.79、盈亏平衡 **1.91bp/边**;决定性对照 —— 唯一扛得住成本的 carry 形态用**全天动量 1.226 > 隔夜动量 0.742**,"隔夜"这道门在减分,活下来的是拥挤的时序动量 |
| [CN 开盘集合竞价失衡](cn-call-auction.md) | 看 9:25 撮合后五档挂单簿谁更凶,赌当天之后的涨跌 | REJECT:成本墙实测在 **31.3bps**(A股中枢 21.1);12 格 gross 全正但仅 4 格扣成本后为正;决定性一条 —— 推迟到当日收盘成交 Sharpe **−0.16 → −0.84**,alpha 全在开盘那几分钟,拿不到 |
| [CN 期权卖方波动率收割](cn-option-variance-harvest.md) | 不买保险,系统性地**卖**期权保险,收波动率风险溢价 | REJECT(样本受限):买方对照臂累计 **−99.3% 爆仓**证明溢价方向真实,但**价差把卖方那侧也吃光**(delta 中性卖跨式中枢 −0.22、悲观 −1.25);唯一正 Sharpe 的 putwrite 1.05 与买入持有相关 0.82 且**跑输**同期买入持有 1.17。⚠️ **仅 3 年样本**,不足终审。按当前闸门重跑(#616)每臂都更差(putwrite 0.86、卖跨式 −0.68),主账 `cn_option_var_harvest` 45 行记的是重跑数 |
| [CN 商品期货席位持仓流(+carry 复核)](cn-futures-member-flow.md) | 跟交易所公布的前 20 席位净多空倾斜走;顺便用正确拼接重审 carry | REJECT + **重要修正**:`cn_fut_carry` 原 1.15 **大部分是主力连续换月跳空假象**,单合约回溯调整后仅 **0.318**;席位信号是**负的**(−0.495 / −1.083),与[龙虎榜](cn-dragon-tiger-flow.md)同一"跟大户=接盘"模式,证明它不是 A 股股票特有 |
| [净增发(股本稀释)因子](net-share-issuance.md) | 买正在回购(股本变少)的、卖不停增发(股本变多)的,赚管理层择时与散户忽视股本变化的钱 | ⚠️ weak-lead(大盘+小盘两轮累计 n_trials=6 全 REJECT,票 qs-y7y):大盘 S&P500 Sharpe **+0.15**/DSR 0.49;小盘全域年度调仓臂 net **+0.45**/DSR 0.55——量级涨 3 倍、方向印证「效应集中小盘」,**仍不过累计 DSR 闸**;动量复合臂两轮都帮倒忙(小盘转负 −0.17) |
| [线性回归斜率](linear-regression-slope.md) | 用直线拟合最近 N 根收盘价定方向;原帖那版还要**价格突破**斜率翻转点才进场 | **两个变体都 REJECT**(累计 n_trials=188):各 32 格 0 格过闸。对齐到同一 OOS 窗口后,31 格里跑赢自己篮子买入持有的 sign **0 格**、breakout **1 格**——而那 1 格正是唯一 `data_quality` FAIL 的格子。价格确认真实有效但不够:换手 −30%、月线**回撤减半**(债券 −7.4% vs 买入持有 −20.5%),Sharpe 仍一格没赢。小时线**零成本就是负的**(sign −0.87 / breakout −1.23)= 该尺度上反预测。窗口 sweep 反转:breakout 最优是最长的 120(+0.43),流行的 20 是六个里最差 |
| [养老金月末再平衡](pension-rebalancing.md) | 当月股票跑赢债券就在月末最后 5 天做空股票/做多债券(反之亦然),赚固定权重基金按日历再平衡的价格压力 | **US REJECT(刀刃)→ 四国广度 研究 PASS(未确认)**:podZ 美国 OOS 0.5495 vs 0.559;podAC 美英加德合池 OOS 15.2y 净 Sharpe **0.745**(DSR p 0.981 @ k=3,9 条预注册全过,2× 成本 0.53,去美国 0.70);但全样本与「仅股票反转」对照不可分(0.558 vs 0.561),再平衡解释缺功效 |
| [美债供给日历价格压力](ust-supply-calendar.md) | 拍卖前做空、拍卖后做多同期限国债;每月最后 3 天做多 10 年期,赚交易商消化拍卖供给与月末指数久期延长的价格让步 | **双臂 REJECT**(票 qs-2ytu.27,k=2):拍卖臂毛效应真(安慰剂 p 0.001)但 OOS 净 **0.07**(毛 0.77,成本吃光)、无拍卖量剂量、发表后 −0.39;月末臂 OOS 净 **0.52**(DSR p 0.977,2× 0.37,发表后 0.56)但剂量**反向**(t −1.23,再融资月更弱)⇒ 不是指数延长驱动,按规则仍属日历哑变量 |
| [分红月溢价](dividend-month-premium.md) | 去年几月除息、今年就在那个月前做多它，同时做空其他派息股，赚"冲着分红买"的资金在分红月推高价格的钱(Hartzmark-Solomon 2013) | ❌ **REJECT**(票 qs-2ytu.28,podAP,k=1):PIT 标普 500 派息股,OOS 2013-04→2026-07 净 Sharpe **−0.25**(DSR p 0.08,盈亏平衡 0.60),2× 成本 −0.61,最差折 −0.89;月度价差全样本 +6.5 bp(论文 +37 bp),2013 后 +3.2 bp(t 0.6)。剂量-反应全样本成立(高−低股息 +37.6 bp,t 3.0)但 OOS 消失。死因 = 发表后无溢价,毛收益付不起 ~0.5%/年换手成本 |
| [冠军波段系统(Martin Luk)](martin-luk-swing.md) | 回调到 9EMA 再上拐就买,止损放当天低点,每笔只冒 0.5% 账户风险 | **三种精度全 REJECT**:日线 OOS −0.11;分钟级(Alpaca SIP 2016→,照视频看图节奏)OOS **−0.93**——画像复刻(胜率 9% / 均赚 +14.0% / 止损 1.3%)但毛期望仅 +0.17R/笔,1.3% 止损下一个来回成本 ≈0.3R;2025 年规则版 −31%;16 格调参 IS/OOS 相关 −0.37 |
| [看到利好就追](good-news-gaps.md) | 利好/财报/连涨后跳空高开,开盘追进去 | **行为结论成立、交易 REJECT**:大盘高开追入 21 日超额 −0.1%(胜率 47%);EPS 超预期高开 3 月 +0.05%;小盘高开 3 周 −1.4%(视频说亏一成,夸大 7 倍,典型小盘跳空没有偷跑也没有回吐);涨 >30% 后高开追入 1 月 −2.2%;财报低开 >10% 后 3 月 −2.5pp;做空这些现象扣成本全 REJECT —— 是省钱规则,不是赚钱策略 |
| [每年只买上一年的涨幅冠军](annual-champion.md) | 每年初满仓买上一年标普 500 涨幅第一的股票 | **数字可复现、换个十年就不灵,不推荐**:2016–2025 1 万 → 65.6 万(视频 127 万,差在两年选股的数据源);1997–2009 −96%(标普 +87%);1997–2025 全期 2.1 倍 vs 标普 15.2 倍;65% 的 10 年窗口跑输标普。Top-3 研究闸 PASS 只因框架只计 2010 年后的样本外(qs-fdfw)。**优化版**(分散/月频/波动率缩放/趋势闸/残差动量/LightGBM/beta 对冲,2001–2026 全样本外)无一跑赢标普、无 alpha;唯一有用的趋势闸直接加在指数上更好(Sharpe 0.80) |

*(这张表会随着每个新思路自动变长。完整的策略家族谱见 [策略家族图谱](../reference/strategy-families.md)。)*

## 给 agent:怎么贡献一篇

1. 复制 [_template.md](_template.md) → `docs/ideas/<你的思路>.md`
2. 按模板填,**语气面向完全不懂金融的人**(用生活类比,术语点[术语表](../reference/glossary.md))
3. 在 `mkdocs.yml` 的 nav 和上面这张表里加一行
4. "我们实测的结果"一节链到你的 `research/` note 和 ledger 记录

详见 [给 AI Agent](../for-agents.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [catalog 总览](../catalog/index.md) · [playbook](../playbook.md) |
| 下游 | [研究总账](../research-log.md) · [多资产 book](multi-asset-book.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [深入理解](../deep/index.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · [跑一个实验](../guides/run-an-experiment.md) · 模板 [`_template.md`](_template.md)
- **源码:** [`experiment/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/experiment) · ledger:canonical 在 `$QUANT_LEDGER`(ADR-0009),仓库只带派生镜像 `research/ledger_snapshot.parquet`
