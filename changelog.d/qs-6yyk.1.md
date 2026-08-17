## 2026-08-16 · data 域零消费者模块清理:七组模块删 / 迁,探针先红后绿(qs-6yyk.1,#PR_PLACEHOLDER)

- **变更**:代码库收缩 2026-08(qs-6yyk)第一刀。审计(AST 入站扫描 + 200 模块运行时探针)
  判定 `quant.data` 下七组模块**没有一个生产入站**——唯一调用方要么是它自己的测试,要么是
  `research/` 的一次性脚本。处置:**删** `options/reconcile.py`(qs-cob2 一次性 Black-76 vs
  Deribit `mark_iv` 验证,只被自身 hermetic 测试引用)、`openbb/fundamental_src.py` +
  `to_fundamentals.py`(自称「exploration only」)、`sources/gecko_src.py`(stub)+
  `sources/yfinance_src.py`(与 `yahoo_chart` 同后端,从不在 `_SOURCE_BUILDERS`)、
  `storage/r2_artifacts.py`、`storage/parquet_store.py` + `ingest.ingest(parquet=)` +
  `quant ingest --parquet`(四个 bar store 对一个概念;日内 parquet 落盘归 `IntradayStore`);
  **迁** `universe_pipeline.py` → `research/universe_pipeline.py`(`git mv`,唯一消费者
  `research/universe_pipeline_demo.py` 改为同级导入)、`tick/nautilus_bars.py` →
  `tests/helpers/nautilus_bars.py`(只是两个 R-vs-N 平价测试的 oracle)。
  KEEP 不动:`tick/aggregate.py`(VectorEngine 用的 R 实现)、`CsvBarStore`(CI 基线唯一后端)、
  EODHD 家族、`yahoo` builder。
- **新增**:探针 `tests/probes/test_qs_6yyk_1.py`(ADR-0012,动手前先写、当时 13 条红):
  九个模块 `find_spec` 为 None、`ingest.ingest` 无 `parquet` 参数、CLI 无 `--parquet`、
  `quant.data.__all__` 不再导出 `ParquetStore`、`tests/` 无残留导入;阳性对照钉住 KEEP 清单可导入、
  `yahoo`/`eodhd` builder 仍注册。留下来当永久回归守卫。
- **变更(测试)**:数据源共享契约 / ts 约定登记表去掉 `yfinance`、`gecko`(fleet 15 → 13,
  tripwire 字面量随之改);`tests/probes/test_qs_e1nu_21.py` 的远端空帧代表由 `yfinance` 换成
  `ccxt`(主张不变);golden e2e 的 store 矩阵改为 duckdb + csv;CLI help golden 重生
  (`ingest` 少一个开关,`HELP_DIGEST` 带注释更新)。
- **文档**:`capabilities.md` / `glossary.md` / `getting-started.md` / `openbb-integration.md` /
  `geckoterminal-solana-eval.md` / `freqtrade-full-comparison.md` / 两张 drawio 同步;
  ADR-0010 与历史 spec 里的旧路径按历史记录保留不改。
