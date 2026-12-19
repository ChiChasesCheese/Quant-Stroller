"""End-to-end test of the FINRA short-selling dual-track warehouse slice (one dbt build shared via conftest).

fixtures (small synthetic CSVs) -> snapshot parquet -> stg_short_interest / stg_short_volume ->
short_interest_delta / short_volume_ratio_daily; schema tests and singular tests
(svr in [0,1], publication_date strictly later than settlement_date) all green. The models carry an
enabled gate (the whole chain is disabled when a var is missing, so others' partial-var dbt builds
are unaffected); conftest supplies every var, so everything is materialized here.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

pytest.importorskip(
    "dbt.adapters.duckdb",
    reason="run inside the isolated warehouse project (cd warehouse && uv sync --extra dev)",
)


def test_finra_marts_materialize_and_derive_correctly(warehouse_db: dict[str, Path]) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    # staging cleaning: SI drops rows where short_interest is NULL; SV drops rows where total_volume<=0
    assert con.execute("select count(*) from stg_short_interest").fetchone()[0] == 8
    assert con.execute("select count(*) from stg_short_volume").fetchone()[0] == 8
    # svr panel is short/total row by row, and all within [0,1]
    svr = con.execute(
        "select svr from short_volume_ratio_daily where symbol='AAA' and date=date '2026-07-08'"
    ).fetchone()[0]
    assert abs(svr - 400.5 / 1000) < 1e-12
    lo, hi = con.execute("select min(svr), max(svr) from short_volume_ratio_daily").fetchone()
    assert 0.0 <= lo <= hi <= 1.0
    # ΔSI:AAA 2026-05-29 = 1.2M/1.0M - 1 = +20%
    delta = con.execute(
        "select delta_si from short_interest_delta "
        "where symbol='AAA' and settlement_date=date '2026-05-29'"
    ).fetchone()[0]
    assert abs(delta - 0.2) < 1e-12
    con.close()


def test_finra_pit_invariant_publication_strictly_after_settlement(
    warehouse_db: dict[str, Path],
) -> None:
    """Publication date must be strictly later than settlement date; asserted again here on top of the singular test (hard PIT semantics)."""
    con = duckdb.connect(str(warehouse_db["db"]))
    assert (
        con.execute(
            "select count(*) from short_interest_delta where publication_date <= settlement_date"
        ).fetchone()[0]
        == 0
    )
    con.close()
