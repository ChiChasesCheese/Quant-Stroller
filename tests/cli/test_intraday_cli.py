"""quant ingest routes intraday timeframes to the EODHD intraday source + store. No network."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pandas as pd
import pytest
from click.testing import CliRunner

from quant.cli import cli
from quant.data.ingest import is_intraday, load_bars
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource
from quant.data.storage.intraday_store import IntradayStore


def test_is_intraday() -> None:
    assert is_intraday("1m")
    assert is_intraday("5m")
    assert is_intraday("1h")
    assert not is_intraday("1d")
    assert not is_intraday("1w")


def _fake_bars() -> pd.DataFrame:
    ts = pd.to_datetime(["2024-06-25 13:30", "2024-06-25 13:31"], utc=True)
    return pd.DataFrame(
        {"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    )


def test_ingest_intraday_routes_to_intraday_source_and_store(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with patch("quant.data.commands.load_bars", return_value=_fake_bars()) as lb:
        result = CliRunner().invoke(
            cli,
            ["ingest", "-s", "crypto.spot.BTC/USDT", "-t", "1m", "--start", "2024-06-25"],
        )
    assert result.exit_code == 0, result.output
    lb.assert_called_once()
    kwargs = lb.call_args.kwargs
    assert isinstance(kwargs["source"], EODHDIntradaySource)
    assert isinstance(kwargs["store"], IntradayStore)
    assert "2" in result.output  # rows reported


def test_ingest_daily_does_not_route_intraday() -> None:
    # daily keeps the existing path (do_ingest), not load_bars-intraday
    with (
        patch("quant.data.commands.load_bars") as lb,
        patch("quant.data.ingest.ingest") as do_ingest,
    ):
        do_ingest.return_value = _fake_bars()
        CliRunner().invoke(
            cli, ["ingest", "-s", "us.stock.AAPL", "-t", "1d", "--start", "2024-01-01"]
        )
    lb.assert_not_called()


def test_load_bars_intraday_rejects_naive_window(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Entry regression pin (qs-eeg): intraday timeframe + naive start/end -> TypeError with an
    explanation.

    The guard sits before source/store resolution, zero network, zero fornax. The daily path is
    unaffected (to_utc normalization is kept).
    """
    from quant.core.symbols import Symbol
    from quant.data.storage.intraday_store import IntradayStore

    sym = Symbol.parse("us.stock.AAPL")
    store = IntradayStore(root=tmp_path)
    with pytest.raises(TypeError, match="tz-aware"):
        load_bars(sym, start=datetime(2026, 6, 24), timeframe="1m", store=store)
    with pytest.raises(TypeError, match="tz-aware"):
        load_bars(
            sym,
            start=datetime(2026, 6, 24, tzinfo=UTC),
            end=datetime(2026, 6, 25),
            timeframe="5m",
            store=store,
        )
