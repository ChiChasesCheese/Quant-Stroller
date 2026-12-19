"""crypto funding warehouse slice: raw parquet fixture -> stg_crypto_funding -> funding_daily.

On top of the shared dbt build (conftest): the core assertion is **mixed-regime annualization**: at the
same 1bp/period, a 4h symbol's annualized funding must be twice an 8h symbol's (a hard-coded 3x365 is
exactly the bug this catches). There is also a gate regression: the funding chain must be
enabled-gated, so a dbt parse without crypto_funding_path still succeeds (other slices' dbt builds
must not fail to compile because our var is missing).
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

pytest.importorskip("dbt.adapters.duckdb")

WAREHOUSE = Path(__file__).resolve().parents[1]


def test_stg_funding_keeps_all_clean_events(warehouse_db: dict[str, Path]) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    n_raw = con.execute(
        f"select count(*) from read_parquet('{warehouse_db['funding']}')"
    ).fetchone()[0]
    n_stg = con.execute("select count(*) from stg_crypto_funding").fetchone()[0]
    assert n_stg == n_raw  # fixture has no dups/nulls: cleaning drops nothing
    con.close()


def test_funding_daily_aggregates_with_regime_aware_annualization(
    warehouse_db: dict[str, Path],
) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    # daily accrual: BTCUSDT 2024-01-01 booked 0.0001 - 0.0002 + 0.0003 = 0.0002 over 3 events
    day = con.execute(
        "select n_events, funding_day, ann_funding from funding_daily "
        "where symbol = 'BTCUSDT' and date = date '2024-01-01'"
    ).fetchone()
    assert day[0] == 3
    assert day[1] == pytest.approx(0.0002)

    # regime-aware annualization: at the same 1bp/event the 4h symbol's ann_funding
    # is exactly 0.0001 * 8760/4 = 0.219 — double what an 8h event contributes
    alt = con.execute(
        "select ann_funding from funding_daily "
        "where symbol = 'ALTUSDT' and date = date '2024-01-01'"
    ).fetchone()[0]
    assert alt == pytest.approx(0.0001 * 8760 / 4)
    con.close()


def test_funding_chain_is_disabled_without_its_var(tmp_path: Path) -> None:
    """`dbt parse` WITHOUT crypto_funding_path must succeed: the chain is
    enabled-gated, never a required var — a missing var would otherwise fail
    every other slice's dbt build at parse time."""
    from dbt.cli.main import dbtRunner

    env = {
        "QUANT_WAREHOUSE_DB": str(tmp_path / "wh.duckdb"),
        "DBT_TARGET_PATH": str(tmp_path / "target"),
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        res = dbtRunner().invoke(
            [
                "parse",
                "--project-dir",
                str(WAREHOUSE),
                "--profiles-dir",
                str(WAREHOUSE),
                # cn/cot chains still use required vars — supply dummies, omit ours
                "--vars",
                "{cn_price_path: /tmp/none.parquet, cot_path: /tmp/none.parquet}",
            ]
        )
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert res.success, f"dbt parse without crypto_funding_path failed: {res.exception}"
