"""Canonical macro-series catalog: one id, mapped to each vendor's symbol.

The canonical id (``UST10Y``, ``VIX``, ...) is what the rest of the codebase
keys off; the catalog translates it to the per-vendor symbol and records the
quirks needed to normalize values to a single convention:

* ``kind`` — ``rate`` (a yield in %), ``index`` (VIX/DXY level), or ``price``
  (a tradeable ETF; total-return / adjusted close is the meaningful "value").
* ``yahoo_scale`` — Yahoo quotes the CBOE rate indices x10 (``^TNX`` prints
  ``43.9`` for a 4.39% 10y yield); EODHD's ``.GBOND`` is the plain yield. The
  scale brings Yahoo onto the EODHD/percent convention so the two sources are
  interchangeable in the cache."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MacroSeries:
    id: str
    kind: str  # "rate" | "index" | "price"
    eodhd: str | None
    yahoo: str | None
    yahoo_scale: float = 1.0
    description: str = ""


_SERIES = [
    MacroSeries("UST3M", "rate", "US3M.GBOND", "^IRX", 0.1, "US 3-month T-bill yield (%)"),
    MacroSeries("UST2Y", "rate", "US2Y.GBOND", None, 0.1, "US 2-year Treasury yield (%)"),
    MacroSeries("UST5Y", "rate", "US5Y.GBOND", "^FVX", 0.1, "US 5-year Treasury yield (%)"),
    MacroSeries("UST10Y", "rate", "US10Y.GBOND", "^TNX", 0.1, "US 10-year Treasury yield (%)"),
    MacroSeries("UST30Y", "rate", "US30Y.GBOND", "^TYX", 0.1, "US 30-year Treasury yield (%)"),
    MacroSeries("VIX", "index", "VIX.INDX", "^VIX", 1.0, "CBOE volatility index"),
    MacroSeries("DXY", "index", "DXY.INDX", "DX-Y.NYB", 1.0, "US dollar index"),
    MacroSeries(
        "HYG", "price", "HYG.US", "HYG", 1.0, "iShares high-yield credit ETF (total return)"
    ),
    MacroSeries("LQD", "price", "LQD.US", "LQD", 1.0, "iShares IG credit ETF (total return)"),
    # Cross-market risk-asset references — different markets sharing one global
    # risk-on/off pulse, used to test the indicators' cross-market consistency.
    MacroSeries("SPX", "price", "SPY.US", "SPY", 1.0, "US equity (SPY total return)"),
    MacroSeries("EEM", "price", "EEM.US", "EEM", 1.0, "Emerging-market equity (total return)"),
    MacroSeries("EURUSD", "price", "EURUSD.FOREX", "EURUSD=X", 1.0, "EUR/USD spot"),
    MacroSeries("BTC", "price", "BTC-USD.CC", "BTC-USD", 1.0, "Bitcoin / USD"),
]

SERIES: dict[str, MacroSeries] = {s.id: s for s in _SERIES}


def get_series(series_id: str) -> MacroSeries:
    if series_id not in SERIES:
        raise KeyError(f"unknown macro series {series_id!r}; known: {sorted(SERIES)}")
    return SERIES[series_id]
