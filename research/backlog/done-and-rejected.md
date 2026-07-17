# 已完成 / 已否决 记录(只读历史 —— 别重做,除非有突破性新机制)

> **⚠ 开放票已迁 beads(2026-07-13)**:接活用 `bd ready --json`,本文件此后只存叙事
> 档案/历史判决,**禁增 `- [ ]` 任务票**(纪律见 CLAUDE.md「Backlog 票据系统」)。

> 索引:[research/backlog/README.md](README.md)。这两节是防重复踩坑的历史记录,不是待办清单。
> 按模块拆分的活跃 backlog 见同目录其他文件。

## DONE（已落地到 main，shippable）

- **qlib alpha lab + vault**（PR #87-#91,2026-07-04 merge）—— 隔离 qlib 环境(`qlib_lab/` 独立 uv 项目)+ 统一持久化 `quant.vault`(factor/strategy/book 三层)+ 挖矿→门禁闭环(`gate_vault_factor`,n_trials 取挖矿候选数,DSR 为整个搜索付费)。表达式挖矿 + Alpha158+LGB 模型挖矿双模式;`qlab pipeline --recipe X` 一条命令跑完整 campaign(stage→dump→mine,fornax 一行 tmux)。**首轮真实结果(committed:`research/vault/` + ledger + docs/deep/qlib-alpha-lab.md + Streamlit 记分板 vault 区)**:24 候选 5 日前瞻,vol 家族(20/60/120)全窗口存活(rank IC +0.020~+0.026,n=2011 OOS 天),L/S 净 Sharpe 0.71-0.82、家族集成 0.81,但 P(real|31 trials) 最高 0.74 < 0.95 → 74 只宽度上诚实 REJECT。**~~下一步(P3)~~ → 已跑,诚实闭案(2026-07-06,fornax `qlab pipeline` 全场 + 回灌门禁)**:CN hs300+zz500 千名面板(1840 票,n=2054 OOS 天,14 候选含补齐的 vol60/120)——**挖矿侧 vol 家族三窗口全存活且量级更强(rank_ic −0.034~−0.036,负号=低波占优)+ 意外收获 klen(K线振幅,ICIR −0.199 全场最强)**;但**回灌门禁全 REJECT**:long-only 低分位书(A股无单票空,L/S 被 trade_mode 拦)净 Sharpe vol20/60/120 = +0.23/+0.33/+0.32(<0.5 验收线)、klen ≈ 0。**机制结论:宽度 ×27 证明低波 IC 是结构性的,但利润在短腿(做空高波/宽振幅彩票股),A股 long-only 收割不到**——与 cn_lowvol_e2e 全市场 0.32 逐位互证(vol60 0.325)。IF/IC 期指对冲版是已定案路径(残差反转轴已证市场中性化让此类信号变差)。**按 spec:千名面板未证明值得,qlib nested portfolio/meta-controller 对接不做**。过程中修出 `panel_signal` 的 tz 表示真 bug(naive 因子 × aware 面板 reindex 全 NaN → 全书归零,首跑 4×sharpe=+0.000 暴露;红测试钉死)。**运行纪律**:fornax main 分叉未动,推 `p3-main` 分支 + `~/workspace/zc/quant-p3` 隔离 worktree(updateInstead 生效)。
- **bb_reversion**（PR #1，已 merge）—— regime-conditioned Bollinger 均值回归。目前唯一真正进 main 的新策略。
- （main 上原有 12 个：cs_momentum, dual_momentum, dual_momentum_v2, momentum_tilted_rp, regime, risk_parity, topk_momentum_rp, trend_following, universal_rp, sma_crossover, grid）

---

## REJECTED / EXPLORED（已被反复做过，除非有突破性新机制否则不要再碰）

> 下面按 family 汇总。括号内是历史 PR 号。这些在**旧的松散验收**下大多"通过"了，但在收紧标准下都不达标 —— 主要靠 criterion-2 逃生口或单标的精选。**不要再产出同类变体。**

- **❌ FinanceToolkit 作为因子目录源(qs-cym,2026-07-17)**:上界评估见 `research/backlog/data.md`。低层 ratio `_model` 函数可在 pandas2/numpy2 上离线复算,但官方 `Toolkit` 默认 FMP/Yahoo 取数/fallback,且本仓暂无 PIT fundamental statement panel 与 as-of/restatement 对齐 seam；此时加 `financetoolkit` 依赖或 catalog loader 只会登记不可计算的基本面比率。重试条件:先有自有 PIT statements/raw 版本和字段标准化,再只复用低层公式函数,禁用网络取数。

