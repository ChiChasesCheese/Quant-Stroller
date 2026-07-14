"""Shared dbt-build fixture: one `dbt build` per test session against a tmp DuckDB.

Fixtures are committed as CSV (repo never commits parquet); the conftest rebuilds
the parquet the raw layer actually uses, so read_parquet() stays production-faithful.
The cn_price var is always required (the template chain); optional chains (cot,
insider, edgar, funding) are gated with ``config(enabled=var('<x>_path', '') != '')`` in their models
— a missing var disables the chain instead of failing the parse — and this shared
build supplies ALL of them so the coexistence of every chain is what gets tested.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip(
    "dbt.adapters.duckdb",
    reason="run inside the isolated warehouse project (cd warehouse && uv sync --extra dev)",
)

import pandas as pd
from dbt.cli.main import dbtRunner

# tests/ -> parents[0]; warehouse root -> parents[1]
WAREHOUSE = Path(__file__).resolve().parents[1]
FIXTURES = WAREHOUSE / "fixtures"


@pytest.fixture(scope="session")
def warehouse_db(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Run `dbt build` once; return the DuckDB path + the parquet fixture paths."""
    tmp_path = tmp_path_factory.mktemp("warehouse")
    cn_fixture = tmp_path / "cn_price_sample.parquet"
    pd.read_csv(FIXTURES / "cn_price_sample.csv").to_parquet(cn_fixture, index=False)
    cot = pd.read_csv(FIXTURES / "cot_sample.csv")
    cot["published_at"] = pd.to_datetime(cot["published_at"], utc=True)
    cot_fixture = tmp_path / "cot_sample.parquet"
    cot.to_parquet(cot_fixture, index=False)
    insider = pd.read_csv(
        FIXTURES / "insider_form4_sample.csv", parse_dates=["filing_date", "transaction_date"]
    )
    insider_fixture = tmp_path / "insider_form4_sample.parquet"
    insider.to_parquet(insider_fixture, index=False)
    edgar = pd.read_csv(FIXTURES / "edgar_fundamentals_sample.csv")
    for col in ("period_start", "period_end", "filed_date"):
        edgar[col] = pd.to_datetime(edgar[col], utc=True)  # tz-aware UTC, like real records
    edgar_fixture = tmp_path / "edgar_fundamentals_sample.parquet"
    edgar.to_parquet(edgar_fixture, index=False)
    funding_fixture = tmp_path / "crypto_funding_sample.parquet"
    pd.read_csv(FIXTURES / "crypto_funding_sample.csv", parse_dates=["funding_time"]).to_parquet(
        funding_fixture, index=False
    )
    si_fixture = tmp_path / "short_interest_sample.parquet"
    pd.read_csv(FIXTURES / "short_interest_sample.csv").to_parquet(si_fixture, index=False)
    sv_fixture = tmp_path / "short_volume_sample.parquet"
    pd.read_csv(FIXTURES / "short_volume_sample.csv").to_parquet(sv_fixture, index=False)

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
                f"{{cn_price_path: {cn_fixture}, cot_path: {cot_fixture}, "
                f"insider_form4_path: {insider_fixture}, "
                f"edgar_fundamentals_path: {edgar_fixture}, "
                f"crypto_funding_path: {funding_fixture}, "
                f"short_interest_path: {si_fixture}, short_volume_path: {sv_fixture}}}",
            ]
        )
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    assert res.success, f"dbt build failed: {res.exception}"
    return {
        "db": db,
        "cn_price": cn_fixture,
        "cot": cot_fixture,
        "insider": insider_fixture,
        "edgar": edgar_fixture,
        "funding": funding_fixture,
        "short_interest": si_fixture,
        "short_volume": sv_fixture,
    }
