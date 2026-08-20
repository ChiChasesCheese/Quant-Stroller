## 2026-08-18 · quant.core.io — 收敛原子写/jsonl 读(qs-6yyk.19,#694)

- **新增**:`quant.core.io.atomic_write_text/atomic_write_bytes/atomic_write_json/read_jsonl` ——
  同目录 tmp + fsync + `os.replace`(POSIX 原子)+ 失败清理 tmp 的一个深模块,收敛此前 8 处
  手写站点里的 4 处(`scout/triage.py`、`scout/insights.py` x2、`data/archive_health.py`)。
  另外 4 处(`experiment/ledger.py` x2、`experiment/ledger_sync.py`、
  `papertrack/sellvol_forward.py`)写的是 parquet(pandas/`shutil`),不是 text/JSON,刻意
  不动。`quant.review.inbox.load_inbox` 的读循环语义与 `read_jsonl` 一致但**未路由**——
  `quant.review` 被 `tests/review/test_review_module.py` 钉成 stdlib-only、零耦合于
  `quant.*`,import `quant.core` 会踩碎那道闸。(#694)
- **新增**:探针 `tests/probes/test_qs_6yyk_19.py`(ADR-0012)—— AST 扫描
  `src/quant` 下 `os.replace(` 调用点,对照显式、可校验的 4 处 parquet 白名单必须归零;
  正对照钉住 `quant.experiment.ledger` 仍可 import、`quant.review.inbox` 仍零耦合。(#694)
