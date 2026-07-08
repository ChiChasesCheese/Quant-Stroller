"""Turn ``quant.reports`` DataFrame outputs into chart-ready JSON.

The only new logic in the web tier. Dates become ``YYYY-MM-DD`` strings and NaNs
become ``None`` so the payload is valid JSON that charting libraries consume directly.
"""

from __future__ import annotations

import math

import pandas as pd


def _iso_index(df: pd.DataFrame) -> list[str]:
    return [pd.Timestamp(i).date().isoformat() for i in df.index]


def _clean(value: object) -> float | None:
    number = float(value)  # type: ignore[arg-type]
    return None if math.isnan(number) else number


def frame_to_series(df: pd.DataFrame) -> dict[str, object]:
    """A time-indexed frame -> ``{index: [iso], series: {col: [float|None]}}``."""
    return {
        "index": _iso_index(df),
        "series": {str(col): [_clean(v) for v in df[col]] for col in df.columns},
    }


def series_to_bar(s: pd.Series) -> dict[str, object]:
    """A labelled ``Series`` -> ``{labels: [...], values: [...]}`` for a bar chart.

    Weights shouldn't be NaN, but a bar chart can't render ``None`` — guard to 0.0.
    """
    return {
        "labels": [str(i) for i in s.index],
        "values": [0.0 if pd.isna(v) else float(v) for v in s],
    }


def matrix_to_heatmap(df: pd.DataFrame) -> dict[str, object]:
    """A square (labels x labels) frame -> ``{labels: [...], matrix: [[...]]}``."""
    return {
        "labels": [str(c) for c in df.columns],
        "matrix": [[float(v) for v in row] for row in df.to_numpy()],
    }


def frame_to_table(df: pd.DataFrame) -> dict[str, object]:
    """A non-time-indexed frame -> ``{columns: [...], rows: [[scalar|None]]}`` (NaN -> None)."""

    def cell(v: object) -> object:
        if isinstance(v, float) and math.isnan(v):
            return None
        if isinstance(v, float):
            return v
        if hasattr(v, "item"):  # numpy scalar
            v = v.item()
        return None if v is None else (v if isinstance(v, (int, float, str, bool)) else str(v))

    return {
        "columns": [str(c) for c in df.columns],
        "rows": [[cell(v) for v in row] for row in df.to_numpy().tolist()],
    }
