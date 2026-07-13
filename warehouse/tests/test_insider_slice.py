"""insider_form4 dbt 薄切片:raw parquet → stg_insider_form4(清洗)→ insider_net_buyers(mart)。

清洗合同:① Form 4/A 修正覆盖原事件(同 issuer x insider x transaction_date x code 只留
最新 filing 的行);② filing_date < transaction_date 的日期倒挂行 = 数据故障,staging 直接
剔除,singular 测试兜底断言零残留(PIT 生死线:信号时刻是 filing/acceptance 日期,不是
transaction 日期)。mart 是月度 per-ticker 净买人数比率面板(按 filing 月归属,P/S 之外的
代码不算 conviction 交易)。

跑法同 cn 链:``cd warehouse && uv sync --extra dev && uv run pytest``。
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
FIXTURE_CSV = WAREHOUSE / "fixtures" / "insider_form4_sample.csv"


def _build(tmp_path: Path) -> Path:
    """dbt build the insider chain against a tmp DuckDB; returns the db path."""
    fixture = tmp_path / "insider_form4_sample.parquet"
    df = pd.read_csv(FIXTURE_CSV, parse_dates=["filing_date", "transaction_date"])
    df.to_parquet(fixture, index=False)
    db = tmp_path / "warehouse.duckdb"
    env = {"QUANT_WAREHOUSE_DB": str(db), "DBT_TARGET_PATH": str(tmp_path / "target")}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        res = dbtRunner().invoke(
            [
                "build",
                "--select",
                "+stg_insider_form4+",
                "--project-dir",
                str(WAREHOUSE),
                "--profiles-dir",
                str(WAREHOUSE),
                "--vars",
                # cn_price_path is parse-time only here (cn models are not selected)
                f"{{insider_form4_path: {fixture}, cn_price_path: unused.parquet}}",
            ]
        )
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert res.success, f"dbt build failed: {res.exception}"
    return db


def test_staging_applies_amendments_and_drops_date_inversions(tmp_path: Path) -> None:
    con = duckdb.connect(str(_build(tmp_path)))
    # 8 fixture rows - 1 amendment-superseded original (A1) - 1 date-inverted fault (B1)
    assert con.execute("select count(*) from stg_insider_form4").fetchone()[0] == 6
    accs = [r[0] for r in con.execute("select accession from stg_insider_form4").fetchall()]
    assert "A1" not in accs  # 4/A A9 overrode the original event
    assert "B1" not in accs  # filing before transaction = fault, cleaned out
    amended = con.execute("select shares from stg_insider_form4 where accession = 'A9'").fetchone()[
        0
    ]
    assert amended == 120.0  # the corrected line item is the surviving one
    con.close()


def test_mart_counts_insiders_not_shares(tmp_path: Path) -> None:
    con = duckdb.connect(str(_build(tmp_path)))
    # 2020-02 AAPL: buyers I001+I002, seller I003 (M-code I004 is not a conviction
    # trade) -> ratio (2-1)/3; the huge M lot moves nothing
    feb = con.execute(
        "select n_buyers, n_sellers, n_insiders, net_buyer_ratio from insider_net_buyers "
        "where ticker = 'AAPL' and month = date '2020-02-01'"
    ).fetchone()
    assert feb == (2, 1, 3, pytest.approx(1 / 3))
    # 2020-03 MSFT: one insider both sides nets to +6 -> a net buyer
    mar = con.execute(
        "select n_buyers, n_sellers, n_insiders, net_buyer_ratio from insider_net_buyers "
        "where ticker = 'MSFT' and month = date '2020-03-01'"
    ).fetchone()
    assert mar == (1, 0, 1, pytest.approx(1.0))
    con.close()


def test_full_build_without_insider_var_stays_green(tmp_path: Path) -> None:
    """The cn chain's full `dbt build` must not break when no insider var is given:
    the staging model degrades to an empty typed relation and all tests still pass."""
    cn_fixture = tmp_path / "cn_price_sample.parquet"
    pd.read_csv(WAREHOUSE / "fixtures" / "cn_price_sample.csv").to_parquet(cn_fixture, index=False)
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
                f"{{cn_price_path: {cn_fixture}}}",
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
    assert con.execute("select count(*) from stg_insider_form4").fetchone()[0] == 0
    assert con.execute("select count(*) from insider_net_buyers").fetchone()[0] == 0
    con.close()
