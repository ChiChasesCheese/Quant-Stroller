## 2026-07-30 · 融资从 WARN 变成真费用:净敞口书的 Sharpe 现在是超额 Sharpe (qs-be5w,#613)

- **变更**:`run_experiment` 现在把**融资成本扣进 OOS 收益**,在任何闸门给它打分**之前**。
  `financing_gate` 从 qs-mrf2 起就用文字说对了这件事(「Sharpe +0.61 is NOT an excess Sharpe」),
  但它只是 **WARN**,**从未改变过任何判决**。实测代价:`risk_parity` 以 **PASS / Sharpe 0.944**
  躺在 ledger 里,同时跑着 **+1.00 净敞口** —— 4%/yr 打在 9.21% 波动上是 **0.437 的 Sharpe**,
  比这个仓库在找的多数 alpha 都大;扣完 0.507 而它自己 10.2 年样本的门槛是 0.678,**本该 REJECT**
  (`ts_beta` 0.939、IR **−0.407**:它就是市场,带着负 alpha)。可交易趋势书同理:0.590 →
  0.39–0.46,从「差 0.07」变成「差 0.20–0.27」。

- **新增**:`quant.core.financing`(**纯算术**:拿一个利率,收一笔费)+
  `quant.data.macro.rates.short_rate_series`(**数据层**:那天的利率是多少,读
  `market_data/macro/UST3M.csv`,1990 起日度)。分成两半不是洁癖 —— `core` import `data` 会让顶层
  包成环,`lint-imports` 拒绝,而它拒绝得对:一个计费原语没有理由知道价格从哪来。利率**时变**,
  因为拍死 4% 在 2009 和 2023 各错约 400bp,而这笔费用大到那个误差本身就值好几个 alpha。

- **变更**:**收费与净敞口成正比**,所以美元中性的书按构造付近乎零、不需要豁免。逃生口
  (`financing_rate=0.0`)仍在,但**零不再是默认值,而是一个被写出来、且被 ledger 记录的选择**
  (`financing_source="explicit"`)—— 旧的零是你不去想它就会得到的东西,这是全部区别。合法用途:
  受控对照(见 `tests/experiment/test_minute_cadence_gate_demo.py`,它要隔离成本档轴)。

- **变更**:三处 golden/语义钉按新语义更新,每处都写明理由。最能说明问题的是
  `test_strategy_golden_e2e` 的 **0.585771 → 0.357108** —— 一个**没人觉得它加了杠杆**的 long-only
  fixture,**融资吃掉 0.229 Sharpe**。那笔钱一直在花,只是从来没被记账。
  `tests/experiment/test_experiment_harness.py` 里那段断言更直接:它原先钉的是「净多头书
  `financing_rate == 0.0` 且 gate WARN」—— **钉住的正是缺陷本身**,现在钉住修复。

### 同批交付:降险 overlay 的尾部闸(qs-32gd,用户同批拍板)

- **新增**:`quant.experiment.gates.tail_gain_gate` —— 按**尾部**而非 ΔSharpe 判一个降险 overlay,
  并且**必须显式声明**才走这条路(`run_experiment(..., overlay_claim="tail")`)。为什么要第二道闸而
  不是把第一道放松:ledger 里每个 overlay 的 ΔSharpe 都在 **[−0.09, +0.18]**,而 22.6 年只能建立
  ≥0.455 —— **把 ΔSharpe 0.18 建立成显著要 ~320 年**;而同一批 overlay 砍回撤又大又可复现
  (`macro_vt` 把 SPX 最大回撤 −33.7% → −19.2%,COVID −9.2% → **−4.7%**)。主张在尾部,就该有自己
  的判据。

- **变更**:零假设 = 「拥有该 overlay 自身边际分布与持续性、但**没有真实择时**的敞口计划」,实现为
  已实现敞口序列的**循环位移**。两条性质在写这道闸**之前**就已实测(见
  `research/overlay_tail_resolvability.py`):**特异性** —— 同一计划刻意错位后判不显著
  (p 0.94 / 0.41 / 0.52),而真实择时是 0.019,否则它测的只是「这个 overlay 平均持股少不少」;
  **零分布均值为正**(+2.0% / +3.3%),因为低敞口本身就机械地改善回撤 —— 所以观测值必须**和零分布
  比、绝不和 0 比**。

- **变更**:它**付同一套多重检验账**(Bonferroni),这正是它不是后门的原因:23.7 年上尾部主张对
  **一次预注册**假设显著(p 0.018–0.025),而在现有 overlay 家族已经花掉的 **6+ 次**搜索下**不显著**
  (0.108–0.153)。**已经被搜索过的东西不能靠换一条判据重新变成 PASS。** 加上「必须先声明」的顺序
  约束(不能在 Sharpe 问题答错之后切过来),两条一起才让它成为一道闸而不是一扇软门。
  `overlay_claim` 进 ledger,便于记分板区分两类主张。