- **❌ CN 商品期货 carry(`cn_fut_carry`,两轮封存,2026-07-13,票 qs-cj7)**:一轮 0.99@5bps 但 DSR 0.92 REJECT;二轮三条**预注册**路径全 REJECT(effective trials 累计 5/6/7,禁扫参纪律全程执行):① 历史前推 2005→(OOS 窗 5.3→10.8 年)net 0.67/DSR 0.832——一轮的 0.99 部分是时段运气,2015-2020 段 carry 弱;② OI 加权远月瞬时斜率 **−1.46**/DSR 0.000——"经济上更干净"的教科书斜率被近月日历价差噪音主导(年化因子 12/Δ月 放大 1-2 月价差抖动),在 CN 商品上反向;顺带发现 **jqdata 9999 不是全期限加权指数而是未复权主力真实价**(与当日 OI 最大合约收盘价逐位相等),一轮 carry=(9999−8888)/8888 实为累计展期收益(慢变 carry 持续性因子),恰好是更稳的排序器;③ 一轮信号 tranche 化 K=4(timing_luck.tranche_weights):net **1.15@5bps/1.04@10bps**、最差 fold +0.07、MaxDD 5.3%——方向最优构造,但 ② 的大负值推高 family 实测 Sharpe 离散、expected-max 基准飙升,DSR 仅 0.153。**重试条件:全新经济机制或独立数据源(那是另一个 family);本 family 试验预算耗尽,不再投入。**审计:55/55 品种 0 FAIL(179 坏 tick 行掩码,收据在 results JSON);同轮工程教训:audit 必须跑在**进回测的清洗后面板**上,跑在原始 vendor 帧上会把行级坏 tick 放大成品种级误杀(第一次执行曾误踢 25/55 品种,已修复重跑)。收据 `research/cn_fut_carry_round2.py` / `cn_fut_round2_results.json` / `cn_fut_round2_report.html`;ledger `cnfut2hist05`/`cnfut2slope05`/`cnfut2tranche05`。同 family 一轮收据 `research/cn_fut_strats.py`,ledger `cnfutcarry05/10`;姊妹 family 已证伪:`cn_fut_xsmom` −0.56、`cn_fut_carrymom` 0.27。

- **✅ CN alpha-zoo @ zz1000 月频 = 存活 lead(`research/alpha_zoo_cn.md`,2026-07-03)**
  中大盘死于 2017(pre +2.27/后 −0.38);**微盘 zz1000 + h=21 月频(IC@21d 0.09 预注册)翻过成本墙:超额 @20bps Sharpe +0.92(PSR 1.00 显著)、@30bps +0.61,2022+12%/2025+9% 无衰减模式**。可解释=K线反转族。边界:样本 8.5y(DSR 差)、微盘容量、未过 e2e。**下一步:e2e 闸+容量+进 Pod book。**(e2e 已过 2026-07-03:抽样 Nautilus 差仅 0.7-1.7%/8.5y,两闸 confirmed;30% 问题实测:杠杆是负优化(vol drag),集中平台期)
  **fund 增强首试失败(2026-07-03)**:3 个 PIT 基本面特征(roe/净利同比/换手)被成员相对覆盖率过滤误杀(<40%,原因待 probe:疑 pubDate 对齐或 CnPanel 掩码交互);且 3 慢特征混 300 快特征会被 ridge 淹没。**已解(2026-07-03)**:覆盖 3.3% 是 **cn_ashare.fundamental() 框架 bug**——`reindex(method="ffill")` 按行捡取、丢掉所有早前公告;修法 = pivot 先 `.ffill()` 再对齐(回归测试钉死,37c8f70)。**作废清单(2026-07-03 终版盘点)**:同款 row-pick bug 也在老脚本自带的 `_fundamental_panel` 里(`cn_factors_e2e` 定义、`cn_factors_refined`/`cn_pead_variants` 复用、`cn_pead_strategy` 同款)——**这四个脚本的基本面结论(含"PEAD 是 lead"、ROE/quality XS)全部作废**(跑在 ~3% 覆盖上);已就地打补丁(.ffill()),重跑可得干净数。注意:修后的新实验(pead3/4/事件窗)已覆盖 PEAD 假设(0.35/REJECT);**ROE/quality XS 已在干净数据重跑(2026-07-04):REJECT(0.06/−0.00)**;lowvol/reversal/turnover 同 REJECT;pead_yoy 0.80 被截断闸抓到老脚本自带的月末掩码前瞻(transform("max") 看当月未来)+ DSR fail → 同 REJECT。**作废清单全部清账:所有基本面假设都有干净判决,全灭。** 慢信息线在 CN 的下一扇门只剩分析师预期/更细粒度事件数据(data-gated)。US 路径(pit.as_of_panel)逐 ticker 处理,构造上免疫,已审计安全。 修后 standalone PEAD 代理(净利同比 rank,月频 zz1000):**LEVEL 超额 +0.35 @20bps(REJECT,<0.5 门槛;近三年 +7/+7/+14 尚活)**,ACCEL 噪音。已试:事件窗 60d 版 **REJECT(−0.08,拼合反拖书)**;LEVEL 版 ρ=−0.11、50/50 抬书 0.92→1.04 但自身 0.35<0.5 门槛。**PEAD 线封存**(根因:无分析师预期数据,yoy 是弱惊喜代理)。fund-dense 复跑(bug 修后)确认:3 慢特征进 300 因子 zoo **零影响**(数字逐位相同)——"基本面当佐料"路线关闭,慢信息只能走独立 sleeve。

