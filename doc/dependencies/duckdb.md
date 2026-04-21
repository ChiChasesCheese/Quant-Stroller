# DuckDB

**官网**: https://duckdb.org/
**角色**: 嵌入式 OLAP 数据库(SQLite 的分析版)。

## 为什么选

- 单文件、零运维(像 SQLite)
- 列存储 + 向量化执行 → 对 bar 数据聚合/过滤飞快
- 原生读 Parquet / CSV / pandas DataFrame,零拷贝互操作
- 对量化最常见的"几十亿行时序"场景,比 Postgres 轻得多

## 用在哪

**`src/quant/data/storage/duckdb_store.py`**:
- 建表 schema:`bars(market, kind, code, timeframe, ts, open, high, low, close, volume)`
- `write_bars(symbol, timeframe, df)` — upsert(带 `INSERT ... ON CONFLICT`)
- `read_bars(symbol, timeframe)` — 按 (market,kind,code,timeframe) 过滤
- `symbols()` — 列出存过的 symbols
- 上下文管理器:`with DuckDBStore() as store: ...`

## 关键点

- **库文件路径**:`QUANT_DUCKDB_PATH` 环境变量,默认 `./data/quant.duckdb`
- **pandas 互操作**:`con.register("df", df)` 就能 `SELECT * FROM df`;`con.execute(sql).fetchdf()` 返回 pandas
- **并发写**:DuckDB 支持一个写者 + 多个读者,实盘场景要注意
- **Parquet 作为冷数据**:归档走 Parquet(`ParquetStore`),热查询走 DuckDB
