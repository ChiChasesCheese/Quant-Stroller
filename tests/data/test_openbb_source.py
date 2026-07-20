"""OpenBBSource implements DataSource via an injectable fetch seam (zero network)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.openbb.source import (
    YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS,
    OpenBBSource,
    _interval,
)


def _fake_fetch(**_kwargs: object) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [1.0, 2.0],
            "high": [1.5, 2.5],
            "low": [0.9, 1.8],
            "close": [1.1, 2.2],
            "volume": [100, 200],
        }
    )


def test_fetch_bars_returns_datasource_contract() -> None:
    src = OpenBBSource(provider="yfinance", fetch_fn=_fake_fetch)
    out = src.fetch_bars(
        Symbol.parse("us.stock.AAPL"),
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 10, tzinfo=UTC),
    )
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(out) == 2
    assert out["close"].iloc[-1] == 2.2


def test_fetch_bars_without_fetch_fn_requires_openbb_package() -> None:
    src = OpenBBSource(provider="yfinance")
    with pytest.raises(Exception) as ei:
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 10, tzinfo=UTC),
        )
    # Either unavailable (no extra) or a downstream provider error — never silent empty.
    assert ei.value is not None


def test_interval_maps_5m() -> None:
    assert _interval("5m") == "5m"


def test_interval_rejects_unknown_timeframe() -> None:
    with pytest.raises(ValueError, match="unsupported timeframe"):
        _interval("3m")


def test_fetch_bars_5m_passes_timeframe_to_fetch_fn() -> None:
    seen: dict[str, object] = {}

    def capture(**kwargs: object) -> pd.DataFrame:
        seen.update(kwargs)
        return pd.DataFrame(
            {
                "date": ["2026-07-18T14:30:00Z", "2026-07-18T14:35:00Z"],
                "open": [500.0, 500.5],
                "high": [501.0, 501.5],
                "low": [499.0, 500.0],
                "close": [500.5, 501.0],
                "volume": [1000, 1100],
            }
        )

    src = OpenBBSource(provider="yfinance", fetch_fn=capture)
    out = src.fetch_bars(
        Symbol.parse("us.etf.SPY"),
        datetime(2026, 7, 1, tzinfo=UTC),
        datetime(2026, 7, 18, tzinfo=UTC),
        timeframe="5m",
    )
    assert seen["timeframe"] == "5m"
    assert seen["provider"] == "yfinance"
    assert seen["symbol"] == "SPY"
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(out) == 2
    assert str(out["ts"].dt.tz) == "UTC"


def test_yfinance_intraday_depth_constant_documents_60d_limit() -> None:
    """yfinance intraday history is shallow (~60d); archive forward, don't backfill."""
    assert YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS == 60