- **CN alpha-zoo 中大盘 —— REJECT:alpha 死于 2017(同 note,v5 衰减检验)**
  全样本过闸门(@20bps 超额 Sharpe 1.04 DSR-ok)**但分段 pre-2017 +2.27 / 2017+ −0.38**,2019 起年年为负 —— 量化私募爆发套利掉了中大盘价量反转。DSR 测不出"还活着吗",**子样本衰减是必须的最后一道闸**(教训入列)。管线本身完全验证可复现(score/books 已缓存 fornax data_cache)。**接棒课题**:zz1000/微盘(机构化浅)、日内、PIT 基本面(PEAD lead)、另类数据。
  301 公开因子(101+191 via ta_cn MIT + systematic)→ ridge(5d horizon 对齐目标,**embargo=4 purge**)→ long-only + MarketStructure(无做空/涨跌停/T+1)。**超额 vs 等权全场:@10bps Sharpe 2.15 / @20bps 1.04,DSR ok(n_trials=40)、显著、skew +2.3;@30bps 死(成本即命门)**。IC@5d 0.079(IR 0.73)。可解释 = K线实体反转族(KMID2/wq101#101/GTJA173 —— 散户日内过度反应回归)。**待做**:子样本衰减(2017 前/后)、CPCV/PBO 全 battery、LightGBM 对照、当 breadth sleeve 进 Pod book 拼 TSMOM/FX value、NautilusEngine e2e 闸。

- **alpha-zoo CN vs US 对照(2026-07-02,中间发现,已被上条收编)**:同管线 US top-300 IC 0.009 全 REJECT vs CN IC 0.058-0.079 —— 价量 zoo 只在散户驱动市场有 edge。首版执行层三漏(horizon 错配/成本墙/空腿不可交易)全部在 v4 修复。

- **alpha-zoo 集成(Alpha101 + Alpha158 式 49 特征 → rolling-ridge,`research/alpha_zoo_e2e.py`,2026-07-02,US 300 名 2008-2026)**
  裁决(**US 部分**):**REJECT / IC≈0**。rank-IC 0.0094(IR 0.06);LS Sharpe 日 −0.33 / 周 −0.86 / 月 +0.03,全 DSR FAIL、不显著;skew −13(日频红旗,月频 −4.4)。**教训:纯价量 ensemble 在美股大盘(相对有效 + 拥挤)预测力≈0** —— 和文献一致。top 特征 = 日内反转(alpha101)+ K线形态 + RSV。**下一步不是调参,是换战场**:①CN A-share(散户驱动、GTJA191 的原生市场)②预测 horizon 对齐 holding(H 日前向收益训练)③LightGBM 非线性 vs ridge。管线本身已验证跑通。

- **五高级 premia 多策略 book（`research/multistrat5_book_e2e.py` / `.md`，2026-07-01，fornax 宽 universe）**
  裁决：**REJECT / 不显著**。残差动量 +0.36、TSMOM +0.45、FX value +0.20 稳健为正；**BAB −0.30、特质低波 −0.14 为负**（印证 2018 后因子衰减）。危机凸性核心三腿（残差动量+FX value+TSMOM）**真正去相关**（ρ≈0.02/0.13/−0.03）、正偏（+0.78）、Sharpe 0.61、MaxDD −4.4% —— 但 DSR FAIL、MinTRL 157y ≫ 观测 25y、PSR 0.75<0.95 → 统计上不可分辨于 0。**教训：多因子 book 在干净宽 universe 上极少过 properly-adjusted 闸门；要过闸门需新证据（更高 breadth / 真正正交的新收益源），不是叠更多已衰减因子。** 数据坑：`us_close` 生存者无偏含微盘，必须价格≥$5 + winsorize 月收益，否则 artifact 炸书。

- **Pairs trading / Cointegration（~30 个 PR：#8,10,11,13,15,19,20,21,22,23,29,30,32,33,34,39,42,43,47,48,50,52）**
  裁决：探索到饱和。独立边际薄、低相关是 dollar-neutral 的机械结果、数据窗口短（股票多半只有 2013-2018，缺 2020/2022）、交易笔数少。多个最佳数字（#47 EUR/CHF 1.15、#29 EUR/CHF 等）**依赖 EUR/CHF 2011-2015 SNB 硬顶假象**。**除非：(a) 有 long-short 引擎做出真实可执行 PnL，且 (b) basket 级别 5-fold 全 fold ≥0 且 net-of-2×-cost Sharpe ≥0.5，否则不再做。**

- **Time-series momentum / TSMOM（16 个：#17,18,24,31,35,36,38,40,44,49,57）**
  裁决：post-2010 衰减（论文+实测一致），与现有 trend 书相关性 0.5~0.87（不分散）。唯一"过 criterion-1"的是 NVDA 单票（#40/#49）= 选择性偏差，pooled basket 只有 0.80。真价值仅在"能做空 + 2022 抗跌"，但那是组合层面的卫星仓，不是独立 alpha。**不再做单纯 TSMOM 变体。**

- **Turn-of-month / 日历季节性（11 个：#12,14,16,26,27,37,41,46,53,54,55）**
  裁决：真异象但在衰减（多个 PR 自承 2023 后转负，#41 fold4 = -0.80）。低相关纯粹因为 ~80% 时间空仓。standalone OOS Sharpe 几乎都 < 0.8，criterion 1 全 fail。**不再做。**

- **Cross-sectional / short-horizon reversal（4 个：#9,25,51,56）**
  裁决：实测（#51）本质是"对一篮子十年赢家做杠杆抄底"——全样本 MaxDD −36%（超 30% 上限）、2022 Sharpe −0.58、与 SPY 相关 0.71。是 beta + 抄底 tilt，不是干净 alpha 也不分散。**除非改成 long-short 中性化（剔 beta）否则不再做。**

- **Volatility-managed / vol-regime timing（2 个：#28,45）**
  裁决：实测（#45）边际风险 overlay，OOS 优势全来自降 MaxDD（CAGR 反而略低），**2008 GFC（−1.50 vs −0.96）和 2022（−1.23 vs −0.80）实测比买入持有更差**，与现有多头书相关 0.75~0.81。naive vol-targeting 的经典缺陷。**不再做同类单资产 vol timing。**
  ⚠ 注意:见「宏观数据层（2026-06-28 落地，新品类）」一节的 `MacroVolTarget`(前瞻式 vol target)——用宏观加权的前瞻波动预测做**连续** sizing(非本条的二元/反应式 gate),已落地且 SPX 上小幅击败反应式 vol_target(Sharpe 0.78 vs 0.77、MaxDD −19% vs −21%、COVID −4.7% vs −10.2%)。该节同时明确"朴素 risk-off 清仓 gate 在 V 型危机会误时,再证 #28/#45 裁决"——即本条对**二元/反应式**单资产 vol timing 的否决仍然成立,只是**前瞻式连续 sizing** 是不同机制、后续验证有效,以最新记录为准。

- **OU / Ornstein-Uhlenbeck reversion（#50）** —— 本质是 pairs 的连续时间版，同 pairs 裁决。

---

_最后更新：2026-06-23（首次建立，由维护轮归档前 50 个 agent PR）。_

---
