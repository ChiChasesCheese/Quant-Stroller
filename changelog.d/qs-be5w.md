## 2026-07-30 · 融资从 WARN 变成真费用:净敞口书的 Sharpe 现在是超额 Sharpe (qs-be5w,#614)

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
