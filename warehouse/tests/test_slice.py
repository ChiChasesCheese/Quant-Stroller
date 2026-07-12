"""warehouse/ dbt-duckdb 薄切片的端到端测试(ADR-0003)。

证明"现代数据栈嵌入式版"跑得通:raw parquet fixture → stg_cn_price(清洗:去停牌 +
pre_close 真收益)→ bars_cn(复权 + total-return 指数),物化进一个**临时 DuckDB**,
schema 测试全绿。关键点:**DuckDB 同时是生产与测试仓库**——这个测试的"DB 依赖"就是
tmp 文件里的 DuckDB,零外部服务、零 docker。

跑法(隔离项目,自带 lockfile,主 env 不装 dbt):
``cd warehouse && uv sync --extra dev && uv run pytest``。dbt 未装则整体跳过。
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

pytest.importorskip(
    "dbt.adapters.duckdb",
    reason="run inside the isolated warehouse project (cd warehouse && uv sync --extra dev)",
)

import pandas as pd
from dbt.cli.main import dbtRunner

# tests/ -> parents[0]; warehouse root -> parents[1]
WAREHOUSE = Path(__file__).resolve().parents[1]
# committed as CSV (repo never commits parquet); the test rebuilds the parquet the
# raw layer actually uses, so the dbt read_parquet() path stays production-faithful.
FIXTURE_CSV = WAREHOUSE / "fixtures" / "cn_price_sample.csv"


def test_dbt_build_materializes_bars_and_passes_schema_tests(tmp_path: Path) -> None:
    """`dbt build` against a tmp DuckDB: models materialize, schema tests pass."""
    fixture = tmp_path / "cn_price_sample.parquet"
    pd.read_csv(FIXTURE_CSV).to_parquet(fixture, index=False)
    db = tmp_path / "warehouse.duckdb"
    env = {
        "QUANT_WAREHOUSE_DB": str(db),
        "DBT_TARGET_PATH": str(tmp_path / "target"),
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        res = dbtRunner().invoke(
            [
                "build",
                "--project-dir",
                str(WAREHOUSE),
                "--profiles-dir",
                str(WAREHOUSE),
                "--vars",
                f"{{cn_price_path: {fixture}}}",
            ]
        )
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    assert res.success, f"dbt build failed: {res.exception}"

    # the warehouse is a real DuckDB file the test can query — prod == test engine
    con = duckdb.connect(str(db))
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
