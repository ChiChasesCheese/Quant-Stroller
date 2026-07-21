"""SEC EDGAR bulk (Financial Statement Data Sets) parser — TDD spec.

The bulk quarterly zips carry two TSVs: ``sub.txt`` (one row per filing: adsh,
cik, form, period, filed, fy, fp, ...) and ``num.txt`` (one row per numeric XBRL
fact: adsh, tag, version, coreg, ddate, qtrs, uom, value). ``parse_quarter``
joins them into the SAME long-format record schema the live companyfacts path
uses (``RECORD_COLS``), normalizing tag drift into five canonical concepts.
Synthetic frames only — zero network.
"""

from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS
from quant.data.fundamentals.bulk import parse_quarter


def _sub(rows: list[dict]) -> pd.DataFrame:
    base = {
        "adsh": "0000000001-24-000001",
        "cik": 1,
        "name": "ALPHA CORP",
        "form": "10-Q",
        "period": 20240331,
        "fy": 2024,
        "fp": "Q1",
        "filed": 20240501,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


def _num(rows: list[dict]) -> pd.DataFrame:
    base = {
        "adsh": "0000000001-24-000001",
        "tag": "NetIncomeLoss",
        "version": "us-gaap/2024",
        "coreg": None,
        "segments": None,
        "ddate": 20240331,
        "qtrs": 1,
        "uom": "USD",
        "value": 5.0,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


def test_tag_drift_normalizes_to_one_canonical_row_preferring_modern_tag() -> None:
    # post-ASC-606 filing reports the same revenue under both the legacy and the
    # new tag: exactly ONE canonical "Revenues" row survives, the preferred tag's.
    num = _num(
        [
            {"tag": "Revenues", "value": 100.0},
            {"tag": "RevenueFromContractWithCustomerExcludingAssessedTax", "value": 100.5},
        ]
    )
    df = parse_quarter(_sub([{}]), num)
    rev = df[df["concept"] == "Revenues"]
    assert len(rev) == 1
    assert rev.iloc[0]["value"] == 100.0  # "Revenues" outranks the ASC-606 tag


def test_durations_derive_period_start_and_instants_stay_nat() -> None:
    num = _num(
        [
            {"tag": "Assets", "qtrs": 0, "value": 1000.0},
            {"tag": "NetIncomeLoss", "qtrs": 1, "value": 5.0},
            {"tag": "NetIncomeLoss", "qtrs": 4, "ddate": 20231231, "value": 20.0},
        ]
    )
    df = parse_quarter(_sub([{}]), num)
    assets = df[df["concept"] == "Assets"].iloc[0]
    assert pd.isna(assets["period_start"])  # instant fact -> NaT (like the live path)
    dur = (df["period_end"] - df["period_start"]).dt.days.dropna().sort_values()
    # compatible with pit.select_duration windows: quarterly ~90d, annual ~365d
    assert 80 <= dur.iloc[0] <= 100
    assert 350 <= dur.iloc[1] <= 380


def test_custom_tags_subsidiary_rows_and_non_usd_are_dropped() -> None:
    num = _num(
        [
            {},  # the one good row
            {"tag": "NetIncomeLoss", "version": "0000000001-24-000001"},  # custom extension
            {"tag": "MyCustomRevenueTag"},  # unmapped tag
            {"tag": "NetIncomeLoss", "coreg": "SubsidiaryCo"},  # not parent-company
            {"tag": "NetIncomeLoss", "uom": "EUR"},  # foreign currency
            {"tag": "Assets", "qtrs": 0, "uom": "shares"},  # not a money fact
            {"tag": "NetIncomeLoss", "value": None},  # empty value
        ]
    )
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 1
    assert df.iloc[0]["value"] == 5.0


def test_eps_per_share_unit_is_kept() -> None:
    num = _num([{"tag": "EarningsPerShareDiluted", "uom": "USD-per-shares", "value": 1.25}])
    df = parse_quarter(_sub([{}]), num)
    assert df.iloc[0]["concept"] == "EPS"
    assert df.iloc[0]["unit"] == "USD-per-shares"


def test_restatement_is_a_new_vintage_row_not_an_overwrite() -> None:
    # the same period re-reported by a later 10-K: BOTH rows survive with their
    # own filed_date (vintage) — pit.first_announced picks the first print later.
    sub = _sub(
        [
            {},
            {"adsh": "0000000001-25-000009", "form": "10-K", "filed": 20250215},
        ]
    )
    num = _num(
        [
            {"value": 5.0},
            {"adsh": "0000000001-25-000009", "value": 5.4},  # restated figure
        ]
    )
    df = parse_quarter(sub, num)
    assert len(df) == 2
    assert sorted(df["value"]) == [5.0, 5.4]
    assert df["filed_date"].nunique() == 2


def test_forward_dated_period_end_vendor_typo_is_dropped() -> None:
    # real 2024q2 carries e.g. a 10-Q filed 2024-05-14 with ddate 2024-12-31 — a
    # fat-fingered period that would poison seasonal joins. filed < period_end is
    # impossible for a real report, so such rows are dropped as vendor faults.
    num = _num([{}, {"ddate": 20241231, "value": 9.9}])
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 1
    assert df.iloc[0]["value"] == 5.0


def test_out_of_bounds_date_typo_is_dropped_not_a_crash() -> None:
    # real archive carries ddate typos like 29230630 (year 2923) — beyond pandas'
    # ns timestamp range; the row is garbage and must be coerced away, not raise.
    num = _num([{}, {"ddate": 29230630, "value": 7.7}])
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 1
    assert df.iloc[0]["value"] == 5.0


def test_cik_to_ticker_maps_and_unmapped_falls_back_to_cik() -> None:
    sub = _sub([{}, {"adsh": "x-2", "cik": 2}])
    num = _num([{}, {"adsh": "x-2"}])
    df = parse_quarter(sub, num, cik_to_ticker={"0000000001": "AAA"})
    by_cik = df.set_index("cik")["ticker"]
    assert by_cik["0000000001"] == "AAA"
    assert by_cik["0000000002"] == "0000000002"  # unique fallback keeps the store key sane


def test_parse_quarter_emits_record_schema_with_pit_filed_date() -> None:
    df = parse_quarter(_sub([{}]), _num([{}]))
    assert list(df.columns) == RECORD_COLS
    assert len(df) == 1
    row = df.iloc[0]
    assert row["concept"] == "NetIncome"  # canonical, not the raw tag
    assert str(row["filed_date"].date()) == "2024-05-01"  # PIT anchor from sub.filed
    assert row["filed_date"].tz is not None  # UTC like the live path
    assert str(row["period_end"].date()) == "2024-03-31"
    assert row["cik"] == "0000000001"  # zero-padded, joinable with submissions API
    assert row["value"] == 5.0
    assert row["form"] == "10-Q"


def test_segment_disaggregation_rows_are_dropped() -> None:
    """FSDS ``num.txt`` carries disaggregated facts (product/geography) under the SAME tag as
    the consolidated total — 66% of rows in a 2026q1 zip have a ``segments`` dimension. Keeping
    them lets a segment line masquerade as total revenue (the cross-source check against FMP
    caught NVDA 2025-10 at 4.3B vs the real 57.0B). Only dimensionless totals are consolidated."""
    num = _num(
        [
            # segment rows FIRST: which row survives dedupe is otherwise arbitrary ordering,
            # which is exactly how a 4.3B segment line became NVDA's "total revenue"
            {"tag": "Revenues", "value": 42.0, "segments": "ProductOrServiceAxis=DataCenter"},
            {"tag": "Revenues", "value": 12.0, "segments": "StatementGeographicalAxis=US"},
            {"tag": "Revenues", "value": 570.0, "segments": None},
        ]
    )
    rev = parse_quarter(_sub([{}]), num)
    rev = rev[rev["concept"] == "Revenues"]
    assert len(rev) == 1
    assert rev.iloc[0]["value"] == 570.0


def test_missing_segments_column_still_parses() -> None:
    """Pre-2025 zips have no ``segments`` column at all — absence must not break the parser."""
    num = _num([{"tag": "Revenues", "value": 100.0}]).drop(columns=["segments"], errors="ignore")
    assert len(parse_quarter(_sub([{}]), num)) == 1


def test_share_count_fact_with_shares_uom_is_kept_as_its_own_concept() -> None:
    """qs-aj8: CommonStockSharesOutstanding carries uom == "shares", not "USD" — it must
    survive as its OWN canonical concept (not merged with the other share tags), since
    quant.alpha.net_share_issuance.SHARE_CONCEPTS reads bulk records by this literal name."""
    num = _num(
        [{"tag": "CommonStockSharesOutstanding", "qtrs": 0, "uom": "shares", "value": 123456.0}]
    )
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["concept"] == "CommonStockSharesOutstanding"
    assert row["unit"] == "shares"
    assert row["value"] == 123456.0
    assert pd.isna(row["period_start"])  # instant fact, like Assets


def test_share_count_fact_is_case_insensitive_on_uom_but_rejects_non_share_units() -> None:
    num = _num(
        [
            {"tag": "CommonStockSharesIssued", "qtrs": 0, "uom": "Shares", "value": 10.0},
            # a share-count tag under a bogus non-share unit is not a usable count
            {"tag": "CommonStockSharesIssued", "qtrs": 0, "uom": "USD", "value": 99.0},
        ]
    )
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 1
    assert df.iloc[0]["value"] == 10.0


def test_money_concept_still_rejects_shares_uom() -> None:
    """The USD-prefix guard must still apply to non-share concepts — a NetIncomeLoss fact
    mistakenly carrying uom "shares" is not a dollar amount and must be dropped."""
    num = _num([{"tag": "NetIncomeLoss", "uom": "shares", "value": 42.0}])
    assert parse_quarter(_sub([{}]), num).empty


def test_all_four_share_tags_are_distinct_concepts_and_survive_together() -> None:
    num = _num(
        [
            {"tag": "CommonStockSharesOutstanding", "qtrs": 0, "uom": "shares", "value": 1.0},
            {
                "tag": "WeightedAverageNumberOfDilutedSharesOutstanding",
                "qtrs": 1,
                "uom": "shares",
                "value": 2.0,
            },
            {
                "tag": "WeightedAverageNumberOfSharesOutstandingBasic",
                "qtrs": 1,
                "uom": "shares",
                "value": 3.0,
            },
            {"tag": "CommonStockSharesIssued", "qtrs": 0, "uom": "shares", "value": 4.0},
        ]
    )
    df = parse_quarter(_sub([{}]), num)
    assert len(df) == 4
    assert set(df["concept"]) == {
        "CommonStockSharesOutstanding",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "CommonStockSharesIssued",
    }
