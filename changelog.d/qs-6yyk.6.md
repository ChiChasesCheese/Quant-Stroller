## 2026-08-17 · 表面层零消费者清理:Streamlit dashboard / intraday-accumulate / 5 个一次性脚本 / notify 死符号(qs-6yyk.6,#689)

- **删除**:`src/quant/app/`(Streamlit legacy dashboard,422 行)+ `tests/app/test_dashboard.py`。
  web 控制台 23 个 `/api` 端点已镜像全部 6 个 dashboard tab,是唯一看板;`[app]` extra
  (streamlit/plotly/redis)从 pyproject 删除,`prefect`(`quant.scheduler.flows.*` 的硬
  import,原与 streamlit 混装同一 extra)搬到新的 `[scheduler]` extra,CI/docs 的
  `uv sync` 行同步改名。`tests/app/test_app_views.py`(测的是 UI 无关的 `quant.reports`
  计算层,非 dashboard 本身)搬到 `tests/reports/test_reports_views.py`。
- **删除**:`quant.data.intraday_accumulate`(71 行)+ CLI `intraday-accumulate` + 其测试
  ——唯一源 EODHD 1m 已死,零文档/routine/CLI 测试引用。`tests/cli/golden/cli_help.txt`
  重新生成(37 顶层入口,43 屏)。
- **删除**:5 个一次性脚本(`ingest_top_crypto.py` / `migrate_ledger.py` /
  `seed_crypto_options_tickets.sh` / `seed_sentiment_data.py` / `video_harvest_batch.sh`)
  ——docs/CI/CLAUDE/routine/src/tests 里除脚本自身与 ADR/spec 历史叙事外零命中。
- **删除**:`quant.notify.data_quality_alert` / `build_notify_manager` /
  `DEFAULT_EXPERIMENT_ALERT_PATH`(src 零消费者,仅 tests + `research/notify_demo.py`,
  195 行,一并退休)。notify 其余 7 个活消费者(`NotificationManager`/
  `experiment_verdict`/`promotion_verdict`/`emit_notify`/三个 sink)不动。
- 新增探针 `tests/probes/test_qs_6yyk_6.py`(RED→GREEN,永久回归守卫,阳性对照钉住
  web 23 端点 / `NotificationManager` / `data-health` / `scripts/resolve_market_configs.py`
  均须保持在)。见 #689。
