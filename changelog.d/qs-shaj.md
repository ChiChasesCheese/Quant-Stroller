## 2026-08-08 · fold 几何随结果携带:同一个量不再被推导十一次(qs-shaj,#638)

- **新增**:`quant.experiment.harness.FoldStats`(frozen、picklable)—— `spans` 逐折 OOS 测试窗
  首末日 / `sharpes` 逐折年化 Sharpe / `worst_idx` / `n_folds` / `embargo`,挂在
  `run_experiment` 结果的 `detail["folds"]`。折在段 A(`precompute_experiment`,`embargo =
  max(lookback, holding)` 被推导出来的那一处)用 `purged_embargo_split` 按引擎拿到的同一组
  `n_folds`/`embargo` 切,经 `PrecomputedExperiment` 新增字段传到段 B。`run_experiment` 签名
  一字未动,金样 `tests/integration/test_strategy_golden_e2e.py` 零改动全绿。细节见
  [实验框架](reference/experiment-framework.md)。
- **修复(本 PR 评审轮自身发现)**:`_fold_stats` 原本用 `oos.reindex(test)`,对**重复时间戳**
  索引抛 `ValueError` —— 而 `VectorEngine` 容得下重复戳、`data_quality_gate` 也不查索引唯一性,
  于是这一处会让**此前跑得通**的手搓/重采样 bundle 在强制隘口上新崩。改为按标签切片(折是连续的)。
  同时拒绝非 `DatetimeIndex`:`pd.DatetimeIndex(RangeIndex(5))` 不报错,它把 int 当纳秒纪元,
  造出五个 1970-01-01 —— 那是**读起来像数据的虚构**,比崩溃更坏。
- **记录(未修)**:十一个自己重切折的 pod 里**五个**推出了与 harness 不同的 embargo ——
  podD `max(max(RET_WINDOWS), HOLDING)`=60 vs 20、podE `max(HOLD_DAYS, 20)`=20 vs 5、
  podF/podF2/podL `max(LOOKBACK, HOLDING, STALE_DAYS//3)`=30 vs 20。可执行形式在
  `tests/probes/test_qs_shaj.py`(ADR-0012;五条 strict xfail + 六个几何一致 pod 作阳性对照,
  探针用 `ast` 读 pod 源文件,不 import fornax 侧依赖)。
- **叙事更正(实测推翻了本 PR 的初版说法)**:初版声称这些 pod「量的是 OOS 从来没有按其生成的
  窗口」「harness 侧欠 embargo」。**两句都不成立**:`purged_embargo_split` 的 embargo 只作用于
  train,test 折位置只由 `n_folds`+索引长度决定,而冻结路径(这十一个 pod 全在上面)的
  `VectorEngine.oos_returns` 根本不消费 train。实测 embargo 5/20/60/90 → OOS 逐字节相同;
  lookback 5/20/60 → Sharpe / 逐折 Sharpe / spans 全同。真实缺陷是**漂移隐患**(一个量、十一处
  推导、五处已不一致),外加两条会让它咬人的通道:**丢折**(120 根索引:embargo 5→5 折、60→4、
  90→2,逐折清单与收益来源不再一一对应)与 **walk-forward 路径**(`reestimate != "none"` 时
  `select_params` 确实在 train 上拟合,那里是真 purge)。podD 申报 `lookback=5` 而残差化真的回看
  60 日,是 **ledger 行里的失实披露**,并会在改用 `reestimate` 的那天变成真漏 —— 不是今天的数值
  错误。pod 侧迁移与该申报修正归后续票,所以探针现在是红的,这正是它该有的颜色。

PR link:#638
