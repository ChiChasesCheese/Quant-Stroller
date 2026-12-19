"""End-to-end test of the warehouse/ dbt-duckdb thin slice (ADR-0003).

Proves the embedded "modern data stack" works: raw parquet fixture -> stg_cn_price (cleaning: drop
suspended rows + true returns from pre_close) -> bars_cn (adjusted + total-return index),
materialized into a **temporary DuckDB**, with all schema tests green. Key point: **DuckDB is both
the production and the test warehouse**; this test's "DB dependency" is just a DuckDB in a tmp file,
with no external service and no docker.

How to run (isolated project with its own lockfile; the main env does not install dbt):
``cd warehouse && uv sync --extra dev && uv run pytest``. The whole module is skipped if dbt is not installed.
The dbt build itself is run once by the conftest session fixture; the COT slice tests share the same warehouse.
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
    """`dbt build` (already run by conftest) against a tmp DuckDB: models materialize, tests pass."""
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
