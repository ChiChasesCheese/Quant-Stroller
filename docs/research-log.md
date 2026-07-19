# 研究总账(试过什么 · 什么结论)

> **这一页是所有研究方向 + 结论的集中痕迹,专门用来 tracing** —— "这个方向我们试过吗?结论是什么?数字多少?在哪看?" 一页答完,不用翻 60 个 PR。
>
> 配套(各司其职):`quant scoreboard`(从 ledger 自动生成的量化记录)· [研究生死地图(图)](ideas/index.md) · `bd ready`(开放票)· [策略思路库](ideas/index.md)(每条一篇零基础讲解)· [alpha 生死周期](deep/where-alpha-comes-from.md)。
>
> 纪律:**只记诚实结论**。好看的毛 Sharpe 不算数;一条方向的"验收"是同时过样本外不衰减、扣真实成本还正、容量够、且**窗口稳健**。

## 元结论:死亡地图给的五条教训

1. **静态单因子几乎全死**。价量横截面(动量/反转/低波/BAB/52w…)在干净、去偏差、purged-CV、扣真实成本后基本全 REJECT。
2. **成本墙 = 换手 × 成本**。日内(换手墙)结构性死;真实成本(cn 20-45bps、印花税、贴水)吃掉大量边缘信号。见 [交易成本的真相](deep/costs-and-prices.md)。
3. **衰减 / 窗口检验是最后一闸,DSR 测不出**。子样本一切、或换个起始年,"confirmed" 可能塌掉(见下 zz1000)。alpha-zoo 的教训:衰减检验必须是漏斗最后一道。
4. **执行 + 基差是真成本**。研究闸门之外,真实执行环(sizing/最小手数)+ A股股指期货**贴水**会再吃 edge。见 [PaperTrack 部署线](#部署线-papertrack--reconcile)。
5. **活下来的都在窄缝里**,没有宽护城河——微盘/多资产分散,且都脆。

## ✅ Confirmed / 存疑(仅 2 条,且都脆)

| 方向 | 市场 | 数字 | 诚实现状 |
|---|---|---|---|
| **多资产组合 book** | US+CN+商品+加密 | 样本外 Sharpe ~1.0,危机稳健(2008 −5% vs SPY −38%) | ⭐ 本项目最强;**但 DSR 0.85 未认证**(结构性负偏),待新证据。见 [多资产 book](ideas/multi-asset-book.md) |
| **zz1000 微盘月频 sleeve** | CN A股 | **全样本超额 ≈ 0;2017+ ≈ 0.9** | ⚠️ **1.39 是窗口 artifact**(见下"更正")——regime 依赖、崩盘尾、中性版被贴水杀 |

### zz1000 的诚实更正(2026-07-04)

当初"1.39@10bps 两闸 confirmed"是**避开了 2015-2017 微盘大灾**的窗口。逐年超额(@central 21bps):

- **2015 = −67.5%**(微盘泡沫崩)· 2016 +4.6% · 2017 +22% · 2018 +29% · 2019 +2.6% · 2020 +10% · **2021 −6.3%** · 2022 +10% · 2023 +2.7% · **2024 −1.1%** · 2025 +7.4%。
- 累积:**全样本 2015+ = −0.02**(≈零)· 2017+ = **0.92** · 2018+ = 0.91。

**三重脆弱**:① 全样本零(2015 崩盘抹平);② 即便顺风期也有亏损年(2021/2024);③ **市场中性版被 IM 贴水杀**——@0% 贴水 Sharpe 0.75/MaxDD −13%,但现实 −6%/年贴水下**转负**(A股小盘中性经典陷阱)。**定性:regime 依赖的方向性微盘多头,不是稳健 alpha。** 脚本:`research/zz1000_baseline_windows.py` / `zz1000_hedged.py` / `zz1000_truecost_e2e.py`。

### size 归因体检(2026-07-11):微盘 sleeve 的钱是 size 溢价,还是选股?

F1 暴露扩充(PR #202,`size` 进风险模型)解锁的**防自欺**追问:一个"买最小市值那一头"的 sleeve,赚的钱究竟是**收割 size 溢价**(factor)还是**选股技能**(specific)?若 size 因子占 PnL 大头,衰减监控对象就该是 **size 溢价本身**,不是选股 alpha。方法 = `style_exposures(size=True)` 建含 size 的风险模型 → `FactorModel.fit` → 构造微盘 sleeve(月度调仓、取当日市值最小档等权做多)→ `attribute_pnl` 拆 factor/specific(纯复用已测原语,`research/size_attribution_e2e.py`,核心 `size_attribution()` 是 market-agnostic 的)。

**美股 SP500 PIT 微盘 analog(方法验真跑,数字不作干净结论)**(底 10% 市值,41 名/期中位、180 次月度调仓,2010-01-01→2024-12-31):sleeve 累计 +272.8%,拆开看 size 因子 −77.4%(size_share −28%),收益来自市场 beta(+185%)+ specific(+129%),short_reversal −105% 次大拖累。**这些数字仅证明 harness 端到端跑通,不是关于 size 溢价的干净结论——见下两条硬边界。**

**⚠ 幸存者偏差(自查发现,2026-07-11,用户指出后量化)**:sleeve 按市值(= price * shares)排序选股,而 shares 静态表来自 Yahoo(今天),已退市/被并购/破产的老票 Yahoo 多已清除。实测 shares 覆盖 **仍在册 survivors 97%(506 名) vs 已离开指数 leavers 32%(307 名)**——~⅔ 离开指数的名字(尤其死掉的)**选不进 sleeve**(缺 shares 算不出市值),所以 sleeve 系统性排除了 loser,**+272.8% / specific +129% 被向上偏**。注意偏差**只从 sleeve 选股这一环进**:价格/universe 一侧是干净的(`sp500_close_panel` 幸存者无偏 PIT、EODHD 有退市价史、逐日遮罩),偏在"选股需要 shares 而死票没 shares"。本沙箱无幸存者无偏的 US 市值源(Yahoo 清死票、EODHD fundamentals 403),**US analog 无法就地修成幸存者无偏**。

**第二条硬边界**:SP500 底 decile 是**小/中盘**(最小成员仍 ~$3-10B),非绝对微盘;size 溢价的符号/量级本就是 universe×era 特定的(2010-2024 美股 mega-cap 主导、小盘跑输是 stylized fact)。

**净结论**:①**体检方法(harness `size_attribution`,market-agnostic,复用已测原语)端到端验真、可复用**——这是本轮真正交付;②US analog 的水平/归因数**因幸存者偏差 + 非真微盘,不构成 size 溢价的干净判断**;③**干净判断的正确出处 = fornax zz1000**(jqdata `cn_panel.valuation('market_cap')` 是幸存者无偏 PIT 市值,喂 `size_attribution(close, market_cap)` 即得),且 A股小盘效应远强、zz1000 是真微盘,**size_share 大概率主导(与美股相反)**——挂 fornax follow-up。与 2026-07-04「regime 依赖方向性微盘多头」窗口诊断互补。教训:**防自欺的工具自己也会被幸存者偏差自欺——选股环节的数据覆盖不对称是隐蔽入口。**

### zz1000 归因判决(2026-07-12,fornax jqdata 真跑):微盘 sleeve = 纯 size 赌注,+358% "specific" 是幻觉

fornax 上跑通(`cn_panel("zz1000")` 幸存者无偏 PIT 市值/估值,2781 名,2014-11→2026-06,底 10% 市值等权月度 sleeve,10 因子 Barra-CNE5-lite:momentum/short_reversal/volatility/beta/market/size/nonlinear_size/value(B/P)/earnings_yield/liquidity(turnover))。**四个假设被自己的测试逐一推翻,最后钉死真相**:

1. ❌ **不是 size 溢价收割** —— 线性 size 是 **−228%** 大拖累(反直觉)。
2. ❌ **不是壳价值**(Lee-Qu-Shen 2017:A股小盘溢价多是借壳期权,2016-17 注册制改革该杀之)—— regime 测试:specific **2017 前 +134% / 后 +224%**,逐年 2015 +105 后每年稳定 **+14~37%,改革后没崩**。壳价值假说被否。
3. ❌ **不是选股 skill** —— sleeve 机械、100 只等权,真 idiosyncratic 会被分散掉,可 specific 是 +358% 的**系统性**残差。
4. ❌ **不是非线性 size 曲率** —— 加了 Barra NLS(本轮实现)只吸走 **−15pp**。
5. ✅ **是「残差 size」——size-decile sweep 一锤定音**:sleeve 换成每个市值十分位,specific 从最小档 **+359%** 单调滑到最大档 **−369%**,与 size 因子(−228→+233)**跨分位 corr≈−0.99 完美镜像**。

**真相**:A股 size-收益曲线**极度非线性**,线性 size 因子(即便加三次方 NLS)拟合不了,把一个 size 赌注人为劈成「size 因子 −228」+「size 形状的 specific +358」,合起来 ≈ **+130% 净小盘溢价**。**zz1000 sleeve 赚的钱全是 size,零 skill**;+358% "specific" 是尺子刻度不准的假象。这是**真实、持续(扛过 IPO 改革)、但机械/容量受限/会崩(2015)的风险溢价,不是 alpha**——和「regime 依赖方向性微盘多头」钉死。证据图(交互 dataviz,decile 镜像 + 逐年持续性):本轮 artifact。

### 收干净 specific 的完整答案(2026-07-12 续):镜头错了,不是因子不够 —— 时序 spanning

目标是「把 specific 收干净、维度找齐」。逐族加横截面因子做了一整轮 teardown(fornax 真跑):+非参 size(市值 decile 哑变量)+申万一级行业 +成长/杠杆/盈利/股息 +低价/彩票微结构——**横截面 R² 8.9%→23.9%(行业是大跳 8.9→22.5,真缺的维度)**,但**微盘 sleeve 的 specific 纹丝不动(始终 ~+350%,decile sweep corr 恒 −0.97)**。去 market 截距用干净 decile 哑变量也不塌。**结论:问题不在因子集,在归因镜头。**

- **横截面 Barra(`attribute_pnl`)对尾部集中策略系统性自欺**:OLS 横截面因子收益用全体名字等权拟合,吸不掉极端 size 尾部,小盘共同溢价漏进最小名字的 specific。
- **时序 Fama-French(`spanning_regression`,本轮新增工具)才是对的镜头**:sleeve 日收益回归在因子*收益*上——**R²≈95%**,sleeve = **MKT(β0.89)+SMB(β0.52)+ 深微盘尾部(bottom10−bottom30,β0.58,t26)** 的杠杆组合;**扣 30bps 成本后 α +3.2%/t 1.93 ⇒ SPANNED**(残差不显著)。残差 α 每加一层更极端 size 切片就缩一块——**size all the way down / 自相似**:永远能定义更极端尾部,残差永远是「下一层 size」,不是选股 skill(sleeve 机械等权、根本不选股)。收据 `research/spanning_zz1000.py`(须 fornax)。

**方法学教训(本项目沉淀)**:①**大而系统的 specific 首先是「归因镜头选错 / 因子集不全」的信号,不是 skill 证据**;要证 skill,先过时序 spanning 回归 + 扣成本 + OOS/DSR。②对**集中在某特征极端**的策略,横截面 Barra 归因把 pervasive 因子溢价误记成 specific——必须用**时序 spanning**(`spanning_regression`)判是否被因子解释。③decile/分桶 sweep 是判「残差 X vs 真 idio」的决定性诊断(残差单调于 X ⇒ 残差就是 X)。**F1/F3 收获**:非线性 size(Barra NLS,已落地)+ 时序 spanning 工具(已落地)。剩余 backlog:分段/spline/decile size 把横截面残差也吸干净(见 backlog risk)。

## ⏳ Lead / 待验(经济上和已死价量不同的轴)

| 方向 | 为什么是 lead | 数据 |
|---|---|---|
| **特异 alpha via F1-F5** | 死亡地图反复显示"alpha"多是裹糖衣的 beta;用风险模型剥因子、只留 specific | `quant.risk`(已落地),见 [因子风险与特异 alpha](deep/factor-risk-and-idiosyncratic-alpha.md) |
| **qlib alpha 挖矿实验室** | 隔离环境系统化挖因子(算子搜索/表达式),独立于手搓 | 见 [qlib 挖矿实验室](deep/qlib-alpha-lab.md)(2026-07-04 起) |
| **CN 慢信息下一扇门** | 基本面假设已全灭(见下),唯一没试的慢信息是**分析师预期 / 更细粒度事件** | data-gated(fornax 暂无) |
| **guidance-PEAD(业绩预告惊喜×动量)** | **业绩预告=CN 原生盈余惊喜源**(填上"没分析师预期"的门,不是 yoy 弱代理);**市场中性测证明是真选股 alpha 不是 beta** | `fin_forecast.parquet`(fornax 已下),`research/pead_hardening_probe.py` / `pead_hedged_probe.py` |

> **⚠️ PEAD 不再是 lead(2026-07-04 更正)**:早期"PEAD 净利同比 0.74 是最强 A股 lead"是 `cn_ashare.fundamental()` 的 row-pick bug(~3% 覆盖率)artifact。修 bug 后干净重跑:LEVEL 超额 **+0.35 @20bps(REJECT,<0.5)**、ACCEL 噪音、事件窗 60d **−0.08**。**PEAD 线封存**——根因是**没有分析师预期数据,yoy 是太弱的惊喜代理**;A股所有基本面假设(PEAD/ROE/quality/value)在干净数据上**全 REJECT**。慢信息在 CN 只剩分析师预期/细事件这扇 data-gated 的门。

> **✅ 更新(2026-07-08):guidance-PEAD 复活并升级为"确认的真选股 alpha"**——上条封存的是**净利同比 yoy** 代理;而 **业绩预告(`fin_forecast`,fornax 已下的原生惊喜源)× 动量** 是不同的东西:①硬化探针(`pead_hardening_probe.py`,hs300+zz500,n7)得 V1裸×动量 **0.556/dsr 0.575**,真 SUE 标准化不加分、event-time 反而更差、但**无衰减**(半场 0.48→0.62);②**决定性市场中性测**(`pead_hedged_probe.py`,合成等权空头对冲)得 **long 0.556 → hedged 0.511(仅掉 8%)、MaxDD −0.50→−0.40、两半场都正**——**与残差反转 0.31→0.11 塌成 beta 截然不同,PEAD 是本 session 第一个扛过市场中性化的 CN 信号**。**定性:真·横截面选股 alpha + 可做市场中性,但强度中等(~0.5),整条战役 N≈9 下 DSR ~0.57 仍不过 0.95 部署闸。** ③**真 IF8888 期货对冲(可部署版)**得 **0.526/MaxDD −0.329/半场 0.58,0.49**——比合成对冲还好、回撤最小,沪深300 贴水温和(−0.31%)没杀死它。**可部署市场中性 PEAD(多头业绩预告篮 + 空头 IF)= 框架目前最好的 A 股结果**(真 alpha + 可部署 + Sharpe~0.53 + MaxDD −33% + 全样本稳),唯一缺口是强度中等、单独不过 0.95。
>
> **✅ 广泛探索续(2026-07-10,feature_sbxch):CN 内部分散关闭 + PEAD 进跨市场 book。** ④**PEAD × 正交腿**:PEAD × 反转组合失败(反转中性化后为负,`ensemble_pead_probe.py`);行业中性化横扫(`industry_neutral_sweep.py`,框架 P1 首测)=温和普遍卫生(平均 +0.04/改善回撤,非 alpha 救活,低换手隐含行业赌注最重 +0.14);CN 三因子 book(`cn_book_probe.py`)低波中性对冲后塌成 beta、低换手×低波 0.815 同赌注,组合 < PEAD 单腿。**→ 定论:PEAD 是 CN 唯一市场中性真 alpha,CN 内部无第二条独立腿,分散只能跨市场。** ⑤**PEAD 进多资产 book**(`multi_asset_book_pead_e2e.py`,作第 6 腿):**PEAD 与所有价量/趋势腿相关性 ≈0(−0.05~0.09)=book 里最正交的分散腿**,加它把 book(风险平价全样本)抬到 **Sharpe 1.09 / MaxDD −19.6%**。**但 book 仍不过 DSR(@1=0.83<0.95)——卡点是结构性负偏 skew −0.73(多头股票腿左尾),非分散不足;PEAD 自身略负偏修不了。** **最终结论:PEAD = 真实/可部署/最正交的新 sleeve(值得进 book,~1.0→1.09),但让 book 过闸需要正偏凸性(趋势/危机对冲/期权凸性),不是更多 alpha 或分散。**
>
> **广泛探索 A/B/C 轮(2026-07-10):** ⑥**美股广扫**(`alpha_queue_run --market us.stock --sources generator,scouted`):**1174 因子 0 PASS**——美股价量/已发表因子前沿也探到底,和框架此前美股结论一致。⑦**CN 期权凸性首探**(`options_convexity_probe.py`,50ETF 前月 ATM 跨式):**凸性"形状"确认**(与沪深300 相关 −0.18、股票最差 20 日跨式平均 +0.78% = 崩盘里为正);**但裸跨式价格收益被 theta 悬崖/近零分母污染(年化 −737%、skew −0.35 = 构造 artifact),不是有效可交易回测**——CN long-vol 是真凸性源,但做成可交易正收益 sleeve 需正规期权方法(delta 对冲跨式/方差互换复制),记为后续工程。⑧PR #187 开(feature_sbxch→main,提议合并不改 main)。**跨市场元结论:US(1174)/CN 价量因子前沿全部探尽 0 可部署,PEAD 是唯一横截面真 alpha;book 距过闸差正偏凸性,而 CN 期权凸性形状已验证、待正规构造。**
>
> **✅ CN 期权凸性 sleeve 正规版(2026-07-10,`options_convexity_sleeve.py`):凸性论点证实、修好 book 负偏 skew,但 carry+短样本仍不过闸。** 月度持有 50ETF ATM 跨式(delta≈0 纯波动)、P&L 按 /K 归一(避开首探的近零分母/theta artifact),79 个月(2020-2026):**cn_longvol 单腿 Sharpe −0.52(负 carry=付权利金)但 skew +1.26(强正偏)、与所有腿相关 ≈0(真正交凸性源)**。加进 7 腿 book:**skew 从 −0.73 修到 −0.03~+0.19(book 卡 0.95 的负偏根因解决)、MaxDD −20%→−10%**;**但 DSR 反降 0.83→0.65**——两因:①long-vol 负 carry 拖低 Sharpe(1.09→0.89);②期权数据仅 2020+ → 窗口 253→77 个月,DSR 样本惩罚变大。**净结论:凸性 sleeve 按设计工作(确实修 skew),但"一直 long vol"的 carry + 短样本让 book 净上不过闸。下一步=聪明凸性(只在隐波便宜时买 / 信号缩放尾部对冲),保 skew 好处、砍 carry。这是框架"book 差正偏凸性"命题的首次正面验证 + 明确的精修方向。**
>
> **⚠️ 日频凸性 + 命题修正(2026-07-10,`daily_convexity.py`):凸性真实极稳健,但 DSR 不奖励保险——"加凸性即可过闸"部分证伪。** 把凸性 sleeve 从 77 月提到 **1495 日**(固定 ATM 跨式 Δ/K,连续日覆盖 + 波动择时变体):**always skew +3.81 / timed skew +5.48(极强正偏)、与上证50 相关 +0.01(完全正交)、股票最差 30 日跨式 +0.97%/天(强崩盘赔付)——凸性在大样本上稳健证实**;**但 Sharpe −0.17/−0.14 是负的,波动择时只把年化 carry −2%→−1%(救不回)**。**本质**:long vol = 买保险 = 负预期收益 + 正偏,天生过不了以 Sharpe 为核心的 DSR。**→ 命题修正:凸性修好 book 的 skew(−0.73→+0.19)但同时吃 Sharpe(1.09→0.89),DSR 主要奖励 Sharpe → 加凸性净上未必过闸,是结构性张力非可修 bug。过部署闸的真正出路收窄为:① 接受"skew 修好的 book"(Sharpe~0.9/回撤减半/对称)为经济上更优的可部署形态(即便 DSR 边界);② 找正 carry 凸性(圣杯难);③ 更长期权数据。凸性 sleeve 的正确定位=组合级尾部保险(经济价值真、DSR 不奖励),不是独立 alpha。**

## ❌ Rejected / 证伪

| 方向 | 市场 | 死因 |
|---|---|---|
| CN 商品期货 carry(两轮封存,2026-07-13,票 qs-cj7) | CN futures | 一轮 0.99@5bps 但 DSR 0.92;二轮三条预注册路径全 REJECT:历史前推 2005→ net 0.67/DSR 0.83(一轮 0.99 部分是时段运气);OI 远月瞬时斜率 **−1.46**(教科书斜率被近月价差噪音主导反向;顺带发现 jqdata 9999=未复权主力价,一轮 carry 实为累计展期收益);tranche 化 K=4 net **1.15/1.04@2×**、最差 fold +0.07 仍倒在累计 DSR 0.153(effective trials 7)。收据 `research/cn_fut_carry_round2.py` + `cn_fut_round2_report.html`,ledger `cnfut2*`;详见[思路页](ideas/cn-futures-carry.md) |
| **Crypto 永续 funding carry + 基差 cash-and-carry**(2026-07-13,票 qs-m2w) | crypto(卫星) | 预注册双假设全 REJECT:横截面 funding carry 三档 lookback {3,7,14} 最好 **+0.27**(DSR 0.49,累计 3 trials);delta 中性 basis carry **−2.02**(DSR 0.00)——日胜率 58% 但 2023 后费率水平(年化 ~5-10%)扣两腿 24bps×周频换手稳定负和,2020-21 的 30%+ 费率窗都在样本内段。危机窗(全样本复现):carry 2021-05 **+46~74%**(做空拥挤在爆仓瀑布里是赢家)、2022 全年 −29~−55%;数据线(Binance Vision 18.8 万笔结算×30 永续、interval_hours 承重、Deribit 对账日差 1-6bps)沉淀为可复用资产。收据 `research/crypto_funding_carry_e2e.py` / `crypto_basis_carry_e2e.py`,ledger `crypto_funding_carry_lb*`/`crypto_basis_carry`;详见[思路页](ideas/crypto-funding-carry.md) |
| favorite 收割(持有到结算) | Polymarket | 校准太好(Brier 0.071)+ 2026 费率>残余偏差;组合月度 Sharpe −0.97(96k 市场初判,note `research/polymarket_phase0.md`) |
| 12h 概率路径反转 | Polymarket | lag-1 AC −0.094/t=−37.5 但 ~90% 是 bid-ask bounce(隔步重跑消失,低流动性更强);成本墙第五市场验证 |
| 收敛扫尾(cash sweep)朴素版 | Polymarket | 月度 Sharpe −1.26;[0.98,1) 档费用=gross 的 0.76–3.1×;crypto 价格档伪装高确定翻 0。**窄切片(D=10/[0.95,0.98)/剔crypto)探针级存活待点差复核** |
| BAB 押注低 Beta | US | 干净数据证伪,危机里也不灵(2026-07-09 PIT-adjusted universe 复核,同结论) |
| 残差动量 / 特质动量 | US | 裹糖衣的 beta,DSR 不显著(2026-07-09 PIT-adjusted universe 复核,同结论) |
| 52 周高点 | US | 动量换皮,不胜普通动量(2026-07-09 PIT-adjusted universe 复核,同结论) |
| 52 周高点单资产择时 | US | 过闸但不胜 MA200(edge −0.05),就是慢趋势滤波;紧阈值降险快=overlay 非 alpha |
| G10 FX value | FX | 旧 lead 在更长干净数据上证伪(短窗 artifact) |
| FX carry proxy | FX | 测的是趋势非利差 |
| FX 横截面反转(5-10日) | FX | 10日版 @1bp +0.53 但全 REJECT 闸;比股票反转耐成本(印证价差窄假设),仍不可部署 |
| CLV / 日内动量 | US/crypto | 成本墙(换手×成本),gross +1.18 也死 |
| 隔夜溢价 / overnight-drift | US | 净 Sharpe ≈0,2× 成本灾难 |
| MAX 彩票效应 | US | 大盘篮子失效 |
| bond carry(TLT/LQD/HYG) | 跨资产 | 篮子 OOS Sharpe −0.07 |
| VRP timing | US | 篮子 OOS 0.25 / worst-fold −0.24 |
| A股中大盘价量 | CN | pre-2017 +2.27 → 2017+ −0.38(被量化私募套利) |
| **PEAD(净利同比)** | CN | yoy 是弱惊喜代理,LEVEL +0.35 / 事件窗 −0.08(老"0.74 lead"是覆盖率 bug artifact)→ 封存 |
| **基本面 composite**(ROE/quality/value) | CN | bug 修后干净数据全 REJECT(0.06/−0.00) |
| US 横截面价量 | US | IC≈0,从未有过 |
| 国际个股横截面(UK/DE/HK/KR) | 非美股 | 动量/低波 8 个全 REJECT、多为负(发达市场动量净成本后转负=拥挤);死亡地图扩到非美 |
| Alpha-Jungle(LLM+MCTS 挖公式因子,AAAI2026 arXiv:2505.11122) | US / CN | **三段实测,全 REJECT**。①论文六条种子搬到美股大盘:\|rankIC\|≈0.003、Sharpe≈0 —— 不迁移。②同六条回到论文自己的市场(fornax hs300+zz1000,3307 名×5138 日,真 vwap):\|rankIC\| 跳到 **0.012–0.046**(≈论文报的 0.05),但**六条里四条 IC 为负** —— 论文的 IC 表是喂进 LightGBM/MLP **之后**的,模型自己学符号,所以原始公式不可直接方向性交易。③**自建 LLM+MCTS 挖矿器**真跑 CN (150 条搜索×2 臂,FSA 开/关):挖出的 top 条 \|rankIC\| **0.043–0.049 = 论文量级**,但 **10 条全 REJECT**(Sharpe −0.09~+0.32),因为 DSR 按 **n_trials=150 整场搜索**付账 —— 论文只报最好的那条、从不付这笔账。**关键发现:挖矿器挖出的是 size/流动性代理换皮** —— 最强的 `(Ma(volume,10))*Max(close,20)` 就是**成交额/市值**本身(rankIC −0.048,负号=小市值跑赢),`Pct(open,15)`=15日反转,`Ma(vwap,10)-Std(volume,15)` 量纲未对齐、横截面被 volume 主导。两臂**独立收敛到同一处**,正好**独立佐证**本页 [zz1000 归因判决](#)「微盘 sleeve = 纯 size 赌注」。修正轮(t-stat≥3 地板 + admission 曲线)后消融**可判读**:两臂曲线几乎重合(39 vs 40/150)——对随机变异 proposer **FSA 无增益**(诚实零结果;FSA 的价值与 LLM proposer 耦合,验证需 LLM 臂真跑)。挖矿器已接 vault seam:n_candidates 长在产物上,DSR 诚实性成为结构性质。**组合闸(正面检验)**:39 条 zoo 喂进因果 rolling_ridge — 组合 rank-IC +0.044(论文量级)但 IC-IR 0.31(论文 1.2+)、Sharpe +0.20、DSR 0.021 → **REJECT**(泄漏对它有利时,结论安全);同轴特征组合不出 breadth。可视化:`research/alpha_jungle_report.html`。落地的是**评估器+算子 DSL+完整 MCTS 框架**(`quant.alpha.jungle`,102 测试,Proposer 是 seam:离线/Claude/OpenRouter 三实现)。脚本 `research/alpha_jungle_e2e.py`、`research/alpha_jungle_mine_e2e.py`,ledger `aj_*` / `ajmine_*` |
| pairs / 协整(数十个变体) | US/FX | 多为单标的/低容量/未过衰减,研究痕迹 |
| tsmom / turn-of-month(数十个) | US/FX | 同上,零散未 confirmed |
| KAMA 效率比趋势 | US | 不如固定 MA200(0.46 vs 0.89),掺进去稀释书=更差的第 17 个 TSMOM |

*(完整逐条见 `quant scoreboard` 和已关闭的 `[strategy]`/`[research]` DRAFT PR —— 分支即档案,见 [在飞的工作](work-in-flight.md)。)*

## 部署线:PaperTrack + reconcile {#部署线-papertrack--reconcile}

把 promoted book 回放过**完整执行环**(`LiveEngine.tick` → router → risk → PaperBroker),再 `reconcile` 对回测流量执行漂移/衰减。committed、带日期、可向前延伸。

| book | 结果 |
|---|---|
| `us_diversified`(低波+动量) | 执行环**干净**:reconcile corr 0.999、mean-drift −0.04%/年、decay 0 → 用 LiveEngine 部署已去风险 |
| `zz1000_microcap` | 执行机制在成本外再吃 **−0.5%/年**;真实成本 vs promoted 1.28→0.97;**+ 上面的窗口/贴水更正** |

## 🔧 基础设施:反自欺机器(项目真正的护城河)

| 层 | 干什么 | 状态 |
|---|---|---|
| 研究闸门 | purged-CV · DSR · PBO · CPCV · 反截断 · trade_mode | 已成代码,`run_experiment` chokepoint |
| 成本模型 | 实测三档 cost_profile(us 1/3/10、cn 10/20/45 bps),config 定默认 | 已合,命名 market 即真实成本 |
| 双引擎 | VectorEngine(研究闸)+ NautilusEngine(e2e),`promote()` 两闸 | 已收敛 |
| 风险层 F1-F5 | 因子风险模型 / 中性化 / 归因 / 优化器 / transient,CLI `factor-report` | 已合 |
| 容量/衰减 F4 | annual_turnover · capacity_usd · sharpe_decay · decay_gate | 已接进 promote |
| 宏观层 | 跨市场波动率定律 → vol-sizing(非牛熊择时);VRP 降险 | 已合,`MacroVolTarget` |
| 日内层 | 1min 数据/会话回测/滑点 | 已合;日内动量 REJECT |
| CN A股 | CNStockSource(后复权/去 paused)+ MarketStructure(T+1/涨跌停/无做空) | 已合(fornax) |
| freqtrade 移植 | 出场管理(ROI/止损/移动)+ [ta] 指标 | 已合(ichiV1 跑通) |
| 部署线 | LiveEngine + reconcile + PaperTrack | US 干净;zz1000 已压测 |

## 怎么维护这份账

- **新方向出结论** → 在对应表加一行(诚实数字 + 死因/现状 + 脚本路径)。
- confirmed/lead/rejected 三态和 [研究生死地图(图)](ideas/index.md) 保持一致。
- 量化明细走 `quant scoreboard`(ledger);待办和数据瓶颈走 `bd ready` / 票据看板快照。
