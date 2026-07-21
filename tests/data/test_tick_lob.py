"""Tick/LOB optional DataSource seam (G5.5 / qs-1yp.11) — hermetic contract tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.ingest import _SOURCE_BUILDERS, default_source_for
from quant.data.sources.raw_src import RawSource
from quant.data.tick.base import LOB_COLS, TICK_COLS, TickLobSource, empty_lob, empty_ticks
from quant.data.tick.recorded import RecordedTickLobSource


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _ticks() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [
                _ts("2024-01-02 14:30:00"),
                _ts("2024-01-02 14:30:01"),
                _ts("2024-01-02 15:00:00"),
            ],
            "price": [100.0, 100.1, 100.2],
            "size": [10.0, 5.0, 20.0],
            "side": ["B", "S", "B"],
        }
    )


def _lob() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00"), _ts("2024-01-02 14:31:00")],
            "bid_px": [99.9, 100.0],
            "bid_sz": [100.0, 80.0],
            "ask_px": [100.1, 100.2],
            "ask_sz": [90.0, 70.0],
        }
    )


def test_tick_lob_source_is_abc() -> None:
    with pytest.raises(TypeError):
        TickLobSource()  # type: ignore[abstract]


def test_tick_lob_source_is_not_sot() -> None:
    assert TickLobSource.is_sot is False
    assert RecordedTickLobSource.is_sot is False


def test_empty_helpers_have_canonical_columns() -> None:
    assert list(empty_ticks().columns) == TICK_COLS
    assert list(empty_lob().columns) == LOB_COLS
    assert empty_ticks().empty
    assert empty_lob().empty


def test_recorded_fetch_ticks_filters_window_and_sorts() -> None:
    sym = Symbol.parse("us.stock.AAPL")
    src = RecordedTickLobSource(ticks={str(sym): _ticks()})
    out = src.fetch_ticks(
        sym,
        datetime(2024, 1, 2, 14, 30, 0, tzinfo=UTC),
        datetime(2024, 1, 2, 14, 45, 0, tzinfo=UTC),
    )
    assert list(out.columns) == TICK_COLS
    assert len(out) == 2
    assert out["ts"].is_monotonic_increasing
    assert out["price"].tolist() == [100.0, 100.1]


def test_recorded_fetch_lob_filters_window() -> None:
    sym = Symbol.parse("us.stock.AAPL")
    src = RecordedTickLobSource(lob={str(sym): _lob()})
    out = src.fetch_lob(
        sym,
        datetime(2024, 1, 2, 14, 30, 30, tzinfo=UTC),
        datetime(2024, 1, 2, 15, 0, 0, tzinfo=UTC),
    )
    assert list(out.columns) == LOB_COLS
    assert len(out) == 1
    assert out["bid_px"].iloc[0] == 100.0


def test_recorded_missing_symbol_returns_empty_schema() -> None:
    src = RecordedTickLobSource()
    sym = Symbol.parse("us.stock.MSFT")
    ticks = src.fetch_ticks(sym, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC))
    lob = src.fetch_lob(sym, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC))
    assert list(ticks.columns) == TICK_COLS
    assert list(lob.columns) == LOB_COLS
    assert ticks.empty and lob.empty


def test_recorded_loads_from_parquet_root(tmp_path: Path) -> None:
    sym = Symbol.parse("us.stock.AAPL")
    root = tmp_path / "tick_lob"
    (root / "us.stock.AAPL").mkdir(parents=True)
    _ticks().to_parquet(root / "us.stock.AAPL" / "ticks.parquet")
    _lob().to_parquet(root / "us.stock.AAPL" / "lob.parquet")

    src = RecordedTickLobSource(root=root)
    ticks = src.fetch_ticks(
        sym,
        datetime(2024, 1, 2, tzinfo=UTC),
        datetime(2024, 1, 3, tzinfo=UTC),
    )
    lob = src.fetch_lob(
        sym,
        datetime(2024, 1, 2, tzinfo=UTC),
        datetime(2024, 1, 3, tzinfo=UTC),
    )
    assert len(ticks) == 3
    assert len(lob) == 2
    assert src.name == "recorded"


def test_tick_lob_not_in_default_ingest_builders() -> None:
    # Hard constraint: tick/LOB must never become the bars SoT path.
    assert "tick" not in _SOURCE_BUILDERS
    assert "lob" not in _SOURCE_BUILDERS
    assert "tick_lob" not in _SOURCE_BUILDERS
    assert "recorded" not in _SOURCE_BUILDERS


def test_default_bars_source_unchanged() -> None:
    s = default_source_for(Symbol.parse("us.stock.AAPL"))
    assert isinstance(s, RawSource)
