"""quant.data.raw — dividend / splits / sentiment read-time views (qs-tcl/gsu/3w1).

Synthetic raw fixtures matching the EODHD JSON the archiver writes (ADR-0006):
``div`` `[{date, value, unadjustedValue, currency, period, ...}]`, ``splits``
`[{date, split:"N/D"}]`, ``sentiments`` `[{date, count, normalized}]`. These readers
are off the bars critical path (adjusted_close bakes returns); they feed their own
axes, so the contract pinned here is: canonical UTC ``ts``, vendor→float parsing,
share-class dot→dash fallback, missing→empty, and PIT-friendly dedup+sort.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.data.raw import raw_dividends, raw_sentiments, raw_splits


@pytest.fixture()
def events(tmp_path: Path) -> Path:
    base = tmp_path / "raw" / "eodhd"
    (base / "div" / "US").mkdir(parents=True)
    (base / "splits" / "US").mkdir(parents=True)
    (base / "sentiments" / "US").mkdir(parents=True)
    (base / "div" / "US" / "DIVCO.json").write_text(
        json.dumps(
            [
                {
                    "date": "2023-02-10",
                    "declarationDate": "2023-01-15",
                    "recordDate": "2023-02-13",
                    "paymentDate": "2023-02-27",
                    "period": "Quarterly",
                    "value": 0.5,
                    "unadjustedValue": 1.0,
                    "currency": "USD",
                },
                {
                    "date": "2023-05-10",
                    "period": "Quarterly",
                    "value": 0.55,
                    "unadjustedValue": 1.1,
                    "currency": "USD",
                },
            ]
        )
    )
    # BRK-B archived with a dash; queried below with the dotted ticker
    (base / "div" / "US" / "BRK-B.json").write_text(
        json.dumps(
            [{"date": "2024-01-02", "value": 0.0, "unadjustedValue": 0.0, "currency": "USD"}]
        )
    )
    (base / "splits" / "US" / "SPLITCO.json").write_text(
        json.dumps(
            [
                {"date": "1999-02-26", "split": "2.000000/1.000000"},  # 2-for-1 -> 2.0
                {"date": "2015-06-15", "split": "3.000000/2.000000"},  # 3-for-2 -> 1.5
            ]
        )
    )
    (base / "sentiments" / "US" / "SENTCO.json").write_text(
        json.dumps(
            [  # deliberately out of order + a dupe date to test dedup+sort
                {"date": "2023-03-02", "count": 5, "normalized": 0.42},
                {"date": "2023-03-01", "count": 1, "normalized": -0.10},
                {"date": "2023-03-02", "count": 9, "normalized": 0.99},
            ]
        )
    )
    return tmp_path


def test_dividends_reads_ex_date_utc_and_values(events: Path) -> None:
    df = raw_dividends("DIVCO", root=events)
    assert list(df.columns) == ["ts", "value", "unadjusted", "currency", "period"]
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].min().date().isoformat() == "2023-02-10"  # ex-date is the PIT stamp
    assert df["value"].tolist() == [0.5, 0.55]
    assert df["unadjusted"].tolist() == [1.0, 1.1]
    assert df["currency"].tolist() == ["USD", "USD"]


def test_splits_parses_new_over_old_ratio(events: Path) -> None:
    df = raw_splits("SPLITCO", root=events)
    assert list(df.columns) == ["ts", "ratio"]
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ratio"].tolist() == [2.0, 1.5]  # "2/1"->2.0, "3/2"->1.5


def test_sentiments_reads_normalized_count_deduped_sorted(events: Path) -> None:
    df = raw_sentiments("SENTCO", root=events)
    assert list(df.columns) == ["ts", "normalized", "count"]
    assert str(df["ts"].dt.tz) == "UTC"
    # out-of-order input sorted; duplicate 03-02 collapsed to one row (last wins)
    assert df["ts"].dt.strftime("%Y-%m-%d").tolist() == ["2023-03-01", "2023-03-02"]
    assert df["normalized"].tolist() == [-0.10, 0.99]
    assert df["count"].tolist() == [1, 9]


def test_dividend_share_class_dot_falls_back_to_dash(events: Path) -> None:
    df = raw_dividends("BRK.B", root=events)  # dotted query -> dashed file
    assert not df.empty
    assert df["ts"].min().date().isoformat() == "2024-01-02"


@pytest.mark.parametrize("reader", [raw_dividends, raw_splits, raw_sentiments])
def test_missing_symbol_returns_typed_empty(events: Path, reader) -> None:  # type: ignore[no-untyped-def]
    df = reader("GHOST", root=events)
    assert df.empty and len(df.columns) >= 2  # canonical empty, not a KeyError


def test_sentiment_window_filter_accepts_str_dates(events: Path) -> None:
    df = raw_sentiments("SENTCO", root=events, start="2023-03-02")
    assert df["ts"].dt.strftime("%Y-%m-%d").tolist() == ["2023-03-02"]
