## 2026-08-01 · 无法复核的 PASS 不再冒充成果(qs-tuyo + qs-4hvf,#621)

- **新增**:`quant.experiment.ledger.unreviewable_passes()`,并在 `scoreboard` 增加
  `unreviewable` 列。三个判据合并汇报(一行可能三样都缺,一次只报一条会让人白修一轮):
  **无对照**(overlay 声明的是相对裸腿的增量,没有裸腿则该主张从未被检验;alpha 栈判据是
  DSR-vs-零,豁免)、**无跨度**(闸的严格程度完全由样本长度决定,不知道长度就无法重推判决)、
  **低于绝对下限**(`MIN_DEPLOYABLE_SHARPE = 0.3`;ΔSharpe 过闸不代表绝对水平可部署)。
- **为什么在读取侧**:写入侧已经堵上了(overlay 无 `benchmark=` 会 raise,且注释点名了
  `macro_vol_target` 与 0.879 vs 0.900),但**历史行还挂在 ledger 上**,记分板照样把它们当成果。
  **沉默地展示它们,和当初沉默地跳过闸门是同一个错误的第二幕。**
- **实测**:live ledger 的 **15 条 PASS 里 13 条**被标记,与反事实审计
  (`research/counterfactual_no_gates.py`)完全吻合;唯二未被标的
  `risk_parity_sleeve` / `multiasset_tsmom` 正是审计里仅有的两条有跨度的行。
  含 `top_funding_saturation` 那两条 Sharpe 0.102 / 0.189 —— 它们只因基准是 0.087 才过闸。
- 一并了结 **qs-4hvf** 的处置:legacy 行的跨度不可回填,所以按票里的方案二 ——
  **显式标成不可复核,而不是留空**。
