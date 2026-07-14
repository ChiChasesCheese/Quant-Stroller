"""FINRA 空头双轨 warehouse 切片的端到端测试(共享 conftest 的一次 dbt build)。

fixtures(合成小样本 CSV)-> 快照 parquet -> stg_short_interest / stg_short_volume ->
short_interest_delta / short_volume_ratio_daily,schema 测试 + singular 测试
(svr∈[0,1]、publication_date 严格晚于 settlement_date)全绿。模型带 enabled 门控
(缺 var 时整链禁用,别人的部分-var dbt build 不受影响),conftest 供齐全部 var
所以这里全部物化。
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
    # staging 清洗:SI 丢掉 short_interest 为 NULL 的行;SV 丢掉 total_volume<=0 的行
    assert con.execute("select count(*) from stg_short_interest").fetchone()[0] == 8
    assert con.execute("select count(*) from stg_short_volume").fetchone()[0] == 8
    # svr 面板逐行 = short/total,且全部在 [0,1]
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
    """发布日必须严格晚于结算日 —— singular 测试之外这里再断言一次(PIT 硬语义)。"""
    con = duckdb.connect(str(warehouse_db["db"]))
    assert (
        con.execute(
            "select count(*) from short_interest_delta where publication_date <= settlement_date"
        ).fetchone()[0]
        == 0
    )
    con.close()
