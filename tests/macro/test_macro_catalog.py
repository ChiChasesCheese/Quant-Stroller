"""Macro series catalog + base contract. No network."""

from __future__ import annotations

import pytest

from quant.data.macro.base import MACRO_COLS, MacroAccessError, empty_series
from quant.data.macro.catalog import SERIES, MacroSeries, get_series


def test_macro_cols_and_empty() -> None:
    assert MACRO_COLS == ["series_id", "date", "value"]
    df = empty_series()
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_catalog_has_core_series() -> None:
    for sid in ("UST3M", "UST2Y", "UST5Y", "UST10Y", "UST30Y", "VIX", "DXY", "HYG", "LQD"):
        assert sid in SERIES, sid


def test_ust10y_mapping() -> None:
    s = SERIES["UST10Y"]
    assert isinstance(s, MacroSeries)
    assert s.kind == "rate"
    assert s.eodhd == "US10Y.GBOND"
    assert s.yahoo == "^TNX"


def test_rate_series_yahoo_scale_is_plain_percent() -> None:
    """Yahoo v8 chart prints ^TNX as 4.72 (percent) since 2026 — no x10 legacy scale."""
    assert SERIES["UST10Y"].yahoo_scale == pytest.approx(1.0)
    assert SERIES["UST3M"].yahoo_scale == pytest.approx(1.0)


def test_cross_market_risk_reference_series() -> None:
    # Global risk-asset references for the cross-market consistency study:
    # different markets (US equity / EM equity / FX / crypto), all priced.
    for sid in ("SPX", "EEM", "EURUSD", "BTC", "ETH"):
        assert sid in SERIES, sid
        assert SERIES[sid].kind == "price"
    assert SERIES["BTC"].eodhd == "BTC-USD.CC"
    assert SERIES["ETH"].eodhd == "ETH-USD.CC"
    assert SERIES["ETH"].yahoo == "ETH-USD"
    assert SERIES["EURUSD"].eodhd == "EURUSD.FOREX"


def test_index_and_price_kinds() -> None:
    assert SERIES["VIX"].kind == "index"
    assert SERIES["DXY"].kind == "index"
    assert SERIES["HYG"].kind == "price"
    assert SERIES["LQD"].kind == "price"


def test_vol_term_structure_series_are_cboe_backed() -> None:
    for sid in ("VIX9D", "VIX3M", "VIX6M", "VVIX"):
        assert sid in SERIES, sid
        assert SERIES[sid].kind == "index"
        assert SERIES[sid].cboe == sid  # file stem == canonical id
    # Non-vol series carry no CBOE stem (composite falls through to Yahoo).
    assert SERIES["SPX"].cboe is None
    assert SERIES["VIX"].cboe is None


def test_get_series_unknown_raises() -> None:
    with pytest.raises(KeyError):
        get_series("NOPE")


def test_macro_access_error_is_exception() -> None:
    assert issubclass(MacroAccessError, Exception)
