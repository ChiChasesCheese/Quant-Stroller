# warehouse — 嵌入式数据仓库(dbt-duckdb 薄切片)

[ADR-0003](../docs/adr/0003-embedded-data-platform-duckdb-dbt-sealed-snapshots.md) 的落地起点:
把 `raw → bars → panel` 从读时 Python 视图,迁成 **dbt 声明式 SQL 模型**,物化进 **DuckDB**
(已是核心依赖)。**DuckDB 同时是生产仓库和测试仓库**——测试就是一个临时 `.duckdb` 文件,
零外部服务、零 docker。

> 本目录是**薄切片验证**,不是全量迁移。当前只跑通 `cn.price → stg_cn_price → bars_cn`
> 一条链当模板;其余数据集分阶段接。

## 装 + 跑

本目录是**独立 uv 项目**(自带 `pyproject.toml` + `uv.lock`,仿 `qlib_lab/`):dbt-core 会
连带 bump mypy/protobuf 等共享工具链,放进主 env 的 extra 会污染根锁文件、打挂无关的
strict mypy——所以 dbt-duckdb **绝不进主 env**,在这里单独解析。

```bash
cd warehouse
uv sync --extra dev                  # 装 dbt-duckdb(独立 env,主 env 不受影响)
uv run pytest                        # 端到端切片测试(dbt build 进临时 DuckDB)

# 直接跑 dbt:
QUANT_WAREHOUSE_DB=/tmp/wh.duckdb uv run dbt build \
  --project-dir . --profiles-dir . \
  --vars '{cn_price_path: fixtures/cn_price_sample.parquet}'
# 生产中 cn_price_path 指向封印后的 raw 分区(见 ADR-0003 sealed snapshot),
# 测试里指向 fixtures/ 的合成小样本。
```

## 结构

```
models/
  staging/
    stg_cn_price.sql   清洗:去停牌 + 用 pre_close 算真收益(raw pct_change 会把除息记成暴跌)
    sources.yml        源声明(与 config/data_contracts/cn_price.yaml 同一数据集)
  marts/
    bars_cn.sql        规范复权 bars:ret + total-return 指数
    schema.yml         schema 测试(not_null …)
tests/
  assert_ret_in_bounds.sql   singular 测试:|日收益|>50% = 数据故障信号
fixtures/
  cn_price_sample.parquet    合成样本(2 code × 60 日,含停牌行),供离线测试
```

## 为什么这样

- **dbt** 给的是血缘图 + 增量物化 + schema 测试 + 文档,一次性 `dbt build --select cn.price+`
  只重建下游——**不需要常驻编排 daemon**(见 ADR-0003 的编排决策)。
- **契约收敛**:`sources.yml` 引用的数据集,声明出处是 `config/data_contracts/`(单一出处,不做两套)。
- **隔离**:`warehouse/` 是独立 uv 项目(自带 lock),`src/quant` 零 dbt 依赖、主 env 不装 dbt。
  删除 = 删本目录 + CI 的 `warehouse` job。

测试:`tests/test_slice.py` —— `dbt build` 打进临时 DuckDB、断言清洗行数 + schema 测试全绿;
CI 用隔离 job(`working-directory: warehouse` + 自有 `uv sync`)跑,仿 qlib-lab。
