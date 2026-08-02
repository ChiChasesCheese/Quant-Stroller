## 2026-08-02 · 第二个判决生产者现在也付累计试验费(qs-pj1g,#629)

- **修复**:`gate_book` 在**建闸之前**调 `family_history(...)` 取累计 trials 与 realized
  dispersion,把 `n_trials_effective` 喂给 DSR 闸,并把 `n_trials` /
  `n_trials_effective` / `n_trials_effective_scope` 三列写进 ledger 行 —— 与 `run_experiment`
  同一套约定。
- **修的是什么**:此前 book 行只带本地 `n_trials`,于是 `_cumulative_trials` 认不出它
  (**贡献 0**),而 `_realized_dispersion` **照读它的 sharpe** —— 一行不付试验费却能移动
  这条 family 的 DSR 基准。方向可两头走:既能靠漂亮的 sharpe 压低离散度把基准拉下来,
  也能像 pod H 那样一行 -118.22 把基准推到 39.30。
- **这是计费完整性 epic 的第三个入口**:`unpromoted_charges`(scratch 未提升)与
  `pod_verdicts_without_ledger`(pod 判决追不到账)堵的是另外两个。
- **只可能变严,不可能变松**:book 判决从此面对与单信号实验相同的累计门槛。
- ADR-0004 说判决只应来自 `run_experiment` 一处;收敛到那一步之前,第二个生产者至少得结同一笔账。
