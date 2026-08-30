"""stockanalysis.com bars adapter — the delisted-inclusive US equity source.

Synthetic payloads only, zero network. Three vendor behaviours carry the weight and are
pinned here: newest-first rows (the contract is ascending, deduped), a date-only ``t`` (so
a daily bar keys to UTC midnight with nothing to normalize), and a **301 to the acquirer**
for a remapped ticker — which must raise rather than hand back a different company's
history under the requested name.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.stockanalysis_src import StockAnalysisSource, SymbolRedirectedError


def _bar(date: str, close: float, adj: float | None = None, volume: float = 1_000.0) -> dict:
    return {
        "t": date,
        "o": close - 0.5,
        "h": close + 1.0,
        "l": close - 1.0,
        "c": close,
        "a": close if adj is None else adj,
        "v": volume,
    }


class _Resp:
    def __init__(self, body: dict[str, Any], status_code: int = 200) -> None:
        self._body = body
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return self._body


def _patched(monkeypatch: pytest.MonkeyPatch, body: dict[str, Any], status: int = 200) -> None:
    monkeypatch.setattr(
        "quant.data.sources.stockanalysis_src.requests.get",
        lambda *a, **k: _Resp(body, status),
    )


AAPL = Symbol("us", "stock", "AAPL")
WINDOW = {"start": datetime(2024, 1, 1, tzinfo=UTC), "end": datetime(2024, 12, 31, tzinfo=UTC)}


def test_parse_sorts_vendor_rows_ascending() -> None:
    """The endpoint ships newest-first; every panel builder assumes ascending."""
    out = StockAnalysisSource._parse(
        {"data": [_bar("2024-01-04", 12.0), _bar("2024-01-03", 11.0), _bar("2024-01-02", 10.0)]},
        adjusted=False,
    )

    assert out["ts"].is_monotonic_increasing
    assert out["close"].tolist() == [10.0, 11.0, 12.0]
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_parse_keys_daily_bars_to_utc_midnight_of_the_trading_date() -> None:
    """``t`` is date-only, so the close-time convention holds by construction — unlike the
    Yahoo v8 adapter, which has to floor a session-OPEN stamp to land here (qs-3jxz)."""
    out = StockAnalysisSource._parse({"data": [_bar("2024-01-02", 10.0)]}, adjusted=False)

    assert out.loc[0, "ts"] == pd.Timestamp("2024-01-02", tz="UTC")


def test_parse_dedups_a_repeated_date_keeping_the_last() -> None:
    out = StockAnalysisSource._parse(
        {"data": [_bar("2024-01-02", 10.0), _bar("2024-01-02", 10.5)]}, adjusted=False
    )

    assert len(out) == 1


def test_parse_scales_the_whole_bar_when_adjusted() -> None:
    """Dividend adjustment must move OHLC together or the intrabar geometry is a lie."""
    out = StockAnalysisSource._parse({"data": [_bar("2024-01-02", 10.0, adj=5.0)]}, adjusted=True)

    row = out.iloc[0]
    assert row["close"] == pytest.approx(5.0)
    assert row["open"] == pytest.approx(9.5 * 0.5)
    assert row["high"] == pytest.approx(11.0 * 0.5)
    assert row["low"] == pytest.approx(9.0 * 0.5)


def test_parse_accepts_the_enveloped_shape_too() -> None:
    """Without range/period the endpoint wraps the rows in a second ``data`` key; a caller
    who drops the params should get bars, not silence."""
    out = StockAnalysisSource._parse({"data": {"data": [_bar("2024-01-02", 10.0)]}})

    assert len(out) == 1


def test_parse_empty_payload_is_empty_typed_bars() -> None:
    out = StockAnalysisSource._parse({"data": []})

    assert out.empty
    assert str(out["ts"].dtype) == "datetime64[ns, UTC]"


def test_fetch_raises_on_a_ticker_the_vendor_remaps_to_its_acquirer() -> None:
    """WKME (WalkMe, taken out by SAP) answers ``{"status": 301, "destination":
    "/stocks/sap/"}``. Following that hands back SAP's history labelled WKME — the worst
    possible failure for an event study, so it is an error, not a fallback."""

    def _get(*_a: object, **_k: object) -> _Resp:
        return _Resp({"status": 301, "destination": "/stocks/sap/"})

    src = StockAnalysisSource()
    src_get = _get
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("quant.data.sources.stockanalysis_src.requests.get", src_get)
        with pytest.raises(SymbolRedirectedError) as excinfo:
            src.fetch_bars(Symbol("us", "stock", "WKME"), **WINDOW)

    assert excinfo.value.destination == "/stocks/sap/"


def test_fetch_unknown_symbol_is_empty_bars_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patched(monkeypatch, {"status": 404})

    assert StockAnalysisSource().fetch_bars(AAPL, **WINDOW).empty


def test_fetch_clips_to_the_requested_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """The endpoint only takes coarse range tokens, so the window is applied here."""
    _patched(
        monkeypatch,
        {
            "status": 200,
            "data": [_bar("2024-01-02", 10.0), _bar("2023-06-01", 9.0), _bar("2025-06-01", 20.0)],
        },
    )

    out = StockAnalysisSource().fetch_bars(AAPL, **WINDOW)

    assert out["ts"].tolist() == [pd.Timestamp("2024-01-02", tz="UTC")]


def test_fetch_rejects_markets_and_timeframes_it_does_not_serve() -> None:
    src = StockAnalysisSource()
    with pytest.raises(ValueError, match="does not support"):
        src.fetch_bars(Symbol("crypto", "spot", "BTC/USDT"), **WINDOW)
    with pytest.raises(ValueError, match="daily bars only"):
        src.fetch_bars(AAPL, **WINDOW, timeframe="1h")


def test_fetch_propagates_a_transport_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _patched(monkeypatch, {}, status=503)

    with pytest.raises(RuntimeError, match="503"):
        StockAnalysisSource().fetch_bars(AAPL, **WINDOW)
