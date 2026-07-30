## 2026-07-29 · 对照臂不再冒充家族成果;overlay 必须声明裸腿 (qs-9fp2,#607)

- **修复**:e2e 脚本习惯把**策略臂**和**对照臂**(buy-and-hold、未叠加的 `raw` 腿、MA200
  过滤器)写进同一个 `family`,而 `scoreboard` 取的是家族内 max Sharpe。审计 384 行 ledger 的实测
  代价:**8 个家族的「最佳一行」就是它自己的对照**;**31 个 PASS 里 7 行本身是基准**
  (`e2e_mvt_raw`、`e2e_mov_raw_raw`、`e2e_vrp_buy_hold`、`top_funding_saturation_base_ma200` …);
  `macro_vol_target` / `macro_overlay` / `mvt_` / `macro_vol_target_SPX` /
  `macro_vol_target_momentum` / `high52w_timing` 六族的**策略臂打不过自己声明的对照**
  (0.782 vs 0.785、0.796 vs 0.813、0.879 vs 0.900、0.832 vs 0.887),却全部记着 PASS —— 而
  `high52w_timing` 的思路闸原文就写着「必须打败 MA200」。

- **修复**:根因分两层。**报告层** ledger 没有 `arm` 维度,读者(人或 agent)分不出策略与
  对照;**正确性层** qs-oqi 建的 `overlay_net_gain_gate` 是对的,却留成 opt-in —— 而它明确要治的
  那两个脚本(`research/high52w_timing_e2e.py` 的 guard 原型、`research/macro_vol_target_e2e.py`)
  一个都没接上。不传 `benchmark=` 的 overlay 静默回落到 DSR-vs-零,而一条按波动率缩放的多头股票
  敞口靠 beta 就能过 —— **一道谁都能过的闸等于没有闸**。修法:`ledger.ARMS` + `arm` 列贯穿
  `run_experiment` → ledger;`scoreboard` 只用策略臂做家族头条,并新增 `control_sharpe` /
  `beats_control`(**未声明对照 = `<NA>`,不是 `True`**);`stack="overlay"` 且
  `arm != "control"` 时必须声明 `benchmark=`。

- **变更**:刻意**不**改 trial 计费 —— 对照臂照旧计入 `family_history`。剔除它会让闸门变松,
  而 `family_history` 的契约是「绝不放宽」;多收一点费是保守方向,有测试钉住。历史行也不做静默追认
  标注:受影响脚本显式声明 `arm` 后重跑,行按 `exp_id` 自愈。重判后的诚实判决:
  `macro_vol_target_SPX`(raw 0.81 vs reactive 0.77 / macro_vt 0.78)、
  `macro_vol_target_momentum`(raw 0.95 vs 0.92 / 0.94)、`macro_overlay`(raw 0.95 vs 0.95 / 0.86)、
  `vrp_timing`(buy_hold 0.81 vs 0.82 / 0.83)、`high52w_timing`(MA200 0.85 vs 0.79 / 0.74)
  —— **全部 REJECT**。一致结论:macro/vol overlay 簇是**降险工具不是 alpha 工具**,
  ΔSharpe ∈ [−0.09, +0.02] 而 ΔMaxDD +7…+18pt(COVID −8.0% → −2.9%)。
