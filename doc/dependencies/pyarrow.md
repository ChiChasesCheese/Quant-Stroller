# pyarrow

**官网**: https://arrow.apache.org/docs/python/
**角色**: Apache Arrow 的 Python 绑定 —— 列式内存格式 + Parquet 读写。

## 为什么选

- Parquet 是时序数据长期归档的事实标准(列式、压缩、分区友好)
- Arrow 内存格式让 pandas / DuckDB / polars / spark 零拷贝互传数据

## 用在哪

**`src/quant/data/storage/parquet_store.py`**:
- 把 DataFrame 写到 `data/parquet/<market>/<kind>/<code>/<timeframe>.parquet`
- 按 `market / kind / code / timeframe` 分区,方便只加载需要的

CLI `quant ingest --parquet` 开关开启后,除了写 DuckDB 还会多写一份 Parquet 作为归档。

## 关键点

- **DuckDB 原生读 Parquet**:`SELECT * FROM 'data/parquet/**/*.parquet'` 直接当表用
- **压缩**:Parquet 默认 snappy;超大历史用 zstd 更省空间
- **Schema 强类型**:比 CSV 好得多,保留时区信息
