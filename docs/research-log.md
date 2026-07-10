# 研究总账(试过什么 · 什么结论)

> **这一页是所有研究方向 + 结论的集中痕迹,专门用来 tracing** —— "这个方向我们试过吗?结论是什么?数字多少?在哪看?" 一页答完,不用翻 60 个 PR。
>
> 配套(各司其职):`quant scoreboard`(从 ledger 自动生成的量化记录)· [研究生死地图(图)](ideas/index.md) · `research/BACKLOG.md`(main 上的跨轮记忆 + 待办)· [策略思路库](ideas/index.md)(每条一篇零基础讲解)· [alpha 生死周期](deep/where-alpha-comes-from.md)。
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
| BAB 押注低 Beta | US | 干净数据证伪,危机里也不灵 |
| 残差动量 / 特质动量 | US | 裹糖衣的 beta,DSR 不显著 |
| 52 周高点 | US | 动量换皮,不胜普通动量 |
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
| pairs / 协整(数十个变体) | US/FX | 多为单标的/低容量/未过衰减,研究痕迹 |
| tsmom / turn-of-month(数十个) | US/FX | 同上,零散未 confirmed |
| KAMA 效率比趋势 | US | 不如固定 MA200(0.46 vs 0.89),掺进去稀释书=更差的第 17 个 TSMOM |

*(完整逐条见 `quant scoreboard` 和已关闭的 `[strategy]`/`[research]` DRAFT PR —— 分支即档案,见 [在飞的工作](work-in-flight.md)。)*

## 部署线:PaperTrack + reconcile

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
- 量化明细走 `quant scoreboard`(ledger);待办和数据瓶颈走 `research/BACKLOG.md`。
