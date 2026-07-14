"""EDGAR fundamentals dbt 切片端到端测试(us.edgar_fundamentals 契约的 warehouse 侧)。

records parquet fixture → stg_edgar_fundamentals(自然键去重 + UTC→DATE)→
edgar_fundamentals_pit(首次披露季度事件面板 + vintage 计数),物化进临时 DuckDB,
schema 测试 + singular 测试(filed<period_end 故障守卫)全绿。与 cn.price 链同库
共存(同一次 dbt build 两条链一起过)。未传 edgar_fundamentals_path 时 edgar 链
整体禁用,test_slice.py 的既有全量 build 不受影响。

跑法:``cd warehouse && uv sync --extra dev && uv run pytest``。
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

WAREHOUSE = Path(__file__).resolve().parents[1]
EDGAR_CSV = WAREHOUSE / "fixtures" / "edgar_fundamentals_sample.csv"
CN_CSV = WAREHOUSE / "fixtures" / "cn_price_sample.csv"


def _records_parquet(tmp_path: Path) -> Path:
    """Rebuild the parquet the python bulk exporter actually hands the warehouse:
    RECORD_COLS with tz-aware UTC timestamps (repo commits fixtures as CSV only)."""
    df = pd.read_csv(EDGAR_CSV)
    for col in ("period_start", "period_end", "filed_date"):
        df[col] = pd.to_datetime(df[col], utc=True)
    out = tmp_path / "edgar_fundamentals_sample.parquet"
    df.to_parquet(out, index=False)
    return out


def test_edgar_slice_builds_pit_mart_with_first_print_semantics(tmp_path: Path) -> None:
    edgar = _records_parquet(tmp_path)
    cn = tmp_path / "cn_price_sample.parquet"
    pd.read_csv(CN_CSV).to_parquet(cn, index=False)
    db = tmp_path / "warehouse.duckdb"
    env = {"QUANT_WAREHOUSE_DB": str(db), "DBT_TARGET_PATH": str(tmp_path / "target")}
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
                f"{{cn_price_path: {cn}, edgar_fundamentals_path: {edgar}}}",
            ]
        )
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    assert res.success, f"dbt build failed: {res.exception}"

    con = duckdb.connect(str(db))
    # staging: the fixture's exact-duplicate row is deduped on the natural key
    n_fixture = con.execute(f"select count(*) from read_parquet('{edgar}')").fetchone()[0]
    n_stg = con.execute("select count(*) from stg_edgar_fundamentals").fetchone()[0]
    assert n_stg == n_fixture - 1

    # mart: quarterly durations only (the instant Assets row is excluded)
    assert (
        con.execute(
            "select count(*) from edgar_fundamentals_pit where concept = 'Assets'"
        ).fetchone()[0]
        == 0
    )

    # first-print semantics: the restated 2023Q2 keeps the ORIGINAL 10-Q value,
    # and the restatement shows up as vintage count 2, not an overwrite
    val, n_vint, form = con.execute(
        "select value, n_vintages, form from edgar_fundamentals_pit "
        "where cik = '0000000001' and period_end = date '2023-06-30'"
    ).fetchone()
    assert val == 15.0
    assert n_vint == 2
    assert form == "10-Q"

    # one row per (cik, concept, quarter): 8 AAA + 3 BBB quarterly first prints
    assert con.execute("select count(*) from edgar_fundamentals_pit").fetchone()[0] == 11

    # PIT sanity carried into the mart: nothing is dated before its period ended
    assert (
        con.execute(
            "select count(*) from edgar_fundamentals_pit where filed_date < period_end"
        ).fetchone()[0]
        == 0
    )
    con.close()
