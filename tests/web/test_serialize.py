"""Spec for the web serialization module: DataFrame -> chart-ready JSON."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.web.serialize import frame_to_series, frame_to_table, matrix_to_heatmap, series_to_bar


def test_frame_to_series_iso_dates_and_columns() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"], utc=True)
    df = pd.DataFrame({"total": [1.0, 2.0], "factor": [0.5, 1.5]}, index=idx)

    out = frame_to_series(df)

    assert out["index"] == ["2020-01-02", "2020-01-03"]
    assert out["series"]["total"] == [1.0, 2.0]
    assert out["series"]["factor"] == [0.5, 1.5]


def test_frame_to_series_nan_becomes_none() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"], utc=True)
    df = pd.DataFrame({"x": [np.nan, 3.0]}, index=idx)

    out = frame_to_series(df)

    assert out["series"]["x"] == [None, 3.0]


def test_matrix_to_heatmap_is_square_and_labeled() -> None:
    df = pd.DataFrame([[1.0, 0.2], [0.2, 1.0]], index=["mom", "value"], columns=["mom", "value"])

    out = matrix_to_heatmap(df)

    assert out["labels"] == ["mom", "value"]
    assert out["matrix"] == [[1.0, 0.2], [0.2, 1.0]]


def test_frame_to_table_drops_index_nan_to_none() -> None:
    df = pd.DataFrame({"family": ["a", "b"], "sharpe": [1.5, np.nan]})
    out = frame_to_table(df)
    assert out["columns"] == ["family", "sharpe"]
    assert out["rows"] == [["a", 1.5], ["b", None]]


def test_frame_to_table_numpy_scalar_via_item() -> None:
    """Object-dtype numpy scalars must round-trip through ``.item()`` to JSON scalars."""
    df = pd.DataFrame({"n": pd.Series([np.int64(7)], dtype=object)})
    out = frame_to_table(df)
    assert out["rows"] == [[7]]
    assert isinstance(out["rows"][0][0], int)


def test_series_to_bar_labels_and_values() -> None:
    s = pd.Series([0.3, -0.2], index=["AAPL", "MSFT"])
    out = series_to_bar(s)
    assert out["labels"] == ["AAPL", "MSFT"]
    assert out["values"] == [0.3, -0.2]


def test_series_to_bar_nan_becomes_zero() -> None:
    s = pd.Series([np.nan, 1.0], index=["AAPL", "MSFT"])
    out = series_to_bar(s)
    assert out["values"] == [0.0, 1.0]
