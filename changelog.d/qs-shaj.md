## 2026-08-08 · fold 几何随结果携带:pod 不必再自己推一遍 embargo(qs-shaj,#638)

- **新增**:`quant.experiment.harness.FoldStats`(frozen、picklable)—— `spans` 逐折 OOS 测试窗
  首末日 / `sharpes` 逐折年化 Sharpe / `worst_idx` / `n_folds` / `embargo`,挂在
  `run_experiment` 结果的 `detail["folds"]`。折在段 A(`precompute_experiment`,`embargo =
  max(lookback, holding)` 被推导出来的那一处)用 `purged_embargo_split` 按引擎拿到的同一组
  `n_folds`/`embargo` 切,经 `PrecomputedExperiment` 新增字段传到段 B。`run_experiment` 签名
  一字未动,金样 `tests/integration/test_strategy_golden_e2e.py` 零改动全绿。细节见
  [实验框架](reference/experiment-framework.md)。
- **诚实边界**:逐折 Sharpe 算在同一条**扣完融资费**的 OOS 序列上(与 headline 可比),但在
  两处刻意与 `compute_metrics` 不同 —— 观测不足 3 或零离散度报 `nan` 而不是 `0.0`,无有限折时
  `worst_idx = -1`。`0.0` 会被 worst-fold 闸读成「一个真实但平庸的折」,排在真亏损折之前;
  含 `nan` 的 `min()` 是顺序相关的,会让「最差折」悄悄变成「第一折」。
- **记录(未修)**:十一个自己重切折的 pod 里**五个**推出了与 harness 不同的 embargo ——
  podD `max(max(RET_WINDOWS), HOLDING)`=60 vs 20、podE `max(HOLD_DAYS, 20)`=20 vs 5、
  podF/podF2/podL `max(LOOKBACK, HOLDING, STALE_DAYS//3)`=30 vs 20。可执行形式在
  `tests/probes/test_qs_shaj.py`(ADR-0012;五条 strict xfail + 六个几何一致 pod 作阳性对照,
  探针用 `ast` 读 pod 源文件,不 import fornax 侧依赖)。**本 PR 不改 `research/pods/` 任何文件**:
  podD/podE 向 harness 少报回看(podD 用 `RET_WINDOWS` 的 60 日窗残差化却申报 `lookback=5`)
  会改动已发布的 ledger 数字,pod 侧迁移与该修正归后续票 —— 所以探针现在是红的,这正是它该有的
  颜色。

PR link:#638
