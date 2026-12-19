"""PolymarketSource: slug -> Gamma metadata -> CLOB prices -> daily probability bars. Zero
network."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.polymarket.source import PolymarketSource

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "polymarket"
_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _resp(payload: object) -> Mock:
    m = Mock()
    m.status_code = 200
    m.json.return_value = payload
    return m


def _recorded(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _fetch() -> pd.DataFrame:
    markets = _recorded("markets_resolved")
    prices = _recorded("prices_history_resolved_12h")
    with patch(
        "quant.data.polymarket.api.requests.get", side_effect=[_resp(markets[:1]), _resp(prices)]
    ):
        return PolymarketSource().fetch_bars(
            Symbol.parse(
                "polymarket.binary.will-donald-trump-win-the-2024-us-presidential-election"
            ),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 11, 30, tzinfo=UTC),
        )


def test_symbol_parses_hyphenated_slug() -> None:
    s = Symbol.parse("polymarket.binary.fed-decision-in-july-825")
    assert s.market_full == "polymarket.binary"
    assert s.code == "fed-decision-in-july-825"


def test_bars_contract_probability_close() -> None:
    df = _fetch()
    assert list(df.columns) == _COLS
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["close"].between(0.0, 1.0).all()
    assert (df["volume"] == 0.0).all()  # the endpoint has no per-day volume, docstring contract
    assert (df["high"] >= df["low"]).all()
    # two points per day at 12h -> the daily bar should aggregate, not pass points through
    assert len(df) < len(_recorded("prices_history_resolved_12h")["history"])


def test_unsupported_market_and_timeframe_rejected() -> None:
    src = PolymarketSource()
    with pytest.raises(ValueError, match="polymarket"):
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
        )
    with pytest.raises(ValueError, match="1d"):
        src.fetch_bars(
            Symbol.parse("polymarket.binary.x"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
            timeframe="1m",
        )


def test_unknown_slug_returns_empty() -> None:
    with patch("quant.data.polymarket.api.requests.get", return_value=_resp([])):
        df = PolymarketSource().fetch_bars(
            Symbol.parse("polymarket.binary.does-not-exist"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
        )
    assert df.empty
    assert list(df.columns) == _COLS


def test_registry_default_source() -> None:
    from quant.data.ingest import default_source_for

    src = default_source_for(Symbol.parse("polymarket.binary.anything"))
    assert isinstance(src, PolymarketSource)
