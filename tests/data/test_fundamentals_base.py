from __future__ import annotations

from quant.data.fundamentals.base import RECORD_COLS, FundamentalSource, empty_records


def test_record_cols_and_empty() -> None:
    assert RECORD_COLS == [
        "ticker",
        "cik",
        "concept",
        "period_start",
        "period_end",
        "filed_date",
        "value",
        "form",
        "unit",
    ]
    df = empty_records()
    assert list(df.columns) == RECORD_COLS
    assert df.empty


def test_source_is_abstract() -> None:
    assert hasattr(FundamentalSource, "fetch")
    assert getattr(FundamentalSource.fetch, "__isabstractmethod__", False)
