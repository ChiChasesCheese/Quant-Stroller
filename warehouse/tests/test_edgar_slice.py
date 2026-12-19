"""End-to-end test of the EDGAR fundamentals dbt slice (warehouse side of the us.edgar_fundamentals contract).

records parquet fixture -> stg_edgar_fundamentals (natural-key dedup + UTC->DATE) ->
edgar_fundamentals_pit (first-disclosure quarterly event panel + vintage count); schema tests and
the singular test (filed<period_end fault guard) all green. dbt build is run once by the conftest
session fixture, with the cn+cot+edgar chains coexisting in the same temporary DuckDB;
when `edgar_fundamentals_path` is not passed the edgar chain is disabled as a whole (config enabled
gate), so a partial build is unaffected.

How to run: ``cd warehouse && uv sync --extra dev && uv run pytest``.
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
