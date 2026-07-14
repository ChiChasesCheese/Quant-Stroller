"""COT warehouse slice: raw parquet fixture -> stg_cot -> cot_positioning.

Asserts the two contractual behaviors on top of the shared dbt build (conftest):
the publication lag survives into the mart (published_at ≥ report_date + 3d,
also enforced by the singular test assert_cot_published_after_report), and the
z-score panel is trailing with an explicit warmup (null before 52 obs).
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

pytest.importorskip("dbt.adapters.duckdb")


def test_stg_cot_normalizes_and_keeps_published_at(warehouse_db: dict[str, Path]) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    n_raw = con.execute(f"select count(*) from read_parquet('{warehouse_db['cot']}')").fetchone()[0]
    n_stg = con.execute("select count(*) from stg_cot").fetchone()[0]
    assert n_stg == n_raw  # cleaning renames/types, drops nothing

    # net positioning math holds row-by-row
    bad = con.execute(
        "select count(*) from stg_cot where abs(net_noncomm - (noncomm_long - noncomm_short)) > 1e-9"
    ).fetchone()[0]
    assert bad == 0
    # the lag column is real: publication at least 3 days after the snapshot
    early = con.execute(
        "select count(*) from stg_cot where published_at < report_date + interval 3 day"
    ).fetchone()[0]
    assert early == 0
    con.close()


def test_cot_positioning_z_warms_up_then_fires(warehouse_db: dict[str, Path]) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    # warmup: the first 51 reports of each contract must have null z
    n_early_z = con.execute(
        """
        with ranked as (
            select net_z, row_number() over (partition by contract_code order by report_date) as rn
            from cot_positioning
        )
        select count(*) from ranked where rn < 52 and net_z is not null
        """
    ).fetchone()[0]
    assert n_early_z == 0
    # after warmup every report is scored, for both contracts
    scored = con.execute(
        "select contract_code, count(net_z) from cot_positioning group by 1 order by 1"
    ).fetchall()
    assert [(c, n) for c, n in scored] == [("098662", 29), ("13874A", 29)]  # 80 - 51
    # the engineered end-of-sample positioning shock shows up as a fat positive z
    max_z = con.execute(
        "select max(net_z) from cot_positioning where contract_code = '13874A'"
    ).fetchone()[0]
    assert max_z > 2.0
    con.close()
