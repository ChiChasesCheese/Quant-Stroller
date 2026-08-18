## 2026-08-16 · data 域重复实现清理:yfinance_src + ParquetStore 删除,探针先红后绿(qs-6yyk.1,#684)

- **变更**:代码库收缩 2026-08(qs-6yyk)第一刀。审计最初按「静态零 importer」列了七组
  模块;**用户判据(2026-08-18)收窄**——静态零 importer ≠ 没用(agent 常临场 import 工具取
  结果不留档),收缩只准删 RETIRED / OUTDATED / DUPLICATE,能力型工具不删不迁。最终只删两项
  DUP:`sources/yfinance_src.py`(与 `yahoo_chart` 同后端,从不在 `_SOURCE_BUILDERS`)、
  `storage/parquet_store.py` + `ingest.ingest(parquet=)` + `quant ingest --parquet`(四个 bar
  store 对一个概念;日内 parquet 落盘归 `IntradayStore`)。`tick/nautilus_bars.py` →
  `tests/helpers/nautilus_bars.py`(只是两个 R-vs-N 平价测试的 oracle,oracle 仍在)。
  **按判据恢复、与 main 逐字节一致**:`options/reconcile.py`、`openbb/fundamental_src.py` +
  `to_fundamentals.py`、`universe_pipeline.py`、`sources/gecko_src.py`、`storage/r2_artifacts.py`
  及各自测试。KEEP 不动:`tick/aggregate.py`、`CsvBarStore`、EODHD 家族、`yahoo` builder。
- **新增**:探针 `tests/probes/test_qs_6yyk_1.py`(ADR-0012,动手前先写):`yfinance_src` /
  `parquet_store` / `tick.nautilus_bars` 的 `find_spec` 为 None、`ingest.ingest` 无 `parquet` 参数、
  CLI 无 `--parquet`、`quant.data.__all__` 不再导出 `ParquetStore`、`tests/` 无残留导入;阳性对照
  钉住 KEEP 清单 **与恢复的五项** 仍可导入、`yahoo`/`eodhd` builder 仍注册。留下来当永久回归守卫。
- **变更(测试)**:数据源共享契约 / ts 约定登记表去掉 `yfinance`(fleet 15 → 14,tripwire
  字面量随之改);`tests/probes/test_qs_e1nu_21.py` 的远端空帧代表由 `yfinance` 换成 `ccxt`
  (主张不变);golden e2e 的 store 矩阵改为 duckdb + csv;CLI help golden 重生(`ingest` 少一个
  开关,`HELP_DIGEST` 带注释更新)。
- **文档**:`capabilities.md` / `glossary.md` / `getting-started.md` / `quant-dev-multifactor-and-infra.md`
  / 两张 drawio 同步;历史 spec 里的旧路径按历史记录保留不改。
