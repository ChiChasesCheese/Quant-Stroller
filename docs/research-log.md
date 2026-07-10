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

> **⚠️ PEAD 不再是 lead(2026-07-04 更正)**:早期"PEAD 净利同比 0.74 是最强 A股 lead"是 `cn_ashare.fundamental()` 的 row-pick bug(~3% 覆盖率)artifact。修 bug 后干净重跑:LEVEL 超额 **+0.35 @20bps(REJECT,<0.5)**、ACCEL 噪音、事件窗 60d **−0.08**。**PEAD 线封存**——根因是**没有分析师预期数据,yoy 是太弱的惊喜代理**;A股所有基本面假设(PEAD/ROE/quality/value)在干净数据上**全 REJECT**。慢信息在 CN 只剩分析师预期/细事件这扇 data-gated 的门。

## ❌ Rejected / 证伪

| 方向 | 市场 | 死因 |
|---|---|---|
| favorite 收割(持有到结算) | Polymarket | 校准太好(Brier 0.071)+ 2026 费率>残余偏差;组合月度 Sharpe −0.97(96k 市场初判,note `research/polymarket_phase0.md`) |
| 12h 概率路径反转 | Polymarket | lag-1 AC −0.094/t=−37.5 但 ~90% 是 bid-ask bounce(隔步重跑消失,低流动性更强);成本墙第五市场验证 |
| 收敛扫尾(cash sweep)朴素版 | Polymarket | 月度 Sharpe −1.26;[0.98,1) 档费用=gross 的 0.76–3.1×;crypto 价格档伪装高确定翻 0。**窄切片(D=10/[0.95,0.98)/剔crypto)探针级存活待点差复核** |
| BAB 押注低 Beta | US | 干净数据证伪,危机里也不灵(2026-07-09 PIT-adjusted universe 复核,同结论) |
| 残差动量 / 特质动量 | US | 裹糖衣的 beta,DSR 不显著(2026-07-09 PIT-adjusted universe 复核,同结论) |
| 52 周高点 | US | 动量换皮,不胜普通动量(2026-07-09 PIT-adjusted universe 复核,同结论) |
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
| 宏观层 | 跨市场波动率定律 → vol-sizing(非牛熊择时);VRP 降险 | 已合,`MacroVolTarget`。`vrp_timing`/`vrp_term_structure` 过闸 PASS(Sharpe 打平甚至略超买入持有,0.82~0.86 vs 0.81,**edge 是降回撤不是提收益**——MaxDD 砍到 −24%,2022 回撤收窄);2026-07-09 多周期已实现波动率消融(`vrp_multihorizon_realvol_e2e.py`,scout tier-1 跟进)进一步验证 ewma 混合窗口(5/21/63日,权重0.5/0.3/0.2)优于单窗基线(Sharpe **+1.00** vs 0.83~0.86,危机窗口更干净),仍是同一降险 overlay 定位,未过"提收益"门槛 |
| 日内层 | 1min 数据/会话回测/滑点 | 已合;日内动量 REJECT |
| CN A股 | CNStockSource(后复权/去 paused)+ MarketStructure(T+1/涨跌停/无做空) | 已合(fornax) |
| freqtrade 移植 | 出场管理(ROI/止损/移动)+ [ta] 指标 | 已合(ichiV1 跑通) |
| 部署线 | LiveEngine + reconcile + PaperTrack | US 干净;zz1000 已压测 |

## 怎么维护这份账

- **新方向出结论** → 在对应表加一行(诚实数字 + 死因/现状 + 脚本路径)。
- confirmed/lead/rejected 三态和 [研究生死地图(图)](ideas/index.md) 保持一致。
- 量化明细走 `quant scoreboard`(ledger);待办和数据瓶颈走 `research/BACKLOG.md`。
