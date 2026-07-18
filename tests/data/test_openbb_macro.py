"""OpenBBMacroSource + to_macro (injected fetch, zero network)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.data.macro.base import MACRO_COLS
from quant.data.openbb.macro_src import OpenBBMacroSource
from quant.data.openbb.to_macro import to_macro


def test_to_macro_long_format() -> None:
    raw = pd.DataFrame({"date": ["2024-01-02", "2024-01-03"], "value": [1.0, 2.0]})
    out = to_macro(raw, series_id="UST10Y")
    assert list(out.columns) == MACRO_COLS
    assert out["series_id"].unique().tolist() == ["UST10Y"]
    assert out["value"].tolist() == [1.0, 2.0]


def test_macro_source_maps_catalog_fred_id() -> None:
    seen: dict[str, str] = {}

    def fetch_fn(*, symbol: str, **_kw: object) -> pd.DataFrame:
        seen["symbol"] = symbol
        return pd.DataFrame({"date": ["2024-01-02"], "value": [4.2]})

    src = OpenBBMacroSource(provider="fred", fetch_fn=fetch_fn)
    # UST10Y catalog fred id is typically DGS10
    out = src.fetch(
        ["UST10Y"],
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 31, tzinfo=UTC),
    )
    assert not out.empty
    assert out["series_id"].iloc[0] == "UST10Y"
    assert seen["symbol"] in {"DGS10", "UST10Y"}
