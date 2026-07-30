### 修复 · 对照臂不再冒充家族成果(qs-9fp2)

审计 384 行 ledger 时发现 e2e 脚本习惯把**策略臂**和**对照臂**(buy-and-hold、未叠加的 `raw`
腿、MA200 过滤器)写进同一个 `family`,而 `scoreboard` 取的是家族内 max Sharpe。代价是可数的:

* **8 个家族的「最佳一行」就是它自己的对照**;
* **31 个 PASS 里 7 行本身是基准**(`e2e_mvt_raw`、`e2e_mov_raw_raw`、`e2e_vrp_buy_hold`、
  `top_funding_saturation_base_ma200` …);
* `macro_vol_target` / `macro_overlay` / `mvt_` / `macro_vol_target_SPX` /
  `macro_vol_target_momentum` / `high52w_timing` 六族的**策略臂打不过自己声明的对照**
  (0.782 vs 0.785、0.796 vs 0.813、0.879 vs 0.900、0.832 vs 0.887),却全部记着 PASS ——
  而 `high52w_timing` 的思路闸原文就写着「必须打败 MA200」。

根因分两层。**报告层**:ledger 没有 `arm` 维度,读者(人或 agent)分不出策略与对照。
**正确性层**:qs-oqi 建的 `overlay_net_gain_gate` 是对的,却留成 opt-in ——而它明确要治的那两个
脚本(`research/high52w_timing_e2e.py` 的 guard 原型、`research/macro_vol_target_e2e.py`)
一个都没接上。不传 `benchmark=` 的 overlay 静默回落到 DSR-vs-零,而一条按波动率缩放的多头
股票敞口靠 beta 就能过 —— **一道谁都能过的闸等于没有闸**。

修法:`ledger.ARMS` + `arm` 列贯穿 `run_experiment` → ledger;`scoreboard` 只用策略臂做家族
头条,并新增 `control_sharpe` / `beats_control` 两列(**未声明对照 = `<NA>`,不是 `True`** ——
「没人验证过它比什么都不做更好」和「验证过」不是一回事);`stack="overlay"` 且
`arm != "control"` 时**必须**声明 `benchmark=`,否则报错。

刻意**不**做的事:对照臂照旧计入 `family_history` 的 trial 费用。剔除它会让闸门变松,而
`family_history` 的契约是「绝不放宽」;多收一点费是保守方向,有测试钉住。历史行也不做静默追认
标注——受影响脚本显式声明 `arm` 后重跑,行按 `exp_id` 自愈。
