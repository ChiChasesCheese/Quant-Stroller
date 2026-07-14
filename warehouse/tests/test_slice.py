"""warehouse/ dbt-duckdb 薄切片的端到端测试(ADR-0003)。

证明"现代数据栈嵌入式版"跑得通:raw parquet fixture → stg_cn_price(清洗:去停牌 +
pre_close 真收益)→ bars_cn(复权 + total-return 指数),物化进一个**临时 DuckDB**,
schema 测试全绿。关键点:**DuckDB 同时是生产与测试仓库**——这个测试的"DB 依赖"就是
tmp 文件里的 DuckDB,零外部服务、零 docker。

跑法(隔离项目,自带 lockfile,主 env 不装 dbt):
``cd warehouse && uv sync --extra dev && uv run pytest``。dbt 未装则整体跳过。
dbt build 本身由 conftest 的 session fixture 跑一次,COT 切片测试共享同一仓库。
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

pytest.importorskip(
    "dbt.adapters.duckdb",
    reason="run inside the isolated warehouse project (cd warehouse && uv sync --extra dev)",
)


def test_dbt_build_materializes_bars_and_passes_schema_tests(
    warehouse_db: dict[str, Path],
) -> None:
    """`dbt build`(conftest 已跑)against a tmp DuckDB: models materialize, tests pass."""
    fixture = warehouse_db["cn_price"]
    # the warehouse is a real DuckDB file the test can query — prod == test engine
    con = duckdb.connect(str(warehouse_db["db"]))
    n_fixture = con.execute(f"select count(*) from read_parquet('{fixture}')").fetchone()[0]
    n_paused = con.execute(
        f"select count(*) from read_parquet('{fixture}') where paused = 1"
    ).fetchone()[0]
    n_bars = con.execute("select count(*) from bars_cn").fetchone()[0]

    # cleaning dropped exactly the paused days; every kept row has a return
    assert n_bars == n_fixture - n_paused
    assert con.execute("select count(*) from bars_cn where ret is null").fetchone()[0] == 0
    # the total-return index is strictly positive (exp of cumulative log-returns)
    assert con.execute("select min(tr_index) from bars_cn").fetchone()[0] > 0
    con.close()
