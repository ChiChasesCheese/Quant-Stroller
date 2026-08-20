## 2026-08-17 · scheduler 收缩:删 triage flow、折叠 jungle/alpha_queue 的 Prefect 1:1 包装、daily.py 去 sma_demo 非生产路径(qs-6yyk.5,#692)

- **修复**:`scheduler/flows/triage.py` 的 `triage_flow`(Prefect `@flow`)0 个生产消费者——
  `quant triage-run` CLI 一直直调 `run_triage_agent`,从未走这层包装。整文件 + 测试删除。(#692)
- **变更**:`scheduler/flows/alpha_queue.py` 的 `alpha_queue_flow` 是 `run_queue` 的 1:1
  Prefect 包装,唯一调用方是 `research/alpha_queue_run.py --prefect`。删包装,脚本永远直调
  `run_queue`(`--prefect` 保留为 no-op 别名,兼容旧调用)。(#692)
- **变更**:`scheduler/flows/jungle_autoloop.py` 的 `jungle_autoloop_flow` 是
  `quant.experiment.jungle_autoloop.run_autoloop` 的第二层 Prefect 包装。折叠:
  `quant jungle-autoloop` CLI 直调 `run_autoloop`,provider 组装逻辑(`default_providers`)
  搬进库,CLI 保持同样的 options/help(golden 未变)。(#692)
- **修复**:`daily.py`(1,542 LOC)里自标 NON-PROD 的 SMA-crossover demo 路径整条删除
  (`generate_signals` / `signals_to_target_weights` / `demo_broker` / `place_paper_orders` /
  `sma_demo=True` 分支 / `__main__` demo 入口)——生产消费者只有 `papertrack.track` 和
  `daily_flow(book=BookSpec(...))`。`flow_risk_manager` 例外保留:它没有交易路径调用方了,
  但 `tests/probes/test_qs_t435.py` 拿它当永久回归守卫的参照基线,删掉会悄悄丢掉那条守卫。
  `default_eodhd_yahoo_fetcher`(EODHD key 自 2026-07-31 起全 401)在生产 patrol 路径上被
  调用(`run_cross_source_reconcile`),改走 `quant.data.ingest.default_source_for` 而不是
  直接删除该 patrol 检查。(#692)
- **新增**:`tests/probes/test_qs_6yyk_5.py` 作永久回归守卫,同一 PR 内验证先红后绿。3 个
  scheduler 测试文件的 demo 用例随删(~35 个),patrol 相关测试改走 `book=` 生产路径注入
  (镜像 `test_cost_drift_patrol.py` 既有模式)而不是随 demo 一起删除。(#692)
