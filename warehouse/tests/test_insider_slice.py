"""insider_form4 warehouse slice: raw parquet fixture -> stg_insider_form4 -> insider_net_buyers.

Asserts the contractual behaviors on top of the shared dbt build (conftest):
(1) A Form 4/A amendment overrides the original event (for the same issuer x insider x
transaction_date x code only the rows from the latest filing are kept); (2) filing_date <
transaction_date (inverted dates) = data fault, dropped by staging, with the singular test
assert_insider_acceptance_not_before_transaction as the zero-residue backstop (PIT hard line: the
signal time is the filing/acceptance date, not the transaction date); (3) the mart counts heads, not
shares, and only counts P/S.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

pytest.importorskip("dbt.adapters.duckdb")


def test_staging_applies_amendments_and_drops_date_inversions(
    warehouse_db: dict[str, Path],
) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
    n_raw = con.execute(
        f"select count(*) from read_parquet('{warehouse_db['insider']}')"
    ).fetchone()[0]
    # fixture: 8 rows - 1 amendment-superseded original (A1) - 1 date-inverted fault (B1)
    assert n_raw == 8
    assert con.execute("select count(*) from stg_insider_form4").fetchone()[0] == 6
    accs = [r[0] for r in con.execute("select accession from stg_insider_form4").fetchall()]
    assert "A1" not in accs  # 4/A A9 overrode the original event
    assert "B1" not in accs  # filing before transaction = fault, cleaned out
    amended = con.execute("select shares from stg_insider_form4 where accession = 'A9'").fetchone()[
        0
    ]
    assert amended == 120.0  # the corrected line item is the surviving one
    con.close()


def test_mart_counts_insiders_not_shares(warehouse_db: dict[str, Path]) -> None:
    con = duckdb.connect(str(warehouse_db["db"]))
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
