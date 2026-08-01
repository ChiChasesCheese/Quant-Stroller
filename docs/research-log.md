# 研究总账(试过什么 · 什么结论)

> **这一页是所有研究方向 + 结论的集中痕迹,专门用来 tracing** —— "这个方向我们试过吗?结论是什么?数字多少?在哪看?" 一页答完,不用翻 60 个 PR。
>
> 配套(各司其职):[研究记分板(自动)](live/scoreboard.md)(构建时从 ledger 投影,与 `quant scoreboard` 同口径)· [研究生死地图(图)](ideas/index.md) · `bd ready`(开放票)· [策略思路库](ideas/index.md)(每条一篇零基础讲解)· [alpha 生死周期](deep/where-alpha-comes-from.md)。
>
> 纪律:**只记诚实结论**。好看的毛 Sharpe 不算数;一条方向的"验收"是同时过样本外不衰减、扣真实成本还正、容量够、且**窗口稳健**。

## 元结论:死亡地图给的五条教训

1. **静态单因子几乎全死**。价量横截面(动量/反转/低波/BAB/52w…)在干净、去偏差、purged-CV、扣真实成本后基本全 REJECT。
2. **成本墙 = 换手 × 成本**。日内(换手墙)结构性死;真实成本(cn 20-45bps、印花税、贴水)吃掉大量边缘信号。见 [交易成本的真相](deep/costs-and-prices.md)。
3. **衰减 / 窗口检验是最后一闸,DSR 测不出**。子样本一切、或换个起始年,"confirmed" 可能塌掉(见下 zz1000)。alpha-zoo 的教训:衰减检验必须是漏斗最后一道。
4. **执行 + 基差是真成本**。研究闸门之外,真实执行环(sizing/最小手数)+ A股股指期货**贴水**会再吃 edge。见 [PaperTrack 部署线](#papertrack-reconcile)。
5. **活下来的都在窄缝里**,没有宽护城河——微盘/多资产分散,且都脆。

## Confirmed / 存疑(仅 2 条,且都脆)

| 方向 | 市场 | 数字 | 诚实现状 |
|---|---|---|---|
| **多资产组合 book** | US+CN+商品+加密 | 样本外 Sharpe ~1.0,危机稳健(2008 −5% vs SPY −38%) | 本项目最强;**但 DSR 0.85 未认证**(结构性负偏),待新证据。见 [多资产 book](ideas/multi-asset-book.md) |
| **zz1000 微盘月频 sleeve** | CN A股 | **全样本超额 ≈ 0;2017+ ≈ 0.9** | 注意:**1.39 是窗口 artifact**(见下"更正")——regime 依赖、崩盘尾、中性版被贴水杀 |

### zz1000 的诚实更正(2026-07-04)

当初"1.39@10bps 两闸 confirmed"是**避开了 2015-2017 微盘大灾**的窗口。逐年超额(@central 21bps):

- **2015 = −67.5%**(微盘泡沫崩)· 2016 +4.6% · 2017 +22% · 2018 +29% · 2019 +2.6% · 2020 +10% · **2021 −6.3%** · 2022 +10% · 2023 +2.7% · **2024 −1.1%** · 2025 +7.4%。
- 累积:**全样本 2015+ = −0.02**(≈零)· 2017+ = **0.92** · 2018+ = 0.91。

**三重脆弱**:① 全样本零(2015 崩盘抹平);② 即便顺风期也有亏损年(2021/2024);③ **市场中性版被 IM 贴水杀**——@0% 贴水 Sharpe 0.75/MaxDD −13%,但现实 −6%/年贴水下**转负**(A股小盘中性经典陷阱)。**定性:regime 依赖的方向性微盘多头,不是稳健 alpha。** 脚本:`research/zz1000_baseline_windows.py` / `zz1000_hedged.py` / `zz1000_truecost_e2e.py`。

### sell-vol pod 摩擦闸(2026-07-26,票 qs-y1na.5):刀刃上——真实成本点正卡在生死线

`crypto_vrp_harvest_e2e` 早就报过裸卖变异 carry ~2.6 Sharpe,但那是**明确的上界**(无买卖价差/
保证金/对冲滑点),不能拿来立项。本轮问真问题:**扣掉卖方真实成本还剩什么。**

期权买卖价差按 **vol 点**报价,所以成本落在你实际卖出的**隐含水平**上
(`quant.macro.indicators.net_variance_carry`);又因为权利金是波动率的**二次**函数,haircut 咬得
比看上去狠。BTC + DVOL(2021-03→2026-07,1952 天,10% 年化波动目标)扫描结果:

| 总 haircut(vol 点) | Sharpe | PSR | 显著? | MaxDD |
| --- | --- | --- | --- | --- |
| 0(裸上界) | 2.63 | 1.000 | ✓ | −10% |
| 2.0(仅价差) | 1.99 | 1.000 | ✓ | −11% |
| **4.5(仅期限错配)** | **1.21** | 1.000 | ✓ | −14% |
| **6.0(现实点)** | **0.76** | 0.984 | ✓ | −17% |
| 7.5(现实上沿) | 0.33 | 0.824 | ✗ | −26% |
| 10.0 | −0.38 | 0.153 | ✗ | −40% |

**决定性的不是价差,是期限结构错配(本轮实测)**:DVOL 是 **30 天**指数,而 carry 卖的是 **1 天**
方差。用积累的 Deribit 链快照量(2026-07-23..25,ATM):**~1-3d IV 中位 31.0 vs ~30d 35.6——短端低
4.5 个 vol 点**。也就是说,拿 DVOL 给 1 天方差定价**系统性虚高 4.5 点,比典型买卖价差(1-3 点)
还大**。真实操作点 = 期限修正 4.5 + 价差 1-3 ≈ **5.5-7.5 点**,正好**横跨生死线**(6.0 活、7.5 死)。
(16 个快照、单一 regime,指示性而非稳健估计。)

**两条必须写下的诚实边界**:
1. **beta ≈ 0 不是正交性**。carry 含 `ret²`,是基准的**二次**函数,线性 beta 结构性看不见它——
   短 gamma(大涨大跌都亏)在线性镜头下本来就显示为零 beta。风险要看 `maxdd`/`cvar95` 与亏损日
   形态,不能看 beta。此前把「正 Sharpe + 零 beta」当正交 pod 的直觉,在这里会翻车。
2. **闸的形状**:变异 carry 不是横截面权重 book,硬塞进 `run_experiment` 是给它穿戏服。序列级的
   诚实电池(`honesty_report`:Lo-Sharpe/PSR/MinTRL/Harvey-Liu)+ 强制基准相对的
   `strategy_tearsheet` 才是对的闸。

**定性:knife-edge lead,不是 confirmed pod。** 下一步不是加杠杆,是**在链快照上实测真实
bid/ask 的 vol 点宽度**(qs-y1na.2 已在累积),看它落在 6 的哪一侧;以及短端 IV 直接替代 DVOL
(消掉 4.5 点的估计误差,而不是把它当常数扣)。脚本:`research/crypto_sellvol_gate_e2e.py`。

**续(同日,决定性测量)——真实 bid/ask 量出来了,pod 勉强活,但可交易的东西不是我回测的东西**:
把链快照的 `bid`/`ask` 反解成 vol 点(我们的 Black-76 与 Deribit `mark_iv` 中位差仅 0.004 点,
见 qs-y1na.3,可信):

| 到期 × 价内外 | 中位半价差(vol 点) | p75 |
| --- | --- | --- |
| ~1-3d ATM±5% | 1.69 | **27.46** |
| 3-10d ATM±5% | 1.38 | 13.86 |
| **卖方实际标的**(<10d, ATM±5%, OI>0, n=499) | **1.20** | — |
| ~1-3d **5-15% 价外** | **36.50** | 68.16 |

**总 haircut = 4.5(期限修正)+ 1.20(半价差)= 5.70 点 < 6.0 预算 → 落在生死线的活的一侧**
(Sharpe 介于 6.0 点的 0.76 与 4.5 点的 1.21 之间,插值 ~0.85)。

**但第三个红旗必须记下**:真正的**方差互换复制需要整条 strip 含翼部**,而翼部(5-15% 价外、
短到期)半价差 **36.5 点**——完全不可承受。所以实盘可交易的版本是**卖 ATM 跨式 + delta 对冲**,
那是**路径依赖的另一种收益形态**,不是本轮回测的方差 carry。**回测标的与可交易标的之间存在真实
gap**,必须单独回测(ATM 跨式 + 对冲)才算数,不能拿方差 carry 的数字冒充。

其余边界:仅 4 天快照、单一平静 regime——而价差恰在压力期变宽(那正是短波 book 已经在流血的
时候),所以 1.20 是**最好情况**;即便 ATM,p75 也高达 27 点,分布尾巴很肥。

**更新后的定性:pod 在平静市场的 ATM 实现下勉强活(~0.85),但(a)压力期成本未测、(b)可交易
形态与回测形态不一致。下一步是回测「卖 ATM 跨式 + delta 对冲」这个真实可交易结构,而不是给方差
carry 加杠杆。** 测量脚本:fornax `bscratch/spread_measure.py`(只读链快照)。

**再续(同日,换个计价口径重测)——把半价差按「占权利金的比例」量,可交易子集比 vol 点口径难看得多**:
上面的 1.20 是 **vol 点**;但模拟器(和真实 P&L)吃的是**占权利金的比例**,两者在短到期上差别巨大。
用 `measure_spread_tier` 在同一批 4 天真链上量(n=6204 双边报价,占全部行 90%):

| 分层 | 半价差 / 权利金 中位 | p90 |
| --- | --- | --- |
| ATM ±5% | 4.8% | 77.7% |
| 5-15% OTM | 4.9% | 43.8% |
| >15% OTM | 5.7% | 19.9% |
| **卖方实际标的**(ATM±5%, ≤10d, n=761) | **9.7%** | **92.0%** |

两条值得记的事:

1. **可交易子集是最贵的,不是最便宜的。** 9.7% 中位意味着单边就交出近一成权利金,**往返 ~19%**;
   p90=92% 说明有一成的合约,半价差几乎等于整个权利金——那些根本不能卖。原因是短到期 ATM 的
   权利金本身很小,同样的绝对价差被除成很大的比例。**用 vol 点看它便宜(1.20),用 P&L 的口径看
   它很贵**——后者才是账本里发生的事。
2. **价内外斜率 ≈ 0(按比例口径)。** ATM 4.8% vs >15% OTM 5.7%,几乎持平,和 vol 点口径下
   「翼部 36.5 点 vs ATM 1.2 点」的剧烈倾斜完全相反。因为深虚值的权利金和绝对价差同步塌缩。
   **同一批数据,两种口径给出方向相反的结论**——所以成本必须在**做决策的那个口径**上量,
   而不是在讲故事方便的口径上量。

这不推翻「翼部不可交易」(方差复制要按 vol 点复制整条 strip,那里 36.5 点是真的致命),但它把
ATM 跨式的成本从「1.2 点、便宜」修正为「往返约两成权利金、且尾部有整段不可成交」。**pod 的生死线
比上一节写的更紧。** 判决仍是 **DATA-BLOCKED**:harvest 模拟器需 ≥60 个日期观测,前向档案只有 4 天
(还需 ~56 天,或买 vendor 回填)。脚本:`research/crypto_straddle_hedge_e2e.py`(#543)。


### sell-vol 爆仓边界(2026-07-26,票 qs-4jov):仓位上限 15%,硬顶 30%——「没被强平」不等于「活下来」

摩擦闸回答了**统计上**活不活(现实点 Sharpe 0.76/PSR 0.984),没回答**能不能开机**。空头波动率
不衰减,它引爆。本轮量化边界:驱动 `PaperOptionsBroker` 真实规则(Deribit 保证金 15%/维持 7.5%、
强平穿透 ask 20%),**不另写一套保证金**。

**情景是测出来的**:1951 天 BTC/DVOL 实测日度 spot-vol 相关 **−0.334**——崩盘与 vol 飙升同时到达,
两者都打空跨式。所以每个冲击是真实交易日观察到的 (收益, ΔDVOL) **配对**,按对空跨式的杀伤排序。
样本外尾部(2020-03-12 式 −50%,DVOL 史前)保留并显式标注 IV 冲击为假设。

**结果 A(单日跳空):杀不死它。** 观察史内即便 50% util 也只亏 13%(FTX 日 −14.3%/+38.1pt →
−12.0%);要触发强平需**样本外 −50%**。原因不是策略稳,而是 **Deribit 的 15% 保证金本身把杠杆
钉死了**(50% util 名义敞口仅 2.61× 权益)。所以单日不是真正的风险来源。

**结果 B(真实历史路径回放,核心)**:每周卖 7DTE ATM 跨式持有到期,逐日按真实 spot+DVOL 重定价,
仓位按当时权益重算;成本按 qs-y1na.5 的 vol 点阶梯收(成交填 `iv−haircut`,负债按真实 `iv`)。
**这一步不能省——不扣就会复利一笔不存在的权利金,权益虚高使爆仓风险被系统性低估,误差朝危险
方向跑。** 现实成本点(6.0 vol):

| util | 5% | 10% | **15%** | 20% | **30%** | 40% | 50% |
|---|--:|--:|--:|--:|--:|--:|--:|
| CAGR | +2.8% | +5.6% | **+8.5%** | +11.3% | **+15.3%** | +14.4% | **−0.9%** |
| MaxDD | −6.2% | −15.4% | **−23.0%** | −29.6% | **−45.2%** | −61.6% | **−84.1%** |
| Sharpe | 0.70 | 0.66 | 0.65 | 0.67 | 0.64 | 0.55 | 0.25 |

四条读数:① **独立交叉验证**——路径回放 Sharpe **0.64–0.70** 与摩擦闸用解析式得到的 **0.76**
高度吻合,两条独立方法互证;② **Sharpe 对仓位几乎不敏感而 CAGR/回撤剧变**,这正是杠杆本质:
不改变风险调整收益,只改变**几何**收益,而几何收益**有顶**;③ **Kelly 顶在 30% util**,
过了它 **CAGR 掉头向下而回撤继续恶化**(50% = 5 年白干还差点归零);④ **观察史内没有任何一档
触发强平**——但 50% 的 −84% 回撤实践上等同死亡,**「没被强平」不等于「活下来」**。

**结论:仓位上限 15%(half-Kelly),硬顶 30%(天花板不是目标)。** 且对成本极敏感:同为 15% util,
成本 6.0→7.5 点则总收益 +54%→+30%、回撤 −23%→−30%——**压成本 = 直接扩大安全仓位空间**。
上界声明:单日表只测跳空(多日连续更惨)、路径回放是裸卖(未含 delta 对冲成本)、半价差用平静期
先验、样本期只含一轮完整熊市。真上线应从 5–10% 起步,用 papertrack 真实执行记录逐步验证再抬。
**不写 ledger**(风险边界≠闸门判决,与 `papertrack.sellvol_forward` 同一条线)。
脚本:`research/sellvol_ruin_boundary_e2e.py`,note:`research/sellvol_ruin_boundary.md`。

### 104 因子批量(2026-07-26,producer/consumer 全量跑):扩因子数不产生新 alpha

把 factor_zoo 从 33 扩到 **104 个 distinct 因子**(新增 5 族:`ret_kurtosis` 肥尾 / `volume_vol` 量波动 /
`low_proximity` 距低点 / `roll_spread` Roll 有效价差 / `coskewness` Harvey-Siddique 协偏度,外加各族
horizon 网格),在 A股 hs300+zz500(fornax jqdata,canonical 面板)一次跑满:**104/104 全 REJECT**
(campaign n_trials=208 的诚实 DSR + 全成本 + long-only)。

榜首(绝对 Sharpe,含 beta):`overnight_rev_63` 0.52 · `vol_252`/`vol_189` 0.44/0.39 · `dollarvol_63/126`
0.39 · `volvol_63`/`volofvol_126`/`hlrange_63`/`amihud_126` 0.37 · `kurt_63/126`(新族)0.35。
**低波/流动性/波动族继续占满榜首,与 27/33 因子批完全一致——扩到 104 没冒出任何新东西**,只是同一
cluster 的更多马甲。与[截面价量因子无法自我分散](#xs-factors-cannot-self-diversify)
的 0.87 相关性结论互为印证:**在 A股价量空间里,增加因子数量不产生新 alpha,只增加多重检验负债**
(DSR 罚随 campaign 规模上升,反而更难过闸——这正是诚实计费该有的样子)。

**方法学收获(比结果更重要)**:这一轮跑批全程走标准化报告链(`strategy_tearsheet` 基准必填 →
`report_gate` WARN → ledger `ts_*` 列),所以「绝对 Sharpe 榜」从此可以一键换成「**alpha 榜**」
(`ts_alpha_sharpe`),不会再把 beta 当 alpha 读。批量基础设施:`research/strategies/factor_zoo.py`
(producer)+ `research/run_manifest.py`(consumer,ledger 幂等=增量)。运维:fornax 长跑批要写仓外
`~/workspace/zc/bscratch/`——`research/logs` 是 gitignored scratch,会被 CI runner 的 git clean 清掉。

### T+1 特质隔夜跳空(2026-07-26,小红书线索复核):真 alpha,死于单日衰减 x 换手

线索(小红书笔记)称 A股 T+1 下「个股逆市高开」本身是 alpha——跳空是集合竞价里新增的**个股特质
信息**,该与日内收益分开(别用 close-to-close 混淆)。建因子 `t1_gap_resid`(= `open/prev_close - 1`
减当日横截面均值隔夜 = 逆市特质跳空)+ 对照 `t1_intraday_resid`,fwd=1,在 fornax jqdata 真跑。

**机制被证实**(hs300+zz500,IC 双向):隔夜跳空 **+IC 0.010(动量)** vs 日内 **−IC 0.029~0.046
(反转)**——两段收益反号,正是 T+1 锁仓(日内买家当日不能卖)的微观结构签名。滚动越长越弱
(gap_1 +0.010 > gap_3 +0.008 > gap_5 +0.003):**跳空即信息,信号是单日的**。

**zz1000 微盘上 gross 极强且稳**:t1gap_1 超额 Sharpe **+1.06**(hold=5d)/ **+3.05**(hold=1d),
逐年 2015→2026 **全正**(1d:8.87/2.25/1.82/3.76/4.35/3.73/1.57/0.86/0.53/0.94/2.12/3.06)。超额 >
绝对(0.56→1.06)说明扣掉市场 beta 后更干净——**是真残差 alpha,不是 beta**。

**但成本墙不可翻越**(超额 alpha @成本,zz1000):

| frac / hold | 年换手 | gross | @5bps | @20bps | @45bps |
| --- | --- | --- | --- | --- | --- |
| 0.20 / 1d | 385 | +3.05 | +0.23 | **−8.10** | −21.5 |
| 0.20 / 5d | 79 | +1.06 | +0.45 | **−1.30** | −3.55 |
| 0.05 / 5d | 92 | +0.68 | +0.35 | −0.64 | −2.13 |
| 0.20 / 21d | 19 | +0.36 | +0.21 | **−0.24** | −0.93 |

**降换手救不了**:窄选(frac 5%)不降换手(92 vs 79,强信号名单换得更勤)且 alpha 掉;拉长持有把
换手压到 19/年但 alpha 同步塌(1.06→0.36)——**alpha 衰减速度 ≈ 换手成本累积速度,两者不可解耦**。
真实 A股微盘成本(佣金 2-3 + 印花税卖出 5 + 微盘价差/冲击 10-30 = **20-45bps**)下**没有任何配置为正**。

**定性:真 alpha(机制清晰、11 年稳)但结构上不可捕获**——教科书级的成本墙案例(强化元结论 #2)。
要活只有两条且都超出研究闸:成本降到 ~5bps(免印花税通道 + 冲击 <3bps,微盘不现实),或换 T+0
载体(ETF/期货套利,已不是这个策略)。**线索方的「表现好」= gross,散户回测最经典的错误。**
脚本:`research/strategies/factor_zoo.py`(`t1_gap_resid`/`t1_intraday_resid`)+ fornax bscratch 跑批。

### 截面价量因子无法自我分散(2026-07-24,producer/consumer 66 因子批):同 universe 共线是硬墙 {#xs-factors-cannot-self-diversify}

用新的 producer/consumer harness(声明层 `research/strategies/factor_zoo` + 执行层 `run_manifest` →
`screen_pool`)在 **US committed 基线(823 名)+ A股 jqdata(hs300+zz500 1408 名)** 各跑一整批横截面
价量因子,诚实闸(n_trials=整批 campaign 计费 + 全成本 + A股 long-only):

- **US 27 因子:全 REJECT**。最佳 gross Sharpe hlrange 0.60,但 |IC|<0.02,大盘=效率墓地。
- **A股 27 因子:全 REJECT,但信号质地强得多**——25/27 正 Sharpe,最佳 mom_252skip 0.52,|IC| 到
  0.045(散户驱动,横截面信号真实)。方向:高波/高换手/彩票/赢家**跑输**(散户追高反转)。

**组合分析(回答"低相关 sleeve 组合"论点)——两次实证判死同 universe 自我分散:**

- A股 27 因子平均 |成对相关| **0.87**(US 0.41),最小成对相关 0.64,分散比 1.07(≈零分散)。等权组合
  Sharpe 0.23 < 最佳单个 0.52,maxDD −32%。**27 个价量因子在 A股是同一个散户反转 bet 的马甲。**
- 追加 **6 个"真正不同 driver"因子**(长期反转/隔夜/日内/残差反转/加速度/量价背离)后:corr **纹丝不动**
  0.873,LowCorr-greedy 仍只选出 1 个。各自有信号(pvdiv IC +0.042、resid_rev +0.038)但和 cluster
  还是 0.87 相关——**纸面 driver 不同,实盘同一笔交易**。

**定论(强化元结论 #1)**:低相关组合论点理论正确,但**正交食材不可能来自同一股票 universe 的价量
因子**——它们必然共线。真正交 pod 必须**跨资产类 / 跨构造**。本项目已有的正交实现是[多资产 book]
(ideas/multi-asset-book.md)(US+CN+商品+加密,OOS ~1.0,危机稳健,DSR 0.85 未认证)——**那才是这个
论点的落地**,不是加更多股票因子。脚本:`research/run_manifest.py` + `research/strategies/`。

### 跨资产分散做完了对照实验(2026-07-26,family `crossasset_factor_sleeve`,10 臂全 REJECT)

上一条留下的处方是"正交食材必须跨资产类"。这一轮**真的去跨了**,把 US(Ken French 15 条 HL
decile spread)+ A股 + 外汇 + 加密的因子收益按先验方向签好、按等权 / ERC 拼成 sleeve,过四闸。
**前提被证实,处方被证否:**

- **跨资产分散是真的**:同机制因子跨资产类平均 |corr| **0.09–0.14**(vs 同池 0.87),
  分散比 **3.36**(vs 同池 1.07)。**同一窗口**(强制三池日期交集,消掉"宽池=短历史"的混杂)
  下净 Sharpe 从 us-only **−0.60 抬到 x3 +0.44**,增量 ≈ **+1.0**。
- **但仍全 REJECT**,最好 DSR 0.49(需 0.95)。**且不是样本饥饿**:同配置在 179 个月(近乎翻倍)
  上净 Sharpe 反而降到 **0.28**、DSR 0.40 —— 真实水平本就在 0.3 附近,92 月的 0.44 含窗口运气。
- **等权全线为负**(−0.78/−0.25/−0.10),只有 ERC 转正:crypto 因子月波动是 US 的 6 倍,
  等权 = 让加密独占组合风险。**风险加权是必要条件,不是优化项。**
- **最强单因子 1.11,任何组合都没超过 0.51** —— 分散在这里是**负贡献**(好料被一堆期望收益≈0
  的料稀释)。

**真正的发现:功劳属于趋势腿,不属于宽度。** 本实验是[多资产 book](ideas/multi-asset-book.md)
(Sharpe ~1.0)的干净对照组——同样跨资产、同样风险加权、分散比更高,**唯一差别是没有 TSMOM 腿**,
结果就掉回 0.44。所以那个 book 的收益不是"拼得够宽"拼出来的,是趋势腿带来的(它自己那页写的
"趋势是王牌/正偏源")。**修正后的可执行版方法论:组合放大食材本身的期望收益,不能无中生有;
先找到有正期望、最好带正偏度的食材(趋势腿、结构性保费),再谈拼。** 这也解释了 sell-vol /
VRP 卖方(qs-y1na)那条线为何值得继续——那是保费,不是预测。

**上界声明**:因子腿是学术零成本序列,只扣了 sleeve 轮动层成本、**腿内换手未计**;US HL 是全市场
十分位,容量远超 propshop。**上界都过不了闸,可交易版本无需再建**——这正是先在最有利条件下检验
机制的价值。复活的触发条件必须是**新增一种单独就有正期望的新食材**,而不是新的权重方案
(权重方案已被本轮 ew/erc 对照 + 因子择时线共同证否)。
讲解:[跨资产因子组合](ideas/crossasset-factor-sleeve.md) · note:`research/crossasset_factor_sleeve.md`
· 脚本:`research/crossasset_factor_sleeve_e2e.py`。

> **顺带修好一道失效的闸**:`docsgov` 的「每个 ledger family 必须有讲解页」硬闸自 ADR-0009
> (ledger 迁出 worktree)起一直在 glob 已废弃的 `research/ledger/` 目录 → 收集到 0 个 family →
> **闸门空转恒绿**。改读 git 镜像 `research/ledger_snapshot.parquet` 后恢复效力(存量 136 个
> family 均已登记,零破坏)。

### Alpha-Fleet 第二轮:6 pod 全 fornax 真数据(2026-07-23)

一次 fan-out:6 个 net-new / 复裁 pod,全部在 fornax `~/dataset` + `data_lake` 上跑真数据,零 traceback。
**1 个机制 confirmed(形态待验)、4 个 REJECT、1 个 promoted 降级**,外加一个会造假 alpha 的数据 bug。

| pod | 方向 | 判决 |
|---|---|---|
| podI | [CN 限售解禁供给冲击](ideas/cn-lockup-expiry.md) | **机制 confirmed / 形态待验** |
| podO | [美股隔夜异象复裁](ideas/overnight-anomaly.md) | **DEMOTE**(票 qs-z2m8) |
| podL | [CN 业绩预告漂移三刷](ideas/cn-earnings-preannouncement.md) | **永久 REJECT** |
| podK | [CN 商品期货席位流 + carry 复核](ideas/cn-futures-member-flow.md) | REJECT + 修正旧数字 |
| podJ | [CN 开盘集合竞价失衡](ideas/cn-call-auction.md) | REJECT(成本墙) |
| podH | [CN 期权卖方波动率收割](ideas/cn-option-variance-harvest.md) | REJECT(样本受限,未终审) |

**唯一活着的:限售解禁筛选。** 剂量-反应十档 spearman **−0.84** 单调,顶档(解禁量 = 1.47× 流通盘)
前瞻 20 日超额 **−2.78%**;沪深300 上仅 −0.22 且不单调 —— **小盘有、大盘无**,供给冲击该有的规模不对称。

判决口径是本条的关键教训:**一个"回避型筛选"必须按超额于它所筛的篮子来评,不能按裸 Sharpe**。
筛选后的 book 与等权篮子相关 **1.00**(本来就是同一批票减几只),裸 Sharpe 0.185 几乎全是继承的微盘 beta,
harness 据此判 `deflated_sharpe` FAIL —— **对的闸,错的序列**。用超额序列重评(`excess_dsr.py`,实测
偏度 −0.10 / 超额峰度 1.05,非正态假设):

| 序列 | Sharpe | 有效试验 | 门槛 | P(DSR) | 判决 |
|---|---|---|---|---|---|
| 超额/等权 | 2.000 | 84 | 1.021 | **0.989** | ok |
| 裸 book | 0.185 | 84 | 1.021 | 0.024 | fail |

**量级是小的**:超额 **+0.586%/年**、跟踪误差 **0.292%/年**、与基准相关 −0.07、换手 2×/年。

**整手约束经实测不是拦路虎(2026-07-23 更正)。** 中证 1000 价格中位数仅 12.88 元,一手中位约 1,288 元;
现有 1000 只每只各 1 手合计 CNY 3,668,339 ≈ 本金($500k ≈ CNY 3.6M)的 **102%**,总资金量级是够的。
不可行的是**等权到 1000 只**(每只预算 3,600 元,而 17% 的票价 > 36 元买不起一手)。实测整手取整的
跟踪误差:1000 只 **3.203%/年** → 800 只 1.172% → **500 只 0.119%** → 300 只 0.039% → 200 只 0.018%。
**在 500 只上取整噪音只有 edge 自身 TE(0.292%)的 40%、edge 本身(0.586%)的 20%。**
→ 未认证,但剩下的是**一个普通的后续而非结构性障碍**:唯一开放问题是筛选的超额在 500 只篮子上
还剩多少(回避的约 3.1% 股票-日在 500 只上是约 15 只,比例相近,但估计噪音按 1/√n 放大)。

> 本条初版写作"每只 1 手就要 $509,492 > 全部本金 …… 抽样噪音远大于 edge",把 2% 的缺口说成结构性
> 障碍,且**未测量**取整跟踪误差就断言它更大。原始算术无误(两边同为人民币),错的是量级判断。

**podO 结案 qs-z2m8:建议撤销 promoted。** 原 +1.17 的 exp_id 以 `_c0` 结尾 —— **零成本档,且是 12 组配置
的最大值**。fornax 权威 raw 源一致成本口径下 5f-OOS **0.79**、最差 fold −0.21、与买入持有相关 0.41、
盈亏平衡 **1.91 bp/边**。根因对上账:向量孪生 0.6bp vs 实盘腿 1.1bp —— **0.5bp 价差被重复计**,
预测漂移 −1.72%/年 vs 观测 −2.10%/年,reconciles=True。
**决定性证伪对照**:唯一扛得住成本的 carry 形态(换手 361→14 次/年、盈亏平衡抬到 49bp)用**全天动量
1.226 > 隔夜动量 0.742**(Δ−0.484)——"隔夜"那道门在减分,活下来的是拥挤的时序动量,且与买入持有
相关 0.71、超额于买入持有 −0.39。附带更正:**"日内收益为负"在正确复权口径下不成立**(日内 +0.62bp/天)。

**podL 结案:业绩预告漂移永久 REJECT。** 二刷留下的唯一血栓是 worst-fold −1.214,三刷按其自述方向加
尾部层 —— 全部让超额下降。尸检定性:fold-3 **不是尾部事件,是符号翻转**(区间内 rank-IC −0.0043 /
区间外 +0.0393),且 |z|≥1.5 筛选把持仓饿到平均 **1.42 只**、5 只票承担 76% 亏损。**尾部层修不了符号
翻转**。累计试验 20 旧 + 21 新 = 41。翻案触发条件必须是新机制,不是"再试一个尾部层"。

**podK 修正一个虚高的旧数字**:ledger 里 `cn_fut_carry` 的 Sharpe **1.15 大部分是主力连续换月跳空假象**。
本轮弃用 8888 连续序列,改从单合约做比率回溯调整拼接(主力=最大持仓量 + 不回头 + 10% 滞后带,
4263 次换月,**记账收益永远在同一合约内**),carry 掉到 **0.318**。席位持仓信号是**负的**
(net_tilt −0.495 / flow_change −1.083),与[龙虎榜](ideas/cn-dragon-tiger-flow.md)同一"跟大户=接盘"
模式 —— 证明它不是 A 股股票特有。

**podJ 把成本墙的位置量出来了**:全网格最高盈亏平衡 **31.3bps**(zz1000)/ 32.2bps(hs300),A 股中枢
21.1bps;12 个格子 gross 全正,仅 4 个扣成本后为正。决定性一条:把成交从开盘推迟到当日收盘,
Sharpe **−0.16 → −0.84** —— alpha 全在开盘那几分钟,拿不到。

**podH 未终审**:买方对照臂累计 **−99.3% 爆仓**,证明 VRP 方向真实;但卖方那侧被买卖价差吃光
(delta 中性卖跨式中枢 −0.22 / 悲观 −1.25),唯一正 Sharpe 的 putwrite 1.05 与买入持有相关 0.82 且
**跑输**同期买入持有的 1.17。⚠️ 样本仅 2023-08 → 2026-07(三标的交集所限),**不足以终审**;
复审触发条件 = 只做 50ETF 期权(2015 起、含 2015 股灾与 2018 熊市)。

**顺带修掉一个会造假 alpha 的数据 bug**:`EODHDEODSource(adjusted=True)` 返回**复权 close + 未复权
open/high/low**,而 baseline 缓存正是用这个开关建的。混用(隔夜/日内分解就是典型)后果实测:SPY 隔夜
日均 3.37bp → **2114.85bp**,等权篮子 Sharpe 0.813 → **20.657**。已按 `quant.data.raw` 已有的正确约定
(`scale = adjusted_close/close` 同因子缩放)修复并补钉死测试。

代码与收据:`research/pods/pod{H,I,J,K,L,O}_*/`(各 `results_*.json` 为 fornax 真跑收据)、
`src/quant/alpha/{cn_lockup_supply,cn_call_auction,cn_option_variance,cn_futures_member,earnings_preannouncement_tail,overnight_execution}.py`。

### C7 FP-BAB weak-lead 复核结案(2026-07-22,票 qs-a0ek):清算为干净 REJECT

qs-5cu 把 C7 FP-BAB 记为 **REJECT(weak-lead)**(OOS Sharpe +0.34、DSR p=0.083),自曝三条负债:
19 变体的 argmax、+4.88%/年毛收益里约 1.6% 是残差 beta(滚动 beta 低估)、参数未重扫。weak-lead
是个**没有后续的悬案**——容易几周后被当"差点成功"重新捡起却丢掉多重检验负债。本轮按新立的
[weak-lead 复核协议](for-agents.md#weak-lead-protocol)结案。

**先修偏差再重判**:用 **Dimson(1979)/Scholes-Williams 因果 beta**(加 lag-1 市场回归 + 自相关
修正,故意丢掉需前视的 lead 项)替换 qs-5cu 那个低估的滚动 OLS 对冲 beta,并叠一层显式残差对冲
overlay;**预注册选择规则**=哪个构造实现 beta 更接近零就写 ledger(不 cherry-pick Sharpe)。
胜出的 dimson+显式对冲把实现 beta 从残留 +0.13 压到 **−0.034**(gate 因果 beta −0.017,severity ok
——beta 真中性了)。

**重扫 lookback×frac 6 配置,续记 n_trials 到 69(从 qs-5cu 的 N=62 往上加,不重置)**:六配置
**全 REJECT**(deflated_sharpe),最优 lookback=252/frac=0.1 OOS Sharpe **0.317**、DSR p=**0.0675**。
CSCV PBO 0.060 / CPCV PBO 0.0——但那是「网格均匀平庸」特征(低 PBO≠edge,审计教训),六配置全在
0.21–0.44 窄带内。

**结案定性**:qs-5cu 的 +0.34 有一部分是残差 beta 假象;修掉偏差 + beta 真归零后掉到 0.317,
仍 REJECT。**weak-lead 清算——不再是「差点成功」的悬案,是过不了 DSR 的干净 REJECT。**
收据 `research/scout_gate_c7_readjudicate.py` + `research/paper_track/c7_bab_readjudicate/results.json`,
ledger family 续 `qsa0ek_c7_fp_bab_dimson_*`(7 parquet)。

### 真实期指对冲判决(2026-07-22,票 qs-9zt):REJECT,与贴水更正互证

上面①③的"合成代理 + 猜贴水"版本,这轮换成 **真实** IF8888/IC8888/IM8888 连续合约收盘价
(`quant.data.crossasset.cn_futures_continuous`,roll+基差已内嵌,不用再猜),并首次过**正式双闸**
(`run_experiment(market="cn.stock", hedge_cols=...)` + 累计 ledger DSR + **CSCV 与 CPCV 双 PBO**
+ `book_e2e_check` 股腿执行闸)而非独立脚本裸跑数字。**四个对冲标的(IF/IC/IM/合成等权)研究闸全
REJECT**(net Sharpe 0.28–0.71,dsr_prob 0.22–0.48@n_trials_eff=5,真实 ledger 累计)——且**扫描本身高度过拟合**:
CSCV PBO **0.913**、CPCV PBO **0.867**(均逼近"纯运气"上限),连"哪个期指对冲最好"这个问题本身
在此样本上都不可靠回答。**因果滚动 beta 对冲方法论本身达标**(残差 beta 四个标的均 ±0.01 以内,
vs 美元中性 1:1 硬对冲的 −0.07~−0.20,证明微盘书对各指数真实 beta < 1),但这是诊断用的
report-only 数字,未过 DSR/PBO 闸,不能当作 confirmed 结果引用。**数据可得性硬约束**:IM8888(与
zz1000/中证1000 经济上最匹配的对冲标的)真实历史仅 2022-07-25 起(949 条),样本长度撑不起
MinTRL。**执行闸(股腿)首次过现役 book_e2e**(1951 只曾持有过的名字全跑,`BookNautilusEngine`
@50万美元起始资金):向量化 CAGR +5.48% vs 整书 e2e CAGR +3.83%,gap **−165bps/年**,verdict=ok——
干净但救不了已被研究闸判死的候选;股腿+因果滚动 beta 期指 overlay 组合 Sharpe 0.82(扣~1bp 期指
佣金后 0.80),同属未过闸的诊断数字,不是 confirmed 结果。判决与①③互证:合成代理猜贴水 vs 真实
期指数据,两条独立证据都指向同一处死——不是猜错了贴水,是这条对冲线本身撑不起统计显著性,且与
下方「归因判决」(sleeve 收益本质是 size 风险溢价、非选股 skill)一致——对冲掉市场 beta 救不了
一本主要暴露在另一个未对冲风险因子(size)上的书。详见
`research/rejected/zz1000_futures_hedge.md`,ledger family `cn_zz1000_futures_hedge`。

### size 归因体检(2026-07-11):微盘 sleeve 的钱是 size 溢价,还是选股?

F1 暴露扩充(PR #202,`size` 进风险模型)解锁的**防自欺**追问:一个"买最小市值那一头"的 sleeve,赚的钱究竟是**收割 size 溢价**(factor)还是**选股技能**(specific)?若 size 因子占 PnL 大头,衰减监控对象就该是 **size 溢价本身**,不是选股 alpha。方法 = `style_exposures(size=True)` 建含 size 的风险模型 → `FactorModel.fit` → 构造微盘 sleeve(月度调仓、取当日市值最小档等权做多)→ `attribute_pnl` 拆 factor/specific(纯复用已测原语,`research/size_attribution_e2e.py`,核心 `size_attribution()` 是 market-agnostic 的)。

**美股 SP500 PIT 微盘 analog(方法验真跑,数字不作干净结论)**(底 10% 市值,41 名/期中位、180 次月度调仓,2010-01-01→2024-12-31):sleeve 累计 +272.8%,拆开看 size 因子 −77.4%(size_share −28%),收益来自市场 beta(+185%)+ specific(+129%),short_reversal −105% 次大拖累。**这些数字仅证明 harness 端到端跑通,不是关于 size 溢价的干净结论——见下两条硬边界。**

**幸存者偏差(自查发现,2026-07-11,用户指出后量化)**:sleeve 按市值(= price * shares)排序选股,而 shares 静态表来自 Yahoo(今天),已退市/被并购/破产的老票 Yahoo 多已清除。实测 shares 覆盖 **仍在册 survivors 97%(506 名) vs 已离开指数 leavers 32%(307 名)**——~⅔ 离开指数的名字(尤其死掉的)**选不进 sleeve**(缺 shares 算不出市值),所以 sleeve 系统性排除了 loser,**+272.8% / specific +129% 被向上偏**。注意偏差**只从 sleeve 选股这一环进**:价格/universe 一侧是干净的(`sp500_close_panel` 幸存者无偏 PIT、EODHD 有退市价史、逐日遮罩),偏在"选股需要 shares 而死票没 shares"。本沙箱无幸存者无偏的 US 市值源(Yahoo 清死票、EODHD fundamentals 403),**US analog 无法就地修成幸存者无偏**。

**第二条硬边界**:SP500 底 decile 是**小/中盘**(最小成员仍 ~$3-10B),非绝对微盘;size 溢价的符号/量级本就是 universe×era 特定的(2010-2024 美股 mega-cap 主导、小盘跑输是 stylized fact)。

**净结论**:①**体检方法(harness `size_attribution`,market-agnostic,复用已测原语)端到端验真、可复用**——这是本轮真正交付;②US analog 的水平/归因数**因幸存者偏差 + 非真微盘,不构成 size 溢价的干净判断**;③**干净判断的正确出处 = fornax zz1000**(jqdata `cn_panel.valuation('market_cap')` 是幸存者无偏 PIT 市值,喂 `size_attribution(close, market_cap)` 即得),且 A股小盘效应远强、zz1000 是真微盘,**size_share 大概率主导(与美股相反)**——挂 fornax follow-up。与 2026-07-04「regime 依赖方向性微盘多头」窗口诊断互补。教训:**防自欺的工具自己也会被幸存者偏差自欺——选股环节的数据覆盖不对称是隐蔽入口。**

### zz1000 归因判决(2026-07-12,fornax jqdata 真跑):微盘 sleeve = 纯 size 赌注,+358% "specific" 是幻觉

fornax 上跑通(`cn_panel("zz1000")` 幸存者无偏 PIT 市值/估值,2781 名,2014-11→2026-06,底 10% 市值等权月度 sleeve,10 因子 Barra-CNE5-lite:momentum/short_reversal/volatility/beta/market/size/nonlinear_size/value(B/P)/earnings_yield/liquidity(turnover))。**四个假设被自己的测试逐一推翻,最后钉死真相**:

1. **不是 size 溢价收割** —— 线性 size 是 **−228%** 大拖累(反直觉)。
2. **不是壳价值**(Lee-Qu-Shen 2017:A股小盘溢价多是借壳期权,2016-17 注册制改革该杀之)—— regime 测试:specific **2017 前 +134% / 后 +224%**,逐年 2015 +105 后每年稳定 **+14~37%,改革后没崩**。壳价值假说被否。
3. **不是选股 skill** —— sleeve 机械、100 只等权,真 idiosyncratic 会被分散掉,可 specific 是 +358% 的**系统性**残差。
4. **不是非线性 size 曲率** —— 加了 Barra NLS(本轮实现)只吸走 **−15pp**。
5. **是「残差 size」——size-decile sweep 一锤定音**:sleeve 换成每个市值十分位,specific 从最小档 **+359%** 单调滑到最大档 **−369%**,与 size 因子(−228→+233)**跨分位 corr≈−0.99 完美镜像**。

**真相**:A股 size-收益曲线**极度非线性**,线性 size 因子(即便加三次方 NLS)拟合不了,把一个 size 赌注人为劈成「size 因子 −228」+「size 形状的 specific +358」,合起来 ≈ **+130% 净小盘溢价**。**zz1000 sleeve 赚的钱全是 size,零 skill**;+358% "specific" 是尺子刻度不准的假象。这是**真实、持续(扛过 IPO 改革)、但机械/容量受限/会崩(2015)的风险溢价,不是 alpha**——和「regime 依赖方向性微盘多头」钉死。证据图(交互 dataviz,decile 镜像 + 逐年持续性):本轮 artifact。

### 收干净 specific 的完整答案(2026-07-12 续):镜头错了,不是因子不够 —— 时序 spanning

目标是「把 specific 收干净、维度找齐」。逐族加横截面因子做了一整轮 teardown(fornax 真跑):+非参 size(市值 decile 哑变量)+申万一级行业 +成长/杠杆/盈利/股息 +低价/彩票微结构——**横截面 R² 8.9%→23.9%(行业是大跳 8.9→22.5,真缺的维度)**,但**微盘 sleeve 的 specific 纹丝不动(始终 ~+350%,decile sweep corr 恒 −0.97)**。去 market 截距用干净 decile 哑变量也不塌。**结论:问题不在因子集,在归因镜头。**

- **横截面 Barra(`attribute_pnl`)对尾部集中策略系统性自欺**:OLS 横截面因子收益用全体名字等权拟合,吸不掉极端 size 尾部,小盘共同溢价漏进最小名字的 specific。
- **时序 Fama-French(`spanning_regression`,本轮新增工具)才是对的镜头**:sleeve 日收益回归在因子*收益*上——**R²≈95%**,sleeve = **MKT(β0.89)+SMB(β0.52)+ 深微盘尾部(bottom10−bottom30,β0.58,t26)** 的杠杆组合;**扣 30bps 成本后 α +3.2%/t 1.93 ⇒ SPANNED**(残差不显著)。残差 α 每加一层更极端 size 切片就缩一块——**size all the way down / 自相似**:永远能定义更极端尾部,残差永远是「下一层 size」,不是选股 skill(sleeve 机械等权、根本不选股)。收据 `research/spanning_zz1000.py`(须 fornax)。

**方法学教训(本项目沉淀)**:①**大而系统的 specific 首先是「归因镜头选错 / 因子集不全」的信号,不是 skill 证据**;要证 skill,先过时序 spanning 回归 + 扣成本 + OOS/DSR。②对**集中在某特征极端**的策略,横截面 Barra 归因把 pervasive 因子溢价误记成 specific——必须用**时序 spanning**(`spanning_regression`)判是否被因子解释。③decile/分桶 sweep 是判「残差 X vs 真 idio」的决定性诊断(残差单调于 X ⇒ 残差就是 X)。**F1/F3 收获**:非线性 size(Barra NLS,已落地)+ 时序 spanning 工具(已落地)+ 非参 `size_decile` 横截面清洁器(票 `qs-e2j`,可选:`style_exposures(size_decile=True)` / yaml `risk.size_decile`;判 skill 仍用 spanning)。

## ⏳ Lead / 待验(经济上和已死价量不同的轴)

| 方向 | 为什么是 lead | 数据 |
|---|---|---|
| **特异 alpha via F1-F5** | 死亡地图反复显示"alpha"多是裹糖衣的 beta;用风险模型剥因子、只留 specific | `quant.risk`(已落地),见 [因子风险与特异 alpha](deep/factor-risk-and-idiosyncratic-alpha.md) |
| **qlib alpha 挖矿实验室** | 隔离环境系统化挖因子(算子搜索/表达式),独立于手搓 | 见 [qlib 挖矿实验室](deep/qlib-alpha-lab.md)(2026-07-04 起) |
| **CN 慢信息下一扇门** | 基本面假设已全灭(见下),唯一没试的慢信息是**分析师预期 / 更细粒度事件** | data-gated(fornax 暂无) |

> **注意:PEAD 不再是 lead(2026-07-04 更正)**:早期"PEAD 净利同比 0.74 是最强 A股 lead"是 `cn_ashare.fundamental()` 的 row-pick bug(~3% 覆盖率)artifact。修 bug 后干净重跑:LEVEL 超额 **+0.35 @20bps(REJECT,<0.5)**、ACCEL 噪音、事件窗 60d **−0.08**。**PEAD 线封存**——根因是**没有分析师预期数据,yoy 是太弱的惊喜代理**;A股所有基本面假设(PEAD/ROE/quality/value)在干净数据上**全 REJECT**。慢信息在 CN 只剩分析师预期/细事件这扇 data-gated 的门。

## 2026-07-31(晚)· 反事实:没有闸门我们会上线什么?以及闸门漏掉了什么

脚本 `research/counterfactual_no_gates.py`。问题是「422 REJECT / 15 PASS,到底是研究没产出,
还是过滤器在干活」—— 从外面看这两件事一模一样,从 ledger 里面看可以分开。

### 闸门确实拦住了东西:20 个方向里 18 个是假的

朴素规则(每个方向取最好一行,Sharpe ≥ 0.8 就部署)会上线 **20/141 个方向**。逐条尸检:

| 死因 | 条数 | 最刺眼的例子 |
|---|---|---|
| 多重检验 | 9 | `vault_tsfresh` 0.871 —— 在 **3088 次**累计试验之上 |
| 杠杆化 beta | 5 | `vrp_multihorizon_realvol` 0.987,IR **+0.034**、beta 0.70 |
| **根本就是对照臂** | 4 | `overnight_anom_ts_etf` 1.314 —— 它是 benchmark 本身 |
| 未被标记为假 | 2 | 见下,经不起看 |

`overnight_anom_ts_etf` 那条尤其值得记:它既是**对照臂**又是**零成本臂**,而同一策略在实测
2.8bps 成本下是 **−0.002**。没有闸门的话,这就是记分板头条、也是最可能被推上线的一条。

### 但闸门漏掉的那半边更值得担心

15 条 PASS 里:**13 条没有记录样本跨度**、**9 条没有声明对照**。也就是说,对本仓大多数「成功」,
你**无法检验**它的样本够不够长,或它有没有打赢自己该打赢的东西。

后果是具体可指的:**「raw 腿打赢自己的 overlay」正是别处 REJECT 的理由**
(`macro_vol_target_SPX`、`macro_vol_target_momentum` 都因此被拒),但同一形状在两个 family 过了:

```
macro_vol_target    raw +0.785 > overlay +0.782 / +0.767   声明对照: 否
mvt_mom             raw +0.900 > overlay +0.879 / +0.854   声明对照: 否
```

**它们不是通过了闸,是绕过了闸,而绕过的方式只是「没声明 `benchmark=`」。** 另有两条 PASS 的
Sharpe 是 **0.102 / 0.189**,只因基准是 0.087 才过 —— ΔSharpe 过闸不等于绝对水平可部署。

⇒ **结论不是「闸门太严所以没有 alpha」,而是「闸门抓到的都是真的假货,而它没抓到的地方正好是
它没被调用的地方」。** 修法是让 opt-in 变强制(票 **qs-tuyo**,P1),不是放松判据。

## 2026-07-31(下午)· fornax 同步 main 后完整重跑:数字全面变差,并暴露两个账本缺陷

fornax 此前落后 **53 个提交**(缺融资费 #613、尾部闸 #614、arms 纪律、tearsheet 列)。
同步 main + 合入 #615 后重跑,结论:**旧结果不是"稍微乐观",是用另一套闸算的**。

### 1 · 两台机器的 ledger 曾有 18 行内容冲突

`sync_ledger.sh --dry-run`:369 行一致、**18 行冲突**。逐行核对后发现方向**不是单向的**:

- **16 行 fornax 是旧 schema**(完全没有 `ts_*` 列)⇒ 本地更新。典型:`e2e_buy_hold`
  本地 sharpe 0.8076 / 累计试验 **12**,fornax 0.8178 / 累计试验 **6** —— fornax 的累计试验数
  只有本地一半,**在 fornax 上跑实验会面对一个更低的闸**;
- **2 行 fornax 更新**(Sharpe 完全相同,但 fornax 多出 `arm`/`ts_financing_rate`/`ts_net_exposure`)。

同步工具**刻意只检测不解决**,所以按「谁带当前 schema 谁更新」这条**可验证**的判据双向解决,
最终 **437 行完全一致、0 冲突**。教训:半同步 = 少收费,而少收费是**静默**的。

### 2 · pod H 在当前闸上重跑:每一条臂都更差

| 臂 | 旧 5折 OOS | **新 5折 OOS** |
|---|---|---|
| putwrite_covered | 1.05 | **0.86** |
| **short_strangle_dh**(headline) | −0.22 | **−0.68** |
| short_strangle_tailhedged | −0.60 | **−1.43** |
| vrp_conditional | +0.62 | **−0.19** |
| long_vol(符号检查) | −0.46 | −0.63 |

判决仍 REJECT 且更彻底:`vrp_conditional` 由正转负,自判理由多了一条
「**cost wall:只在近乎零价差的虚构里赚钱**」。**上午那条"纯方差收割是负的"结论不但成立,而且
之前还被低估了。**

### 3 · qs-rl86 已修:45 次搜索入账 —— 而这立刻暴露了 qs-e6wi

`promote_scratch` 把 pod 的 46 行导入 canonical(正规、幂等、不覆盖):

    cn_option_var_harvest 累计试验 0 -> 45

但同时:**`sr_std = 17.577`,基准 `expected_max_sharpe = 39.30`** —— 任何 CN 期权实验都永远过不了。
根因是一行 **`podH_long_vol_p0.15_pessimistic = −118.22`**:pod 自己标了 `ruined: True`,
那不是策略测量,是**净值被打到接近零后除以近零波动**的伪数。

**我没有删这一行。** 删它会**降低**闸,那是纪律最禁止的方向,也会开「结果难看就删证据」的口子。
这是方法学缺陷,该修在 `family_history` 算 `sr_std` 的地方(排除爆仓 book / 稳健估计 /
拒写 |Sharpe|>阈值 并记为 DEGENERATE),票 **qs-e6wi**(P1)。

### 4 · CN 期货 carry 重跑:Sharpe 没变,闸变高了

| 路径 | Sharpe@5bps | dsr 旧→新 | 有效试验 旧→新 |
|---|---|---|---|
| hist2005 | 0.665 | 0.832 → **0.000** | 5 → 8 |
| oi_slope | −1.460 | ~0 → 0.000 | 6 → 9 |
| tranche4 | **1.150** | 0.153 → **0.061** | 7 → 10 |

**Sharpe 几乎不变**(美元中性书净敞口≈0,融资费不咬 —— 这是对 #613 的一次正面验证:
它只该咬有净敞口的书)。变的是闸:family 现在 `sr_std=1.080`、基准 **1.700**,而最好的
tranche4 是 1.150。**它不是被自己的表现杀死的,是被同 family 里一条定义完全不同的失败路径
(`oi_slope` −1.46)撑大的离散度杀死的** —— qs-e6wi 的较轻同构,亦即 qs-pg3r 记的机制。

## 2026-07-31 · EODHD 死了,jqdata 比记录的富得多,卖波「没数据」的说法要更正

完整清单见 [EODHD 与 jqdata:实测清单](reference/cn-and-eodhd-data-inventory.md)。

**EODHD:key 已失效。** 23 条路由全部 401,**包括 `/api/eod`** —— 那是基线缓存的构建者,也是这次
探测的控制臂。控制臂失败 ⇒ 结论不是「这些路由没订阅」而是 key 本身不再有效;仓内 adapter 复现同样
的 401,排除了写法问题。⚠️ **该 key 在异常消息里连同 URL 明文出现过,须轮换**(票 qs-08h7)——
`requests` 的 `HTTPError` 会原样带上请求 URL,而 EODHD 用 query string 传 token。
**还剩**:本地 `.baseline_cache` 的 90 只美股 × 22.5 年,全新鲜;**断了**:扩 universe、继续刷新、
退市全集。

**jqdata:六层从未被任何实验碰过,而且闸比 IB 低一个量级。** 逐层实测跨度并换算成「能确认的最高
Sharpe」后:`member_rank` / `billboard` / `index_daily` / `continuous` 都是 **21.5 年 ⇒ 闸 0.355**,
`mtss` 16.3y ⇒ 0.408,`locked_shares` 18.0y ⇒ 0.388,`call_auction` 10.5y ⇒ 0.508。
对照 IB 期货 2.85 年 ⇒ 闸 1.285。**瓶颈在这里不是长度。**

### 更正:卖波不是「没数据」,是**测过而且是负的**

我在 7-30 那条里写「卖波是唯一效应量够大的溢价,只是没数据」。**这个说法不准确。**
`research/pods/podH_cn_option_varharvest` 已经在 **11.4 年 CN 指数期权**上跑完五臂,用了诚实的
保证金分母和逐档期权成本:

- headline `short_strangle_dh`(delta 对冲短宽跨 = 真正的纯方差收割):**5 折 OOS −0.22、
  最差折 −0.70、悲观成本档 −1.25 ⇒ REJECT**;
- `long_vol` 反向检查也是负的 ⇒ 吃掉边际的是**成本**不是方向;
- 唯一好看的 `putwrite_covered`(1.05)与买入持有**相关 0.818**、超额仅 +0.152 —— 又是 beta;
- 50ETF 上 **mean VRP 实测 −0.013**。

这**不能**外推到美股 SPX(CN 期权散户主导)。但准确措辞是:**在我们唯一测得到的地方,可交易的
纯粹卖波形态在真实成本下是负的。** OPRA 订阅仍是一个可买的选项,但它买的是「换一个市场再问一次」,
不是「第一次能问」。

⚠️ 而且 pod H 那 **45 次搜索一行都没进 canonical ledger**(票 qs-rl86,P1)。同类的
`margin_flow`/`billboard_flow`/`earnings_preannouncement`/`relief_gated_rotation`/`cn_vrp_overlay`
都有 idea 页或 pod 却零 ledger 行。累计计费挂在 family 上,**搜索发生了却没计费 ⇒ 后来者继承一个
过低的闸**,而且是无意绕过的,比故意的更难发现。

### 新实验:`member_rank` 首次使用,预注册方向被证否

会员持仓排名(每日 × 逐合约 × 逐会员,每年 200 万行,21.5 年)此前 387 条判决无一触及。
预注册在跑之前定死:信号 =(多头排名持仓 − 空头排名持仓)/ 总持仓,横截面三分位多空、美元中性、
**权重持有 21 根**、5bps、方向 = **跟随会员**,镜像声明为**符号检查不是第二候选**。

```
预注册臂(跟随会员) : REJECT   净 Sharpe −0.790   评分 2611 根(10.7y)  闸 0.661
符号检查(反向)      :          Sharpe +0.253   —— 未过闸,故意的
```

**预注册方向被证否:会员持仓的聚合倾斜在这个样本上是反向指标。** 但在预注册了相反方向之后拿
+0.253 当发现,就是一次没人计费的第二轮搜索;而且它**本来就低于这层 0.661 的实际闸**,即使不守
纪律也过不了。记为「一个待预注册的假设」,不是结果。

## 2026-07-30 · 「20% 年化」的裁决:目标不是不可达,是达不到得比加杠杆的 beta 更好

**先把问题改写成可判定的形式。** 「找一个年化 20% 的策略」单独看不可判定 —— 任何正 edge 加够
杠杆都到得了 20%,任何 edge 加够杠杆也都到得了归零。只有写成本仓真正测量的两个坐标才有答案:

> 要拿到超额 R,在 Sharpe S 下就必须跑在 vol = R / S;而跑在 vol 上,回撤按 vol 成比例放大。

这立刻给出唯一诚实的参照系:**纯买入持有(付真实成本)在 ledger 里就是 `e2e_buy_hold`,
Sharpe 0.808**,加 **1.46 倍**杠杆即达 20% —— 代价是 **49.2% 回撤**。所以问题从来不是「能不能到
20%」,而是「有没有东西比这个更好」。

`research/target_20pct_feasibility.py` 把 ledger 里每个家族的**实测** vol / 最大回撤 / Sharpe
逐条换算(融资按 harness 同一条时变 UST3M 序列计,均值 1.716%),筛子逐层收:

| 筛子 | 剩余家族 |
|---|---|
| 加杠杆后到得了 20% | 9 |
| … 且 Sharpe 是其**自身样本长度**能确认的 | 3 |
| … 且加杠杆后回撤 ≤ 40% | 1 |
| … 且相对自身对照的**信息比 > 0.2** | **0** |
| … 且回撤浅于加杠杆的买入持有 | **0** |

反过来读同一件事:**回撤压在 25% 内要 Sharpe ≥ 1.39;压在 40% 内要 ≥ 0.87**(ledger 的
回撤/波动中位比 1.90)。而本仓最好的**可交易、付真实成本、非 beta** 测量是 **0.590**
(tradable trend,换手 bug 修复后)。差距不是一点点。

**中途被自己否掉的一个结论。** 第一版筛出了「唯一幸存者」`vrp_multihorizon_realvol`
(Sharpe 0.987、11.3 年、回撤 19.5%、1.42 倍到 20%)。查下去它**不是独立策略**:是 overlay,
`ts_beta = 0.702`、与基准相关 0.838,对照臂就是买入持有的 0.808,**信息比只有 0.034**,
`overlay_net_gain` 闸 FAIL。0.987 里约七成是股票 beta,给它加杠杆等于给 beta 加杠杆。
脚本因此改成按**信息比**而非原始 Sharpe 排序,并显式排除 `arm="control"`。
第一版还错把一批 `_c0`(**零成本**对照臂)当参照系,得出「要打败 18.4% 回撤」——
那是个没人能交易的世界;参照系已改回付真实成本的买入持有。

**顺带暴露的一件事:这个窗口连「持有股票有用」都确认不了。** `e2e_buy_hold` 自己的
`deflated_sharpe` 也是 FAIL —— 11.3 年、该家族累计试验数下,闸要 0.983,它只有 0.808。
这不是闸太严,是 11.3 年就是不够。

**参照系本身的限定条件,必须一起说。** `e2e_buy_hold` 测的窗口是 **2015-05 → 2026-07**,
那是股票异常好的十一年(未含 2008)。所以「1.46 倍杠杆到 20%」和「49.2% 回撤」**两个数都偏
乐观** —— 换个更长的窗口,买入持有的 Sharpe 会更低(需要更多杠杆)、最大回撤会更深。
这个偏差的方向对候选策略是**不利**的:参照系被抬高了,而候选仍然一个都没打过它。
换句话说,「0 个打得过加杠杆的 beta」这个结论在更诚实的参照系下只会更稳,不会翻转;
但「20% 只要 1.46 倍杠杆」这句**不能**当成对未来的报价。

### IBKR:四轮探测 + 完整存档

详见 [IBKR 数据能力(实测)](reference/ibkr-data-capabilities.md)。两条要点:

- **期权是权限问题,不是能力问题**。合约解析完全正常,失败的是 entitlement
  (`No market data permissions for AMEX OPT`)。区分证据是报错本身:不存在的合约答
  `No security definition has been found`。所以卖波这条轴是**一个可购买的订阅**,不是死路 ——
  而它正是唯一有文献支撑落在所需 Sharpe 区间的溢价类。
- **期货够宽但太短**。IB 只保留约**两年**的到期合约定义,拼接出的连续序列最远回到
  **2023-09-29(约 2.85 年)**。而 2.85 年的闸是 **Sharpe 1.285**,**高于** 20% 目标本身对应的
  1.18 —— 这份数据**即使目标是真的也确认不了它**,只能确认比目标更好的东西。

**存档**落在 gitignore 的缓存(`.baseline_cache/ib`,不入库):A 层 18 个跨资产 ETF × 20 年
`ADJUSTED_LAST` 总回报;B 层 17 个期货品种(股指/利率/能源/金属/农产品/外汇)全部在留合约。

### 期货截面 carry:0.675 是个**能源赌注**,不是截面溢价

B 层拉完(**334/335 次拉取有数据**,17 品种 × 316 张合约)之后跑的唯一实验
(`research/ib_futures_carry_effect_size.py`,family `futures_xs_carry`,如实过 `run_experiment`
计费)。前端到次月的年化期限斜率排序,多前 4 空后 4,周频持有,3bps:

```
verdict: REJECT   net Sharpe +0.675
  评分跨度 365 根(2.89 年面板里的 1.45 年)⇒ 实际闸 1.805
  年化换手 34.5×  @3bps
```

**注意闸是 1.805 不是 1.275。** 我第一版打印的是**面板长度**对应的闸,而 purged CV + embargo
只评分约一半面板 —— 少报了 **0.53 个 Sharpe**。「面板跨度 ≠ 评分跨度」这条已经在本仓咬过一次,
脚本现在直接从刚写入的 ledger 行读 `ts_n_obs`,不再自己重推。

0.675 是本仓**可交易 · 付真实成本 · 非 beta** 的点估计里**最高的**(此前最好 0.590)。
但对**同一本书、同一套权重**做归因(纯拆分,不是新搜索)之后它塌了:

| 板块 | 年化贡献 | 占总额 |
|---|---|---|
| **energy** | **+10.79%** | **137.1%** |
| equity | +1.04% | 13.2% |
| metals | +0.36% | 4.6% |
| rates | +0.21% | 2.7% |
| fx | −0.43% | −5.5% |
| **ags** | **−4.10%** | **−52.0%** |

**把两条能源腿的 PnL 拿掉,同一本书的 Sharpe 从 +0.387 变成 −0.257。** NG 一个品种贡献
+7.45%(全书 +7.87%)。所以这不是「17 个品种的截面 carry」,是**一个 2 品种的能源头寸,
按 17 品种的规模在下注**。

而且 2.89 年样本下 Sharpe 估计的标准误约 **0.59**,95% 区间大致 [−0.77, +1.54] ——
**连头条数字本身都和零区分不开**。

这条的诚实措辞是:**长度问题在这里是次要的**。更长的样本会立住那个能源赌注,不会立住这本书
声称在收的溢价。写成「carry 差 7.4 年就能过闸」是把两件事混为一谈,第一版脚本的提示就这么写了,
已改。

A 层的用途是**跨供应商复核而非新 alpha**,并且已经跑完:收益率相关性 0.996–1.000,
**12 个月趋势信号一致率 99.96%–100%**。两家供应商在个别日(多为 2006–2007 复权口径差异)
不一致,但**从不给出相反方向**。所以 0.590 不是供应商脆弱的产物 —— 这消除了一个疑虑,
不是发现了一个机会。

## 2026-07-29 · 研究战役:先体检工具,再重判历史,最后才做新实验

**起点是死因分析,不是新因子。** 384 条判决里 353 REJECT,而 **331 个死在同一道闸
(`deflated_sharpe`)**;近失名单的 `dsr_prob` 密集在 0.75–0.95,PASS 侧是 0.954–0.990。
结论:本项目的约束**不是「没信号」,是「每单位搜索的统计证据不足」**。

把闸门对样本长度反解(新增 `quant.experiment.stats.minimum_gate_length`)后,一张表解释了整本
死亡地图 —— **13 年窗口在 12 次搜索下要求 Sharpe 0.92,40 年只要 0.52**。项目一直在 13–19 年
窗口上研究,于是实际在要求每条 sleeve 拿出 0.9–1.0;而正典 CTA/carry/value 的真实效应量是
0.3–0.6。**闸门没错,是样本配不上要找的效应量。** `research/dsr_frontier_scan.py` 把 137 个家族
分成 sample-bound / discipline-bound / signal-bound = **5 / 22 / 97**;中位 REJECT 家族按实际
搜索量需要 49.7 年、预注册只需 24.4 年(2.0×)——**纪律比数据更值钱**。

**体检查出三个缺陷,每个都先量代价再动手(详见 [研究战役 playbook](guides/research-campaign-playbook.md))**:

1. **DSR 在非日频失去校准**(qs-jniu):PSR 用硬编码 `√252` 反年化而闸门按 market 日历年化,
   `sr = 1.1×bench` 时 daily 报 0.5625(正确)、**1min 报 0.9990** —— 分钟频的多重检验 haircut
   实质失效。历史判决**零位移**(逐行核对 384 行,无一跨 0.95)。
2. **对照臂冒充家族成果**(qs-9fp2):**8 个家族的最佳一行就是它自己的对照;31 个 PASS 里 7 行
   本身是基准;六族策略臂打不过自己声明的对照却全记 PASS** —— 而 `high52w_timing` 的思路闸原文
   就写着「必须打败 MA200」。根因第二层:`overlay_net_gain_gate` 早就建对了却留成 opt-in,它要治
   的两个脚本一个都没接上。**判据写在注释或 print 里,不等于写给机器。**
3. **判决写进 per-worktree 的退役路径**(qs-z9pd / qs-q3dn):81 个脚本没跟着 ADR-0009 改,判决
   随 worktree 被删而消失;另有 24 个脚本手抄同一段读盘循环,数据路径一搬集体
   `FileNotFoundError`。

**重判(修好闸之后的第一批诚实判决)——全部 REJECT:**

| 家族 | 对照 | 策略臂 | 新判决 |
| --- | --- | --- | --- |
| macro_vol_target_SPX | raw 0.81 | reactive 0.77 / macro_vt 0.78 | REJECT |
| macro_vol_target_momentum | raw 0.95 | 0.92 / 0.94 | REJECT |
| macro_overlay | raw 0.95 | de-risk0.5 0.95 / 0.0 0.86 | REJECT |
| vrp_timing | buy_hold 0.81 | 0.82 / 0.83 | REJECT |
| high52w_timing | MA200 0.85 | 0.79 / 0.74 | REJECT |

**一致结论:macro/vol overlay 簇是降险工具,不是 alpha 工具** —— ΔSharpe ∈ [−0.09, +0.02],
ΔMaxDD **+7…+18pt**(COVID −8.0% → −2.9%)。对用杠杆的 propshop 有用,但不该记成 Sharpe PASS。
**一轮战役让 PASS 计数下降是健康的:研究的产出是「我们究竟知道什么」。**

**数据面审计:T 在哪里。** 美股个股中位历史只有 **8 年**(87,142 只);T 最长的是 INDX
(1927 起,244 条 ≥30y)、GBOND(1980 起)、FOREX(1971 起,中位 29 年)。而**每一个多资产/宏观
实验都跑在 Yahoo ETF 或 2000–2010 起的短窗上**,1927 年起的指数 archived 却从未进过研究 ——
**这是项目最大的未拉杠杆**。

**新实验(唯一一个):[跨资产时序动量](ideas/cross-asset-trend.md)。** 预注册单一规格
(MOP-2012 原文、零参数搜索、`n_trials=1`),十一个市场一国一支、≥35 年、最长历史胜出,
**OOS 53.2 年**:Sharpe **+0.606**(扣 1.28%/yr 融资后 **+0.421**,闸门要求 0.297),
beta 0.24 / alpha Sharpe 0.64,DSR P=1.00 → **研究闸 PASS**。它同时**解释了此前那行
Sharpe 0.139 的 REJECT**:那次用 12 只 ETF、2007–2025 共 19 年,而 19 年窗口在 12 次搜索下要求
0.76 —— **那个 REJECT 关于信号什么都没说,只说了样本太短**。

**但十年分解才是结论**:1980s **1.45** / 1990s 0.92 / 2000s 0.61 / **2010s −0.11** / 2020s 0.35
——过去 16 年加权约 **0.08**。一个靠 1980–2010 撑起全样本 PASS 的策略不是 2026 年的策略。判决:
研究闸 PASS,**不作独立 sleeve 进 dry-run**;而「保留为 book 组件」这条退路也已实测否掉 ——
同面板唯一另一条腿(横截面国别动量)与它 **corr 0.4601**,50/50 混合 Sharpe 0.666 vs 趋势单独
0.663(**+0.003**,毛口径)。**没有第二条足够正交的腿可以和它拼**,这是本项目「分散作为解法」的
第三次独立证否。**定案触发条件已写明**:
2010s 的负值须被一个**事前可观测**的状态变量解释且该状态在 2020s 已反转,否则永久降级为
「历史现象」。

**教训(已进 playbook)**:① 动手前先算「这个方向要多少年 × 多少次搜索才可能被证实」,超过手上
历史的实验不要做;② 宽扫 + 诚实 `n_trials` 会把门槛抬到数据买不起(386 trials 在 SR 0.85 上要
29.5 年);③ 全样本 PASS ≠ 可部署,长样本买的是「溢价是否存在」而非「现在还能不能收」。


### 更正 + 新发现:ledger 的旗舰头条(c0 零成本臂)与 #522 已作出的裁决矛盾(qs-pg3r)

**先更正**:overnight_etf 的 true-cost 双闸 REJECT **不是本轮的发现** —— 它早在
`21012fe0`(PR #522 / 票 qs-z2m8,as_of 2026-07-13)就已裁决并提交,
`research/paper_track/overnight_etf/truecost_adjudication.txt` 原文就写着
「prior c0 PASS does not survive measured cost」。本轮只是**复现**了它,数字逐项一致
(Sharpe +1.04 / live +0.40 / drift −2.09%/yr / n_eff 146)。

**真正新的是这条矛盾**:那份裁决已存在一年多的三分之一,而 **ledger 与 scoreboard 至今仍把
`overnight_anom_ts_etf_w40_c0`(零成本臂,Sharpe 1.167)当作这个 family 的 PASS 头条** ——
带成本的两个臂在 ledger 里本来就是 REJECT(`n_eff` 146/148)。也就是说**死亡地图的头条与已作出
的裁决直接矛盾**,而本轮 Phase 0 清点「31 个 PASS」时读到的正是这个过期头条。这是 qs-9fp2 那条
病(异质臂冒充家族成果)的第三次咬人。

逐成本档的数字(本轮复现):

| 成本档(单边) | 0 bps | aggressive 0.6 | **central 2.8** | 5 bps | 10 bps |
| --- | --- | --- | --- | --- | --- |
| Sharpe | **+1.167** | +1.042 | **−0.002** | −1.171 | −3.486 |

**完美单调,盈亏平衡成本 ≈ 2.8 bps/side —— 恰好等于 `cost_profile` 的 `us.stock` central 档。**
也就是说 ledger 里那行旗舰 PASS 是一个**零成本回测**,而在实测成本下 Sharpe ≈ 0。paper track
侧一致:live Sharpe **+0.40** vs paper 0.71(decay −0.30,drift −2.09%/yr)。判决
`confirmed=False`。**这条结论不需要任何统计争论,它就是成本墙。**

三个衍生缺陷(已开票):

1. **零成本臂当了家族头条** —— 与 qs-9fp2 同源(异质臂冒充家族成果);`c0` 应标 `arm="control"`。
2. **`family_history` 的 `sr_std=1.9125` 把不同成本假设当成不同试验**:14 行 Sharpe 从 −3.60 到
   +1.17,而这个跨度是**确定性的成本差异**,不是抽样噪声。它进 `expected_max_sharpe(150, 1.91)`
   后把门槛抬到 ~5.7,任何策略都不可能过。修法是「成本档是不同的东西」(进 family 身份,或离散度
   只在同档内估),**不是调阈值** —— 绝不能为了救结果而放宽。
3. **`sync_ledger.sh` 推到 `~/workspace/zc/.quant/ledger`(守借用机器铁律),而框架读
   `LedgerRoot.canonical()` = `~/.quant/ledger`** —— 两条路径不相交,fornax 上累计计费**恒为 0**
   (首跑实测 `prior_trials=0`,补 `QUANT_LEDGER` 后才变 148)。这是 qs-ldg 的复制通道版本,
   本轮实测发现;两机账本已用 `sync_ledger.sh` 合并(386 行,2 处内容冲突已核对为同判决、
   仅累计计数不同)。

**净结论:本项目当前没有任何 confirmed 的独立 alpha sleeve** —— 这一点 #522 已经裁决,本轮的
贡献是把它**从 scoreboard 上也变成真的**(在此之前记分板还在报 1.167 的 PASS)。

## 2026-07-19 批次(五票闭环)

工程 + 研究各有交付；**REJECT / DATA_GATED 都是合法交付**。

| 票 / PR | 类型 | 结论 | 入口 |
|---|---|---|---|
| qs-oqi [#347](https://github.com/ChiChasesCheese/Quant-Stroller/pull/347) | 工程闸 | overlay 必须比裸基准(ΔSharpe),不能用 DSR-vs-零冒充 | [实验框架](reference/experiment-framework.md) · review `research/reviews/qs-oqi-2026-07-19.md` |
| qs-pkp [#348](https://github.com/ChiChasesCheese/Quant-Stroller/pull/348) | CN 卫生 | PIT 申万一级 + ST 过滤；before/after 均 REJECT 但 Sharpe/MaxDD 改善 | `cn_industry_st_before_after.json` · review `qs-pkp-2026-07-19.md` |
| qs-9o3 [#349](https://github.com/ChiChasesCheese/Quant-Stroller/pull/349) | 策略(阻塞) | US/全球商品 carry **DATA_GATED**(禁伪造 roll) | [美/全球商品 carry](ideas/us-commodity-carry.md) |
| qs-16q [#351](https://github.com/ChiChasesCheese/Quant-Stroller/pull/351) | 策略 | expiry-day 日内：**成本墙过、方向 REJECT** | [Expiry-day](ideas/expiry-day-intraday.md) · ledger `expiry_day_*` |
| qs-07y [#353](https://github.com/ChiChasesCheese/Quant-Stroller/pull/353) | ledger | 股东户数 REJECT 正式入账(叙事早在 qs-h4s) | [股东户数](ideas/cn-shareholder-count.md) · ledger `podG_*_cn_shareholder` |

## 2026-07-20 · 新闸门链 e2e(票 qs-jms):scout 三候选复核,全 REJECT

> **⚠️ 本条的推理已被同日 qs-5cu 更正(判决不变,理由作废)——先读下一节再引用本节数字。**
> 下表那三个负 Sharpe 是**未对冲的做空 beta**造成的构建 artifact,不是"信号已死"的证据。

用 #368–#373 新工具(`cpcv_pbo`/`roll_spread` 等)在 survivorship-free PIT S&P500
(2010→2026,含退市票 + ADV≥$5M 流动性掩码)把 SCOUT_INBOX C8/C7/C3 走完整验尸链;
诚实 n_trials=12(判决 run 有效计费 16)。**三方向 12 配置全部负 Sharpe**,与
2026-07-09 死亡地图同判:

| 候选 | best net Sharpe | CSCV / CPCV pbo | 判决 |
|---|---|---|---|
| C8 52w-high(anchor 126/frac 0.2) | −0.098 | 0.72 / 0.67 | REJECT(DSR p=0.018) |
| C7 BAB 简化版(lb 252/frac 0.1) | −0.356 | 0.28 / 0.33 | REJECT(DSR p=0.002) |
| C3 low-vol(lb 126/frac 0.2) | −0.356 | 0.85 / 0.80 | REJECT(DSR p=0.002) |

方法学收获:①**CPCV 与 CSCV 判读一致**(新工具对照通过);②**低 PBO ≠ 有 edge**——
PBO 量选型不稳定,C7 全网格一致地烂所以 pbo 低,照样死;③**日线 Roll 点差对大盘股
不可用**(全 ADV 分位 50–110bps、无梯度、一半窗不 informative = 波动噪音非 bounce,
只作宽上界,不构成对 cost_profile 三档的证伪);④换手 QP/暴露预算压力测试按规则跳过
(负 gross 信号无救)。附带:揪出 raw 面板 8 个复权缺陷名(未复权拆股/spinoff 台阶/
退市垃圾印,已落票)。收据 `research/scout_gate_report.md` +
`scout_gate_qsjms_results.json`,ledger `qsjms_*`。

> 更正:④"负 gross 信号无救"所以跳过阶段 (d) —— 前提不成立,qs-5cu 已补跑,见下节。

## 2026-07-20 · **更正**(票 qs-5cu):qs-jms 的三个 REJECT 理由作废,判决仍是 REJECT

**上一节测的是构建方式,不是信号。** `panel_signal` 建的是**美元**中性账本(Σw=0),
不是 **beta** 中性账本(Σwβ=0);C7 排 −beta、C3 排 −vol、C8 空腿也偏高 beta,于是三本书
实现 beta = **−0.28 / −0.54 / −0.37**。同期等权市场 **+14.10%/yr(Sharpe 0.774)**,
光这段结构性做空 beta 就是 −3.9 / −7.6 / −5.2 %/yr —— **上表的负号几乎全是它**。

用**因果**(严格 ≤ t−1 的滚动 beta / 滚动 3y 重拟合 `FactorModel`)beta 中性构建重测
5 类共 19 个变体后:

| 候选 | 最佳中性构建 | 实现 beta | 毛 Sharpe(全样本) | 净 Sharpe | **OOS Sharpe** | DSR p @N=62 | 判决 |
|---|---|---|---|---|---|---|---|
| C8 52w-high | `factor_budget_cap(0.0)` | −0.10 | **+0.309**(原 −0.041) | +0.248 | **+0.302** | 0.069 | **REJECT** |
| C7 BAB | `fp_bab`(正宗 F-P,腿按 1/β 加杠杆) | +0.11 | **+0.459**(原 −0.303) | +0.452 | **+0.338** | 0.083 | **REJECT(weak-lead)** |
| C3 low-vol | `mkt_overlay`(市场腿对冲) | +0.02 | **+0.410**(原 −0.231) | +0.399 | **+0.109** | 0.021 | **REJECT** |

诚实 n_trials **46 = 12(第一轮)+ 19(本轮变体)+ 15(本轮阶段 d 预算)**;canonical run
写回 `qsjms_*` family 吞并第一轮账本 → **有效 N=62**。`plain` 变体逐位复现 qs-jms
(−0.0978 / −0.3556 / −0.3561),确认差异只来自 beta 处理。

**死因更正:不是"没有信号",也不是成本**(毛 vs 净只差 0.01–0.06 Sharpe),**是量级 +
多重检验** —— +1.5~4.9 %/yr 的毛 alpha、OOS 衰减到 0.11–0.34,在 N=62 的通缩下 p=0.02–0.10
(需 ≥0.95)。**毛残差转正、扛住成本、死在通缩上,依然是干净的 REJECT。**

三条可推广的教训(比判决值钱):

1. **美元中性 ≠ beta 中性。** 因子只要与 beta 相关,等 gross 排序账本就带结构性 beta;
   在 +14%/yr 的样本里它能把任何边际 alpha 的符号翻过去。**今后任何横截面多空判决,
   报 Sharpe 必须同时报实现 beta**,否则读的是 beta 不是 alpha。
2. **不能把 alpha 自己所在的因子中性化掉。** C7 的 alpha ∝ −beta、C3 ∝ −vol,
   `optimize_portfolio(factor_neutral=True)` 一上就把赌注精确投影掉,剩噪音
   (C7 OOS −0.134/换手 17×、C3 −0.662/换手 11×)。**风险排序因子的正确中性化是
   对冲腿或腿加杠杆,不是横截面投影**;而 C8(52w 不是风险因子)反过来,横截面
   `cap_0.0`(0.302)明显优于对冲腿(0.113)。
3. **阶段 (d) 补跑的答案:换手控制救不活边际信号,而且 MV QP 会把 beta 装回去。**
   方向性结论仍成立——`constrained_mean_variance` 默认 `factor_neutral=False`,调用里确实
   没有任何 beta 约束,只有再叠 `factor_budget_cap` 才压得住。

   > ⚠️ **更正(2026-07-21 对抗式审计 + 2026-07-25 qs-6d25 重跑结案):原 γ=1.0 数字已撤回。**
   > 阶段 (d) 的 QP 调用用 `risk_aversion=1.0` 配**日频**协方差(diag≈4e-4)与 O(1) 的横截面
   > z-score alpha,风险项比 alpha 项小约 10⁴ 倍,QP 退化成角点解(复现:C7/C3 median_n_held=2,
   > C8 failed_solves=71)。「Clarabel 数值脆弱」=**误诊**(真因调用方缩放;qs-5qi 护栏已落地)。
   >
   > **qs-6d25 fornax 重跑(γ=1e5,SP500 PIT 4150d×787)**:failed_solves→0–1;C7/C3 净 Sharpe
   > 仍全负(−0.19…−0.57);C8 全样本可达 +0.2…+0.35——**构造压力非 OOS 闸**,不升级存活者。
   > 三候选闸门 REJECT 不变。收据 `research/scout_gate_stage_d_qs6d25.py` +
   > `scout_gate_qs6d25_stage_d.json`。**未写新 ledger 行**(stage (d) 非裁决;n_trials 不另记)。

收据 `research/scout_gate_beta_neutral.py` + `scout_gate_qs5cu_results.json` +
`scout_gate_qs6d25_stage_d.json` + `research/scout_gate_report.md`(末节),ledger `qs5cu_*`(19 变体)+ `qsjms_*`
(3 canonical)。

## 2026-07-21 · NVDA 复权分歧根因判定(票 qs-thq):EODHD 无罪,判决 fornax 三源 live 复现 {#nvda-adj-divergence}

`us_eod` 对账(canonical=eodhd)里 NVDA 是唯一一个**两个独立源同时不一致**(yahoo
ndiv=4、fmp ndiv=156)的标的,多数决把它标成 `canonical_suspects=['NVDA']` ——
表面看像 EODHD 复权错了。用 NVDA 两次真实拆股(**2021-07-20 4:1**、
**2024-06-10 10:1**,公开事实,不依赖任何一个供应商)做独立 ground truth:三源在
两个拆股边界 ±3 天窗口内**全部干净**(`check_split_boundary`,`max|ret|` 分别
0.043/0.036,远低于 20% 的"漏拆股/重复拆股"信号阈值)—— **EODHD 的拆股复权是对
的**,三源在这两次真实拆股上完全一致。

真正的分歧是另一件事:FMP 自己的 `dividend-adjusted` 端点在 **2016-05-13 →
2020-03-13** 这段窗口有一个量级很小(单日 |Δret| 0.2%~0.9%,corr 仍
0.9997)、会自愈的复权惯例漂移(`level_policy_drift`/`dividend_like`),之后
到 2026-07 全程与 EODHD 完全吻合;这个类别**不是 NVDA 独有**——同一张表里
AAPL(171 天)、MSFT(6 天)、JPM(7 天)、T(4 天)、VZ(9 天)、JNJ(3 天)、
WMT(4 天)vs fmp 都是同一量级的小噪音,只是没有第二个源同时踩中而没被多数决
标成 canonical suspect。NVDA vs yahoo 的 4 天分歧(2008/2010,maxΔ 0.35%)是孤立
的、时间上无关的小噪音,恰好和 fmp 那次一起把 NVDA 推过了"2/2 corroborators
fail"的多数决门槛——这是**巧合的双重踩线**,不是 EODHD 真的坏。

对比 MO 的真·复权 bug(Kraft/PMI 分拆污染,corr 崩到 0.60、maxΔ 达 20%)—— 量级
差两个数量级。据此在 `quant.data.reconcile.DomainReconcileReport` 加了
`canonical_suspects_severe()`(corr<0.995 或 maxΔ>5% 才计入多数决),fornax live
重跑(12 标的,2005-2026,`research/xsource_us_eod_reconcile.py --out`)确认:
plain `canonical_suspects=['NVDA']`,**severe = `[]`** —— NVDA 被摘掉,MO 这类真
bug 的判据不受影响(hermetic 测试锁死这一对比)。

**判决:EODHD 无罪,不需要任何隔离/修复;是多数决对"任意 corroborator 越过
0.2% 阈值都算 fail"过于敏感,不看量级**。收据:`research/diagnose_nvda_adj.py`
(`check_split_boundary` + 三源诊断,fornax `--live` 输出见 PR)、
`src/quant/data/reconcile.py`(`check_split_boundary` / `canonical_suspects_severe`)、
hermetic 测试 `tests/data/test_adj_divergence_diagnose.py` +
`tests/data/test_reconcile.py`(18 项新增/改)。

## 2026-07-22 · v0.5 收尾:四个 promoted book 全量过硬化执行环重跑,挖出四层组合级 bug

v0.5 这个 session 落地了六件实盘执行环硬化(qs-6b3 A股手数+成本、qs-jl1 `ProtectionManager`
统一接线、qs-1kr/qs-84th 是 **daily book 调度路径**专属的跨调用持久化、qs-d847 realized-beta
闸、qs-yjt6 post-only/排队成交模型),但四条 `research/paper_track/*/reconcile.txt` 全部产自
硬化**之前**(as_of 2026-06-26~07-15)。本轮把 `us_diversified`/`overnight_etf`/
`zz1000_microcap`/`cn_pead_neutral` 全部重新跑过硬化后的 `LiveEngine → RiskManager →
PaperBroker` 执行环,先说清一个容易搞混的地方:**qs-1kr/qs-84th 是 `scheduler/flows/daily.py`
的 daily book 调度路径专属(TradeDB 跨进程持久化),不碰 `quant.papertrack.run_track`**——
papertrack 自己的权益历史在**同一次 `run_track` 调用内**逐 tick 累积,这条是 qs-jl1 一次性带
进来的,不是这两张票补的。真正对 papertrack 四本账都生效的硬化是 qs-6b3(手数/成本)和
qs-jl1(第一次把 `ProtectionManager` 接进 papertrack——**旧 reconcile 全部是 `manager=None`
跑的,回撤保护此前根本没跑过**)。

### 结果表(旧 → 新,同口径 reconcile)

| book | 口径 | Sharpe | MaxDD | tracking_error | mean_drift | correlation |
|---|---|---|---|---|---|---|
| `us_diversified` | 旧(07-15,pre-硬化) | 1.09 | −25.58% | 0.46% | −0.05% | 0.999 |
| `us_diversified` | 新(07-13,硬化后) | 1.07 | −25.49% | 0.55% | −0.37% | 0.999 |
| `overnight_etf` | 旧(07-15,pre-硬化) | 0.76 | −25.69% | 0.01% | +0.35% | 1.000 |
| `overnight_etf` | 新(07-13,硬化后) | **0.40** | −29.78% | 0.05% | **−2.10%** | 1.000 |
| `zz1000_microcap`(execmech) | 旧(06-26,pre-硬化) | 0.59(ABS)/0.86(超额) | −34.18% | 0.53% | −0.50% | 0.997 |
| `zz1000_microcap`(execmech) | 新(06-26,硬化后,**同窗口**) | **0.13(ABS)/−0.37(超额)** | −20.85% | **11.07%** | **−11.36%** | **0.959** |
| `cn_pead_neutral` | 旧(07-14,manager=None) | −0.21 | −73.78% | 3.65% | +0.80% | 0.980 |
| `cn_pead_neutral` | 新(07-22,硬化后,+4 bug 修复) | −0.40 | **−67.17%** | 5.16% | +0.20% | 0.947 |

**`us_diversified`**:几乎无感——lot=1(美股)、无 A股约束,qs-6b3 的手数分支是 no-op,只有
"live 侧现在真的记账 cost"这一件事在动,mean_drift 从 −0.05% 挪到 −0.37%,decay 仍 ≈0。**执行
环仍然干净。**

**`overnight_etf`**:硬化前,live 侧的成本记账其实是**假的**——`LiveEngine.tick` 只吃
`PaperBroker.slippage_bps`,qs-6b3 之前压根不调用 `cost_model.resolve_fee_bps` 记这笔账,
只有**向量孪生**(`_expected_returns`)算了成本。这本 close→open 高换手(504 marks/年)的
book 恰恰是"promoted 时用 c0(零成本)才 PASS"的那一个(family 里唯一 PASS),现在 live 侧
第一次真的按 aggressive 成本记账,Sharpe 从 0.76 掉到 **0.40**,mean_drift 从 +0.35%/年翻成
**−2.10%/年**,decay 从 +0.05 变成 **−0.30**。**这是硬化暴露的真实、不好看的结果,不是
bug**——promoted 判决本来就标注了"c0 是重点,诚实问题是执行环收多少成本",现在有答案了:
不少。

**`zz1000_microcap`**:同一个窗口(06-26 冻结,数据没动),唯一变量是硬化路径。A股 lot=100
+ 实测 21bps 成本首次在 **live 侧**强制生效(此前 live 侧同样没记成本、也没做手数取整),
ABS Sharpe 从 0.59 掉到 **0.13**,EXCESS 从 +0.86 翻成 **−0.37**,execmech reconcile 的
correlation 从 0.997 崩到 **0.959**、tracking_error 从 0.53% 炸到 **11.07%/年**。propshop 规模
($400k AUM)+ 微盘多标的(月频 top 10% of ~2700 名)正是"单笔金额小、手数取整咬得最狠"的
组合——这不是执行 bug,是硬化第一次让这个 book 在 live 侧真实承受它一直该承受的成本/取整,
诚实结论是**这本账在真实执行约束下比此前报的弱得多**,需要重新判断是否还值得部署。

### `cn_pead_neutral`:四层组合级 bug,层层剥开才看到底

这本账(市场中性:多头猜想 guidance 篮子 + 空头合成 `INDEX`,`cn_papertrack_extend.py`,
hs300 前 120 名子集、无 vol-target 降杠杆——`NOTE.md` 早就标注这是粗糙对冲原型)是本轮
最大的收获,不是数字,是**四个层层嵌套的执行层 bug**,只有真的把硬化后的路径跑起来才会
暴露(旧的 `manager=None` 跑法从来没有走到这几处代码):

1. **`_replay` tz 崩溃**:`ProtectionContext(now=...)` 喂的是 RiskManager 专用、强制 UTC 化
   的 `now`,`eq`(权益序列)自己的索引却是面板原始、可能 tz-naive 的 `asof`——两者一比较就
   `TypeError`。qs-jl1 把 `default_live_protections()` 接进 papertrack 后,**任何 tz-naive
   面板的 book 一进入回撤 lookback 非空的第二个 tick 就必崩**,`cn_pead_neutral`/
   `zz1000_microcap` 全中招。
2. **`target_shares` 符号翻转**:`nav*weight/price` 在 `nav`(账户权益)转负后翻符号——空头
   在负权益下算出一个大额**正**目标,方向直接反了。
3. **`RiskManager.check` 对 `equity<=0` 无条件拒绝**:连清仓单也一起拒,持仓被焊死在权益
   转负那一刻,后面只能被动挨市值波动。
4. **`max_position_pct` 单笔名义仓位上限没有减仓豁免、且除以负权益时符号也翻**(真正的根因,
   前三个修完 MaxDD/correlation **纹丝不动**才顺着 monkeypatch 逐单探针挖出来的):空头腿在
   权益健康时按 100% 权重建仓,回撤把权益缩水到几千块之后,**补回这条腿所需的名义值天然接近
   建仓时的原始规模**——这正是这道闸要防的"单笔太大",于是补仓单被同一道闸拒绝,仓位在权益
   还是小额正数的那几周就已经被焊死,等权益真的转负、除法符号翻转,闸门反而"误放行"——但为
   时已晚。

四个 bug 全部修完(`src/quant/papertrack/track.py` / `src/quant/portfolio/sizing.py` /
`src/quant/execution/risk.py`,各带回归测试)后重跑,MaxDD 从荒谬的 **−151.79%**(权益连续
121 个交易日为负,单日"收益率"出现 +5608%/−3406% 这种明显是除以接近零权益的数值噪音)收敛回
**−67.17%**、correlation 从 **0.086** 恢复到 **0.947**、mean_drift 从 **+77.5%/年** 落回
**+0.20%/年**——**回到一个诚实、可解释的数字**,与 `NOTE.md` 原本记录的"粗糙子集 + 粗糙对冲 +
无降杠杆"定性一致(−67% 比旧账的 −73.78% 还差一点,但这两次窗口/宇宙/OOS 天数并不完全相同,
不能直接线性对比,只能说**同属"这个配置在这类 regime 里活不下来"的同一个诚实现象,不是硬化
带来的新伪影**)。

**四个 bug 的教训**:`max_position_pct`/`max_gross_exposure`/`equity<=0` 门禁没有"减仓/清仓
永远放行"的豁免,在小 AUM + 无降杠杆的 book 上是真实的生产风险——**它们会在最需要平仓的时候
把仓位焊死在原地**,而不是在最不需要加仓的时候拦一下加仓。这四层 bug 在 papertrack 硬化之前
从来没被真正执行过(`manager=None`),现在全部有回归测试钉死。

收据:`research/paper_track/{us_diversified,overnight_etf,zz1000_microcap,cn_pead_neutral}/`
三件套(reconcile.txt/equity.csv/target_*.csv)、四个源码修复 + 回归测试(见
[changelog](changelog.md) 同日条目)、诊断用的 monkeypatch 探针(未提交,临时脚本)。

## 2026-07-25 · US zoo 双闸批(票 qs-pdt5 接线 + 战役):**17/17 REJECT,confirmed=0**

首次把 `factor_zoo` 声明池直接喂进双闸(`run_batch` / 后来的 `run_dual_batch`),US baseline
823 名、流动性截断 40 名、分位 L/S `frac=0.2`、诚实 `n_trials`=战役规模(5 或 12;CLI 方向搜索
时 x2)。

| 战役 | n | best Sharpe | confirmed | 主失败轴 |
|---|---:|---:|---:|---|
| 五族正交(mom/rev/vol/lottery/amihud) | 5 | maxret_21 **+0.85** | 0 | research DSR |
| 十二因子扩批(含 mom_126 **+1.16**) | 12 | mom_126 **+1.16** | 0 | research DSR |
| CLI `run_dual_batch --limit 5`(n_trials=10) | 5 | maxret_21 **+0.85** | 0 | research DSR |

**结论:** 同 universe 价量横截面在双闸下仍然全灭——毛 Sharpe 到 1.16 也扛不住诚实 DSR。与
2026-07-24 单闸 zoo 结论一致;本轮补的是**执行闸路径已接线但研究闸未放行故 e2e 跳过**的证据。
本地 ledger:`research/logs/wave_dual_us_zoo*` / `dual_cli_smoke`(不入库)。下一步正交食材仍是
跨资产 book / 机制筛选(限售解禁),不是再加股票价量马甲。

## 2026-07-25 · overnight_etf 真成本双闸重裁(票 qs-z2m8):**REJECT / 撤销 confirmed**

v0.5 硬化已暴露 live Sharpe **0.76→0.40**、mean_drift **−2.10%/yr**(见上节)。本轮按
`cost_profiles.csv` + yaml `cost.default_scenario=central` 重跑**研究闸 + 执行闸**,family
`overnight_anom_ts_etf` 续记 prior_trials=144。

| 闸 | 配置 | 数字 | 判决 |
|---|---|---|---|
| Research | w40 × aggressive 0.6bps/side | Sharpe **+1.04**, DSR≈0, n_eff=**146** | **REJECT** |
| Research | w40 × central 2.8bps/side | Sharpe **−0.00**, DSR≈0, n_eff=**148** | **REJECT** |
| Execution | `overnight_etf_book` paper-track | live Sharpe **+0.40**, CAGR +2.56%, mean_drift **−2.09%/yr**, corr 1.000 | 路径 ok,不足救研究闸 |

**结论:** 历史 `*_w40_c0` 零成本 PASS **不得**再当 confirmed/promoted。学术 5bps 臂(`*_c5`)
早已 REJECT,本轮未再作主臂。收据:`research/overnight_etf_truecost_e2e.py` /
`overnight_etf_truecost_results.json` / `paper_track/overnight_etf/truecost_adjudication.txt`
+ ledger `overnight_anom_ts_etf_w40_{aggressive,central}`.

## 2026-07-25 · crypto VRP ETH 扩展(票 qs-y1na.7):第二标的全 REJECT,分散价值弱

`DVOL_ETH` 早已 seed;本轮把 **ETH 现货价**进 macro catalog/store(`ETH` ← Yahoo
`ETH-USD`,EODHD `ETH-USD.CC` 无 key 时走 Yahoo),并把
`research/crypto_vrp_e2e.py` / `crypto_vrp_harvest_e2e.py` 扩到 BTC+ETH。

**研究闸(timing overlay,`family=crypto_vrp`,n_trials=2,365d/yr):**

| 标的 | 变体 | 判决 | OOS Sharpe | MaxDD | vs BH corr |
|---|---|---|---|---|---|
| BTC | vrp>0 / vrp_z>-1 / BH | 全 REJECT | +0.74 / +0.83 / +0.65 | −42% / −46% / −53% | 0.88 / 0.92 |
| ETH | vrp>0 / vrp_z>-1 / BH | 全 REJECT | +0.16 / +0.36 / +0.27 | −71% / −59% / −68% | 0.83 / 0.92 |

**裸短方差 carry 诊断(非闸门,上界):** BTC naked Sharpe **+2.63**(80% 正日) vs ETH
**+0.65**(77.6% 正日);ETH 左尾更肥(最差日 −0.069,≈抹掉 2.6 个月租金;2021-05 cascade
整窗 carry −0.11)。BTC↔ETH:现货日收益 corr **+0.83**,timing OOS corr **+0.73~0.81**,
裸 carry corr **+0.66**——第二标的**不是**正交 pod,至多是同卖权书的第二条腿。

**判决:** ETH VRP 择时同样过不了 DSR(短 DVOL 样本);卖方保费在 ETH 上更薄、尾更肥。
Path B(真链+对冲+成本)仍 DATA-BLOCKED 于 fornax deribit_options 历史链,禁止用薄快照冒充。
收据:committed ledger `e2e_cvrp_{btc,eth}_*.parquet` + macro `market_data/macro/ETH.csv`。

## 2026-07-26 · session-slice 双闸 overnight/intraday 分解(票 qs-zica):22/22 REJECT,US 基线无效

fornax @ `281f8784`,11 个 REGISTRY FactorDef(overnight/intraday 反转 + t1 gap/intra 残差)×
`us.stock`+`cn.stock`,`direction_search=True`,诚实 `n_trials`。CN `hs300` panel **2788×657** 全
REJECT;最好 **t1intra_resid_1** research Sharpe **+0.731** 仍不过 DSR/执行闸。**US** 经
`load_us_stock_panels()` 只得 **5283×2**(`.baseline_cache` 里仅 **DIA+QQQ**),横截面分解因子
research Sharpe **全 0**——**不是 US session-slice 的诚实 REJECT,是 fornax 未按
`config/baseline_universe.yaml`(~90 名)provision 研究 baseline**(跟进 eng 票 **qs-49bj**)。
收据 fornax `research/logs/dual_session_us/`、`research/logs/dual_session_cn/`(gitignored parquet);驱动脚本仅在 fornax 主机、未 PR。**confirmed=0**;本 run 以 **CN 数字**为 informative leg。


## Rejected / 证伪

| 方向 | 市场 | 死因 |
|---|---|---|
| **crypto VRP 择时(BTC/ETH DVOL)**(2026-07-25,票 qs-y1na.7) | crypto | 研究闸全 REJECT(n_trials=2):BTC OOS Sharpe 0.74/0.83 仍过不了 DSR(短样本+~0.9 spot beta);ETH 更弱(0.16/0.36)且 MaxDD 更深。现货 corr 0.83 / 策略 OOS corr 0.73–0.81 → ETH **不提供**低相关分散。裸短方差 carry 上界 BTC Sharpe 2.63 vs ETH 0.65(诊断非交易 Sharpe)。脚本 `research/crypto_vrp_e2e.py` / `crypto_vrp_harvest_e2e.py`,ledger `crypto_vrp` |
| **净增发(股本稀释)因子**(大盘 2026-07-20;小盘复验 2026-07-21,票 qs-y7y)注意:**weak-lead** | US 大盘(S&P500)+ 小盘全域 | 两轮同 family="nsi_dilution" 累计 DSR 闸(诚实 n_trials **3→6**,不重开计数),两轮全 REJECT:大盘 Sharpe **+0.15**/DSR 0.49;小盘(10574 名,2390 名≥1 次 NSI,日活中位 613)三臂——申报驱动 h126 net **+0.23**/DSR 0.35(n_trials=4)、**年度真调仓臂 net +0.45/DSR 0.55(n_trials=5,量级是大盘的 3 倍,方向印证「效应集中小盘」,仍不过 0.95 门槛)**、动量复合臂 net **−0.17**/DSR 0.04(n_trials=6,与大盘一致地印证复合帮倒忙)。3 臂 battery 内部 CSCV PBO 0.184 / CPCV PBO 0.133(均 <0.5,但**低 PBO 不是有 edge 的证据**,判决仍看逐臂 DSR)。诚实体检:滚动 252 日**因果** beta 三臂 −0.12~+0.02(非 qs-5cu/BAB −0.54 级别的结构性暴露);净敞口 Σw 中位数严格 **0.000**、abs p95 ≤0.066(vs gross notional 1.0,无 63.5%-net-long 式隐藏方向仓),但 harness 不计融资成本,非零净敞口即便小也是未建模成本。本轮真正修了上一轮 h63/h126"同一本账"的 battery 缺陷(年度冻结 vs 申报驱动是真正不同的调仓机制)。数据侧解锁:`quant.data.fundamentals.bulk` 的 `uom` 硬过滤此前把股本事实(`uom=="shares"`)静默丢弃,票 qs-aj8/#457 修复(CONCEPT_TAGS 增 4 个股本概念+按概念分流过滤),市场级批量解析才能覆盖上万小盘名。收据 `research/smallcap_nsi_e2e.py`,ledger `nsi_dilution_*`/`smallcap_nsi_*`;详见[思路页](ideas/net-share-issuance.md) |
| **Expiry-day 日内结构**(2026-07-19,票 qs-16q) | US ETF 5m | 尾盘成本墙过(\|ret\| 13.2bps > 2bps),但 long **+0.185** / short **−0.449** 均 REJECT;日频代理非 bar 级 session_aware。ledger `expiry_day_*`;详见[思路页](ideas/expiry-day-intraday.md) |
| CN 商品期货 carry(两轮封存,2026-07-13,票 qs-cj7) | CN futures | 一轮 0.99@5bps 但 DSR 0.92;二轮三条预注册路径全 REJECT:历史前推 2005→ net 0.67/DSR 0.83(一轮 0.99 部分是时段运气);OI 远月瞬时斜率 **−1.46**(教科书斜率被近月价差噪音主导反向;顺带发现 jqdata 9999=未复权主力价,一轮 carry 实为累计展期收益);tranche 化 K=4 net **1.15/1.04@2×**、最差 fold +0.07 仍倒在累计 DSR 0.153(effective trials 7)。收据 `research/cn_fut_carry_round2.py` + `cn_fut_round2_report.html`,ledger `cnfut2*`;详见[思路页](ideas/cn-futures-carry.md) |
| **Crypto 永续 funding carry + 基差 cash-and-carry**(2026-07-13,票 qs-m2w) | crypto(卫星) | 预注册双假设全 REJECT:横截面 funding carry 三档 lookback {3,7,14} 最好 **+0.27**(DSR 0.49,累计 3 trials);delta 中性 basis carry **−2.02**(DSR 0.00)——日胜率 58% 但 2023 后费率水平(年化 ~5-10%)扣两腿 24bps×周频换手稳定负和,2020-21 的 30%+ 费率窗都在样本内段。危机窗(全样本复现):carry 2021-05 **+46~74%**(做空拥挤在爆仓瀑布里是赢家)、2022 全年 −29~−55%;数据线(Binance Vision 18.8 万笔结算×30 永续、interval_hours 承重、Deribit 对账日差 1-6bps)沉淀为可复用资产。收据 `research/crypto_funding_carry_e2e.py` / `crypto_basis_carry_e2e.py`,ledger `crypto_funding_carry_lb*`/`crypto_basis_carry`;详见[思路页](ideas/crypto-funding-carry.md) |
| favorite 收割(持有到结算) | Polymarket | 校准太好(Brier 0.071)+ 2026 费率>残余偏差;组合月度 Sharpe −0.97(96k 市场初判,note `research/polymarket_phase0.md`) |
| 12h 概率路径反转 | Polymarket | lag-1 AC −0.094/t=−37.5 但 ~90% 是 bid-ask bounce(隔步重跑消失,低流动性更强);成本墙第五市场验证 |
| 收敛扫尾(cash sweep)朴素版 | Polymarket | 月度 Sharpe −1.26;[0.98,1) 档费用=gross 的 0.76–3.1×;crypto 价格档伪装高确定翻 0。**窄切片(D=10/[0.95,0.98)/剔crypto)探针级存活待点差复核** |
| **CN 指数期权 VRP 降险 overlay**(2026-07-18,票 qs-v0j) | CN(overlay) | VRP 溢价真实(mean IV−RV **+0.03**,overlay 16% 时间降险)但**做不成可交易 overlay**:与买入持有相关 **0.93**(没真降险/分散)、5 折 OOS **−0.29**、最差 fold −1.13、2× 成本 −0.32、**2022 熊市 −1.60=声称防御却在该防御 regime 亏钱(防御性证伪)**、扣成本前已负;n_trials=6。经济含义:A 股指数上 VRP 作收益择时/降险开关无效,溢价存在但不可交易化为多头增量(该由卖波动的人收,非 overlay)。收据 `research/pods/podA_cn_vrp/`,note `research/rejected/cn_vrp_overlay.md`;详见[思路页](ideas/cn-option-vrp-overlay.md) |
| **指数纳入/剔除强制流事件**(2026-07-18,票 qs-wkf) | CN(long-only) | 西方 index effect 被 A 股**做空约束+高成本双杀**:单票禁做空砍掉调出/强制卖半个机制,long-only 残余 harness Sharpe **0.065**、5 折 [0.20,−0.12,−0.08,−0.32,0.71] 最差 −0.32、与市场相关 **0.79**(大头是 beta)、持有窗 10→0.22/15→0.155/**30→0.0001**(放长即归零=脆)、`data_quality`(40 名审计 2 坏)+`deflated_sharpe` 双闸 FAIL、成本 21bps 单边;5319 纳入事件跨 2005–2026、去幸存者;n_trials=8。收据 `research/pods/podB_index_recon/`,note `research/rejected/index_reconstitution.md`;详见[思路页](ideas/index-reconstitution.md) |
| **Relief-Gated 相对轮动(宏观门控 QQQ/DIA)**(2026-07-18,票 qs-i2c) | US | **门控=纯噪音**:门控版 Sharpe **0.788** vs 无门控孪生 baseline **0.789**→Δ **−0.0007**、门控 vs baseline 相关 **0.9955**(统计上与"什么都不做"无异);那 ~0.79 与 QQQ 买入持有相关 **0.957**=20 年科技 beta 非 alpha,GFC2008 **−0.55**(该防御不防御);universe 仅 2 标的(审计 WARN 非 basket)、2× 成本 0.733、最差 fold 0.36、n_trials=10(1+3×3 网格 DSR 已打折)。**证伪"条件化/门控是前沿"这一假设(至少对此门控设计);诚实教训:不是所有 conditioning 都有用。** 收据 `research/pods/podC_relief_rotation/`,note `research/rejected/relief_gated_rotation.md`;详见[思路页](ideas/relief-gated-rotation.md) |
| **CN 融资融券余额流因子**(2026-07-18,票 qs-0ap) | CN(long-only) | 净融资流(环比标准化)残差化(剔近 20/60d 收益+size)后作横截面因子全 REJECT:残差 5 折 OOS **−0.16**(裸 −0.22,残差比裸 **+0.056**——残差化确实剥离价外信息但**不过零**)、最差 fold −0.58、与市场相关 **0.98(纯 beta)**、2× 成本 −0.34、2022 熊 −1.21、参数离散度 1.09(不稳)。**关键机制:残差 rank-IC −0.012(IC-IR −2.2)=融资流入是弱反向信号**——高融资余额增速→轻微跑输,符合"散户杠杆拥挤→未来跑输";研究 L/S −1.86。死因:融资流无可交易 alpha,残差化有帮助但不过零,0.98 相关=拿 beta;span 2010-2026,n_trials=5。收据 `research/pods/podD_margin_flow/`,note `research/rejected/margin_flow.md`;详见[思路页](ideas/cn-margin-flow.md) |
| **CN 龙虎榜 informed-flow 事件因子**(2026-07-18,票 qs-zyh) | CN(long-only) | 机构专用席位净买(buy−sell)作事件流赌上榜后正收益,REJECT **且灾难**:5 折 OOS **−2.20**、最差 fold −2.94、2× 成本 −2.81、**全 regime 负**(2020-21 −2.08/2022 −2.01/2023-25 −1.80/pre-2020 −2.89)、maxDD **−100%(爆仓)**、与基准相关 0.60;raw 臂 −1.69/residual −2.20、L/S 诊断 ≈0.017。**关键机制:机构席位净买强烈预测下跌**→证伪"跟机构买"假设,经典**龙虎榜接盘陷阱**(散户追机构标记的异动名后亏钱;机构在榜上"买"常是对倒/出货)。死因:信号方向与假设相反且 long-only 导致爆仓,即便反向也在成本下不清晰;2434 事件跨 2005-2026,n_trials=4。收据 `research/pods/podE_billboard_flow/`,note `research/rejected/billboard_flow.md`;详见[思路页](ideas/cn-dragon-tiger-flow.md) |
| **CN 业绩预告漂移因子**(2026-07-18,票 qs-1f9)注意:**weak-lead** | CN(long-only) | 业绩预告净利同比区间中点作惊喜、按 pub_date(非 end_date)严格 PIT 赌财报前漂移,**REJECT 但为这批 7 个 pod 里最接近、且唯一成本稳健的正 Sharpe**:5 折 OOS **0.28**(<1.0 不过闸)、**2× 成本仍 +0.126(>0,扛住翻倍成本)**、70/30 划分 +0.41;死因=量级不够 + 有一个灾难 fold(fold-3≈2018 **−1.25**,folds [0.19,−0.08,−1.25,0.62,1.52])+ 与等权篮相关 **0.85(大头 beta)** + 参数不稳(param-stable False)+ 2022 熊 −0.21。**edge 真实但弱**——值得**beta 中性化 / 窄 universe / 只交易极端惊喜分位 / gate 掉 2018 灾难 fold** 重试。span 2014-2026,44408 事件/2781 名,n_trials=5。收据 `research/pods/podF_preannounce_drift/`,note `research/rejected/earnings_preannouncement.md`;详见[思路页](ideas/cn-earnings-preannouncement.md) |
| **CN 股东户数变化因子**(2026-07-18,票 qs-h4s;ledger 落盘 2026-07-19 qs-07y/#353) | CN(long-only) | Δlog(股东户数)季度环比(pub_date PIT)、筹码集中(户数降)方向、残差化(剔近收益+size)作横截面因子,**信号≈零**全 REJECT:残差 5 折 OOS **0.04(≈零)**、裸 −0.01(残差比裸 **+0.055**——剥出一丝价外信息但**不过零**)、2× 成本 −0.02、folds [−0.48,−0.20,0.24,−0.15,0.77] 最差 −0.48、与市场相关 **0.98(纯 beta)**、2022 熊 −0.87、参数离散 0.39(不稳)。死因:低频滞后的筹码披露信息含量约等于零,残差化印证但救不活,0.98 相关=拿 beta;span 2005-2026,364253 事件/3555 名,n_trials=6。收据 `research/pods/podG_shareholder_count/` + committed ledger `podG_*_cn_shareholder.parquet`,note `research/rejected/shareholder_count.md`;详见[思路页](ideas/cn-shareholder-count.md) |
| **BAB 押注低 Beta** | US | REJECT,但 **2026-07-20 qs-5cu 更正了死因**:此前的负号来自**美元中性排序账本**(实现 beta −0.54),不是 BAB 本身。按正宗 Frazzini-Pedersen(两腿各按 1/β 加杠杆、构造上净 beta≡0)重建后 OOS **+0.338**、毛 +4.88%/yr、净 +4.80%/yr、换手仅 2.7×/yr,**但 DSR p=0.083 @有效 N=62 不过闸**,且其中 ~1.6%/yr 是残差 beta(滚动 β 低估)。**2026-07-27 qs-mrf2 补披露:该变体 beta 中性但不是美元中性——净敞口 Σw=+0.635,而 harness 用 `risk_free=0` 计 Sharpe,等于白拿净多头那部分资金的无风险利率(2010–2026 政策利率均值 ~1.4% ⇒ 约 −0.9%/yr 未入账,空腿借券成本另计)。FP 原式跑在超额收益 `(r−r_f)` 上正是为了收这笔费。对照:同信号做成美元+beta 双中性(`cap_0.0`,Σw=−0.006)是 −0.06%/yr —— 那 +4.88%/yr 大半不属于信号。** 2026-07-22 qs-a0ek 已用 Dimson 因果 beta 复核结案为干净 REJECT(OOS 0.317 / DSR p=0.0675 @N=69)。**REJECT——信号量级不够,且毛收益里含残差 beta + 免费融资**;详见[思路页](ideas/betting-against-beta.md) |
| 残差动量 / 特质动量 | US | 裹糖衣的 beta,DSR 不显著(2026-07-09 PIT-adjusted universe 复核,同结论) |
| **52 周高点** | US | 动量换皮,不胜普通动量;**2026-07-20 qs-5cu 更正**:qs-jms 的 −0.098 是账本做空 beta(−0.28)所致,`factor_budget_cap(0.0)` 因果中性后 OOS **+0.302**(毛 +0.309/净 +0.248),仍 REJECT(DSR p=0.069 @N=62)——**弱残差信号真实,过不了多重检验**;详见[思路页](ideas/high52w.md) |
| 52 周高点单资产择时 | US | 过闸但不胜 MA200(edge −0.05),就是慢趋势滤波;紧阈值降险快=overlay 非 alpha |
| 趋势跟随衰减梯度假说(scout tier-1 跟进) | US | SPX 6 个周期(10/20/50/100/150/252日)按 2012 分早晚期对比,梯度假说(短周期该比长周期衰减更多)被反驳——晚期 Sharpe 全面好于早期,短周期改善幅度反而最大;六周期全样本本身也全 REJECT(与既有 TSMOM/KAMA 一路)。诊断非策略提案。脚本 `research/trend_decay_horizon_e2e.py` |
| G10 FX value(PPP 锚) | FX | 全样本边界 PASS@n_trials=2(Sharpe 0.61),诚实累计到 n_trials=3 即 REJECT;EM 确认版(0.24)/发表后 holdout(0.56)/carry 复合版(0.31)三条独立佐证均 REJECT——近似下面 FX 横截面反转的 near-miss 性质。脚本 `research/fx_value_e2e.py` 系列(5 变体) |
| FX carry proxy | FX | 测的是趋势非利差 |
| FX 横截面反转(5-10日) | FX | 10日版 @1bp +0.53 但全 REJECT 闸;比股票反转耐成本(印证价差窄假设),仍不可部署 |
| CLV / 日内动量 | US/crypto | 成本墙(换手×成本),gross +1.18 也死 |
| 隔夜溢价 / overnight-drift | US | 净 Sharpe ≈0,2× 成本灾难 |
| MAX 彩票效应 | US | 大盘篮子失效 |
| bond carry / term premium(TLT/LQD/HYG) | 跨资产 | 篮子 OOS Sharpe −0.07(2026-07-09 补测 2022 regime,同结论 ≈0) |
| A股中大盘价量 | CN | pre-2017 +2.27 → 2017+ −0.38(被量化私募套利) |
| **zz1000 微盘 + 真实 IF/IC/IM 期指对冲(市场中性)**(2026-07-22,票 qs-9zt) | CN(market-neutral) | 真实期指连续合约(roll+基差内嵌)替代此前猜贴水的合成代理,过正式双闸:四标的研究闸全 REJECT(net Sharpe 0.28–0.71,dsr_prob 0.22–0.48@n_trials_eff=5),**扫描自身 CSCV PBO 0.913 / CPCV PBO 0.867**(逼近纯运气);**执行闸(股腿,1951 名,book_e2e)干净 ok**(gap −165bps/年)但救不回已判死的研究闸;因果滚动 beta 对冲方法论达标(残差 beta ±0.01 内,组合诊断 Sharpe 0.82)但非 gated 数字;IM8888 真实历史仅 949 条(2022-07+)。与既有"贴水杀死中性版"更正互证,亦与「size 溢价非选股」归因判决一致。收据 `research/zz1000_futures_hedge_e2e.py`,note `research/rejected/zz1000_futures_hedge.md`,ledger `cn_zz1000_futures_hedge` |
| **PEAD(净利同比)** | CN | yoy 是弱惊喜代理,LEVEL +0.35 / 事件窗 −0.08(老"0.74 lead"是覆盖率 bug artifact)→ 封存 |
| **基本面 composite**(ROE/quality/value) | CN | bug 修后干净数据全 REJECT(0.06/−0.00) |
| US 横截面价量 | US | IC≈0,从未有过 |
| 国际个股横截面(UK/DE/HK/KR) | 非美股 | 动量/低波 8 个全 REJECT、多为负(发达市场动量净成本后转负=拥挤);死亡地图扩到非美 |
| Alpha-Jungle(LLM+MCTS 挖公式因子,AAAI2026 arXiv:2505.11122) | US / CN | **三段实测,全 REJECT**。①论文六条种子搬到美股大盘:\|rankIC\|≈0.003、Sharpe≈0 —— 不迁移。②同六条回到论文自己的市场(fornax hs300+zz1000,3307 名×5138 日,真 vwap):\|rankIC\| 跳到 **0.012–0.046**(≈论文报的 0.05),但**六条里四条 IC 为负** —— 论文的 IC 表是喂进 LightGBM/MLP **之后**的,模型自己学符号,所以原始公式不可直接方向性交易。③**自建 LLM+MCTS 挖矿器**真跑 CN (150 条搜索×2 臂,FSA 开/关):挖出的 top 条 \|rankIC\| **0.043–0.049 = 论文量级**,但 **10 条全 REJECT**(Sharpe −0.09~+0.32),因为 DSR 按 **n_trials=150 整场搜索**付账 —— 论文只报最好的那条、从不付这笔账。**关键发现:挖矿器挖出的是 size/流动性代理换皮** —— 最强的 `(Ma(volume,10))*Max(close,20)` 就是**成交额/市值**本身(rankIC −0.048,负号=小市值跑赢),`Pct(open,15)`=15日反转,`Ma(vwap,10)-Std(volume,15)` 量纲未对齐、横截面被 volume 主导。两臂**独立收敛到同一处**,正好**独立佐证**本页 [zz1000 归因判决](#)「微盘 sleeve = 纯 size 赌注」。修正轮(t-stat≥3 地板 + admission 曲线)后消融**可判读**:两臂曲线几乎重合(39 vs 40/150)——对随机变异 proposer **FSA 无增益**(诚实零结果;FSA 的价值与 LLM proposer 耦合,验证需 LLM 臂真跑)。挖矿器已接 vault seam:n_candidates 长在产物上,DSR 诚实性成为结构性质。**组合闸(正面检验)**:39 条 zoo 喂进因果 rolling_ridge — 组合 rank-IC +0.044(论文量级)但 IC-IR 0.31(论文 1.2+)、Sharpe +0.20、DSR 0.021 → **REJECT**(泄漏对它有利时,结论安全);同轴特征组合不出 breadth。可视化:`research/alpha_jungle_report.html`。落地的是**评估器+算子 DSL+完整 MCTS 框架**(`quant.alpha.jungle`,102 测试,Proposer 是 seam:离线/Claude/OpenRouter 三实现)。脚本 `research/alpha_jungle_e2e.py`、`research/alpha_jungle_mine_e2e.py`,ledger `aj_*` / `ajmine_*` |
| pairs / 协整(数十个变体) | US/FX | 多为单标的/低容量/未过衰减,研究痕迹 |
| tsmom / turn-of-month(数十个) | US/FX | 同上,零散未 confirmed |
| KAMA 效率比趋势 | US | 不如固定 MA200(0.46 vs 0.89),掺进去稀释书=更差的第 17 个 TSMOM |

*(完整逐条见 [研究记分板(自动)](live/scoreboard.md) / `quant scoreboard` 和已关闭的 `[strategy]`/`[research]` DRAFT PR —— 分支即档案,见 [在飞的工作](work-in-flight.md)。)*

## 部署线:PaperTrack + reconcile {#papertrack-reconcile}

把 promoted book 回放过**完整执行环**(`LiveEngine.tick` → router → risk → PaperBroker),再 `reconcile` 对回测流量执行漂移/衰减。committed、带日期、可向前延伸。

**2026-07-22 全量过硬化执行环重跑**(六件 v0.5 硬化落地后,详见下方同日条目)——四本账
`us_diversified` / `overnight_etf` / `zz1000_microcap` / `cn_pead_neutral` 全部重跑,`cn_pead_neutral`
额外揪出并修了四层组合级执行 bug(tz 崩溃 / 负权益符号翻转 / 清仓单被无条件拒 / 单笔仓位上限
没有减仓豁免)。

| book | 结果(硬化后,2026-07-22) |
|---|---|
| `us_diversified`(低波+动量) | 执行环**仍然干净**:reconcile corr 0.999、mean-drift −0.37%/年(硬化前 −0.05%,唯一变量是 live 侧现在真记成本)、decay ≈0 |
| `overnight_etf` | c0(零成本)promoted 的唯一 PASS 家族成员——硬化前 live 侧其实**没记成本**,现在真记了:Sharpe **0.76→0.40**,mean-drift **+0.35%→−2.10%/年** |
| `zz1000_microcap` | 同窗口(数据未动)硬化前后对比:A股 lot=100+21bps 成本首次在 live 侧生效,ABS Sharpe **0.59→0.13**,execmech correlation **0.997→0.959**,tracking-err 炸到 **11.07%/年** |
| `cn_pead_neutral` | 四 bug 修复前 MaxDD 一度炸到 **−151.79%**(权益连续 121 天为负,correlation 崩到 0.086);全部修完后收敛回 **−67.17%**、correlation **0.947**——诚实、可解释,与 `NOTE.md` 原有定性一致 |

## 🔧 基础设施:反自欺机器(项目真正的护城河)

| 层 | 干什么 | 状态 |
|---|---|---|
| 研究闸门 | purged-CV · DSR · PBO · CPCV · 反截断 · trade_mode | 已成代码,`run_experiment` chokepoint |
| 成本模型 | 实测三档 cost_profile(us 1/3/10、cn 10/20/45 bps),config 定默认 | 已合,命名 market 即真实成本 |
| 双引擎 | VectorEngine(研究闸)+ NautilusEngine(e2e),`promote()` 两闸 | 已收敛 |
| 风险层 F1-F5 | 因子风险模型 / 中性化 / 归因 / 优化器 / transient,CLI `factor-report` | 已合 |
| 容量/衰减 F4 | annual_turnover · capacity_usd · sharpe_decay · decay_gate | 已接进 promote |
| 宏观层 | 跨市场波动率定律 → vol-sizing(非牛熊择时);VRP 降险 | 已合,`MacroVolTarget`。`vrp_timing`/`vrp_term_structure` 过闸 PASS(Sharpe 打平甚至略超买入持有,0.82~0.86 vs 0.81,**edge 是降回撤不是提收益**——MaxDD 砍到 −24%,2022 回撤收窄);2026-07-09 多周期已实现波动率消融(`vrp_multihorizon_realvol_e2e.py`,scout tier-1 跟进)进一步验证 ewma 混合窗口(5/21/63日,权重0.5/0.3/0.2)优于单窗基线(Sharpe **+1.00** vs 0.83~0.86,危机窗口更干净),仍是同一降险 overlay 定位,未过"提收益"门槛 |
| Overlay 净增益闸 | `stack=overlay` + `benchmark=` → ΔSharpe 判(非 DSR-vs-零) | 2026-07-19 qs-oqi/#347 已合 |
| CN industry_pit + is_st | PIT 申万一级暴露 + ST 遮罩 | 2026-07-19 qs-pkp/#348 已合 |
| 日内层 | 1min 数据/会话回测/滑点 | 已合;日内动量 REJECT |
| CN A股 | CNStockSource(后复权/去 paused)+ MarketStructure(T+1/涨跌停/无做空) | 已合(fornax) |
| freqtrade 移植 | 出场管理(ROI/止损/移动)+ [ta] 指标 | 已合(ichiV1 跑通) |
| 部署线 | LiveEngine + reconcile + PaperTrack | US 干净;zz1000 已压测 |

## 怎么维护这份账

- **新方向出结论** → 在对应表加一行(诚实数字 + 死因/现状 + 脚本路径)。**不要**在本页手抄全量记分板——数字表体由 [研究记分板(自动)](live/scoreboard.md) 从 `research/ledger/*.parquet` 构建时生成。
- confirmed/lead/rejected 三态和 [研究生死地图(图)](ideas/index.md) 保持一致。
- 量化明细走 ledger → 自动记分板;`quant scoreboard` / web `/reports/scoreboard` 同口径。待办和数据瓶颈走 `bd ready` / 票据看板。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](quant/index.md) · [playbook](playbook.md) |
| 下游 | [想法库](ideas/index.md) · [里程碑](milestones/index.md) |
| 同域 | [策略家族图谱](reference/strategy-families.md) · [能力速查](reference/capabilities.md) |
| 实况 | [研究记分板(自动)](live/scoreboard.md) · 因子目录快照 / 票据看板(构建时)

## 深入阅读 / 学习 / 拓展

- **站内:** [为什么回测会撒谎](concepts/why-backtests-lie.md) · [给 AI Agent](for-agents.md)
- **证据:** `research/ledger/*.parquet` · `uv run quant scoreboard` · [live/scoreboard.md](live/scoreboard.md)
