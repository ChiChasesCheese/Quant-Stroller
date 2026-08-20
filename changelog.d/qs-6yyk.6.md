## 2026-08-17 · 表面层零消费者清理:Streamlit dashboard / intraday-accumulate / 2 个 OUTDATED 一次性脚本(qs-6yyk.6,#689)

- **删除**:`src/quant/app/`(Streamlit legacy dashboard,422 行)+ `tests/app/test_dashboard.py`。
  web 控制台 23 个 `/api` 端点已镜像全部 6 个 dashboard tab,是唯一看板;`[app]` extra
  (streamlit/plotly/redis)从 pyproject 删除,`prefect`(`quant.scheduler.flows.*` 的硬
  import,原与 streamlit 混装同一 extra)搬到新的 `[scheduler]` extra,CI/docs 的
  `uv sync` 行同步改名。`tests/app/test_app_views.py`(测的是 UI 无关的 `quant.reports`
  计算层,非 dashboard 本身)搬到 `tests/reports/test_reports_views.py`。
- **删除**:`quant.data.intraday_accumulate`(71 行)+ CLI `intraday-accumulate` + 其测试
  ——唯一源 EODHD 1m 已死,零文档/routine/CLI 测试引用。`tests/cli/golden/cli_help.txt`
  重新生成(37 顶层入口,43 屏)。
- **删除**:2 个 OUTDATED 一次性脚本 `migrate_ledger.py`(ADR-0009 一次性迁移已完成)、
  `seed_crypto_options_tickets.sh`(票已建完)。
- **回退(用户判据 2026-08-18)**:静态「零 importer」≠ 没用——agent 常临场用工具取结果
  不留档,收缩只准删 RETIRED / OUTDATED / DUPLICATE,能力型工具不删。原提案里的
  `scripts/video_harvest_batch.sh`(视频线去留待 qs-6yyk.26 裁决)、
  `scripts/ingest_top_crypto.py`(取数工具)、`scripts/seed_sentiment_data.py`
  (数据种子工具)、`quant.notify` 的 `data_quality_alert` / `build_notify_manager` /
  `DEFAULT_EXPERIMENT_ALERT_PATH` 及其测试、`research/notify_demo.py` 全部恢复,与
  `origin/main` 逐字节一致。
- 探针 `tests/probes/test_qs_6yyk_6.py`(RED→GREEN,永久回归守卫)只钉住实际保留删除的
  四项(`quant.app`/`[app]` extra、`intraday-accumulate`、两个 OUTDATED 脚本);阳性对照
  钉住 web 23 端点 / `NotificationManager` / `data-health` / `scripts/resolve_market_configs.py`
  / 四个回退文件均须保持在。见 #689。
