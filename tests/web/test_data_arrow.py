"""Spec for the Arrow IPC serialization helper (web data tier)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow as pa

from quant.web.arrow import df_to_ipc


def _roundtrip(df: pd.DataFrame) -> pa.Table:
    return pa.ipc.open_stream(df_to_ipc(df)).read_all()


def test_datetime_index_becomes_date_column() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"], utc=True)
    df = pd.DataFrame({"close": [1.0, 2.0]}, index=idx)

    table = _roundtrip(df)

    assert table.column_names == ["date", "close"]
    assert table.num_rows == 2
    assert str(table.schema.field("date").type) == "date32[day]"


def test_plain_columns_pass_through_and_nan_survives() -> None:
    df = pd.DataFrame({"code": ["A", "B"], "value": [np.nan, 3.0]})

    table = _roundtrip(df)

    assert table.column_names == ["code", "value"]
    assert table.column("value").to_pylist() == [None, 3.0]
