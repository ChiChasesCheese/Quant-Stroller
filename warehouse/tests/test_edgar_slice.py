"""EDGAR fundamentals dbt 切片端到端测试(us.edgar_fundamentals 契约的 warehouse 侧)。

records parquet fixture → stg_edgar_fundamentals(自然键去重 + UTC→DATE)→
edgar_fundamentals_pit(首次披露季度事件面板 + vintage 计数),schema 测试 +
singular 测试(filed<period_end 故障守卫)全绿。dbt build 由 conftest 的
session fixture 跑一次,cn+cot+edgar 三链共存同一临时 DuckDB;
`edgar_fundamentals_path` 未传时 edgar 链整体禁用(config enabled 门控),
局部 build 不受影响。

跑法:``cd warehouse && uv sync --extra dev && uv run pytest``。
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

pytest.importorskip(
    "dbt.adapters.duckdb",
    reason="run inside the isolated warehouse project (cd warehouse && uv sync --extra dev)",
)


def test_edgar_slice_builds_pit_mart_with_first_print_semantics(
    warehouse_db: dict[str, Path],
) -> None:
    edgar = warehouse_db["edgar"]
    con = duckdb.connect(str(warehouse_db["db"]))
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
