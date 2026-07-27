"""IBSource implements DataSource via an injectable fetch seam (zero network).

Mirrors the peer adapters' contract tests: column order, UTC tz, ascending sort, market
support. Those are not decoration -- every downstream consumer (ingest, panels, engines) reads
that contract and nothing re-checks it, so an adapter that returns local-time or unsorted bars
corrupts everything silently downstream.

Two things here are IB-specific and carry more weight than the shape checks:

* **IB returns bars outside the requested window.** A request for Jan-Mar 2025 came back with
  data from 2024-11-20 -- IB pads to fill its own duration units. A source that passed that
  through would hand a backtest bars from before its declared start, which is a look-ahead the
  engine cannot see because the bars look perfectly ordinary.
* **The instrument-id spelling is IB's, not ours.** ``us.stock.AAPL`` is ``AAPL.NASDAQ`` to IB;
  the exchange is part of the identity and cannot be guessed from the ticker.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from quant.core.symbols import Symbol


def _bar(ts_ns: int, o: float, h: float, lo: float, c: float, v: float) -> SimpleNamespace:
    """A stand-in for a Nautilus ``Bar`` -- only the attributes the source reads."""
    return SimpleNamespace(ts_event=ts_ns, open=o, high=h, low=lo, close=c, volume=v)


def _fake_fetch(**_kwargs: object) -> list[object]:
    # 2025-01-02, 2025-01-03 (UTC midnight), deliberately returned newest-first so the
    # sort is actually exercised rather than accidentally satisfied.
    return [
        _bar(1735862400_000000000, 2.0, 2.5, 1.8, 2.2, 200),
        _bar(1735776000_000000000, 1.0, 1.5, 0.9, 1.1, 100),
    ]


def test_fetch_bars_returns_the_datasource_contract() -> None:
    from quant.data.sources.ib_source import IBSource

    out = IBSource(fetch_fn=_fake_fetch).fetch_bars(
        Symbol.parse("us.stock.AAPL"),
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime(2025, 1, 10, tzinfo=UTC),
    )
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(out) == 2
    assert out["ts"].dt.tz is not None and str(out["ts"].dt.tz) == "UTC"
    assert out["ts"].is_monotonic_increasing
    assert out["close"].iloc[-1] == 2.2


def test_bars_outside_the_requested_window_are_dropped() -> None:
    """IB pads a request to its own duration units: asking for Jan-Mar 2025 returned data from
    2024-11-20. Passing that through hands a backtest bars from before its declared start --
    a look-ahead the engine cannot detect, because the extra bars look completely ordinary."""
    from quant.data.sources.ib_source import IBSource

    def _padded(**_kwargs: object) -> list[object]:
        return [
            _bar(1732060800_000000000, 9.0, 9.0, 9.0, 9.0, 1),  # 2024-11-20, before start
            _bar(1735776000_000000000, 1.0, 1.5, 0.9, 1.1, 100),  # 2025-01-02
            _bar(1735862400_000000000, 2.0, 2.5, 1.8, 2.2, 200),  # 2025-01-03
            _bar(1740000000_000000000, 8.0, 8.0, 8.0, 8.0, 2),  # 2025-02-19, after end
        ]

    out = IBSource(fetch_fn=_padded).fetch_bars(
        Symbol.parse("us.stock.AAPL"),
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime(2025, 1, 31, tzinfo=UTC),
    )
    assert len(out) == 2
    assert out["ts"].min() >= pd.Timestamp("2025-01-01", tz="UTC")
    assert out["ts"].max() <= pd.Timestamp("2025-01-31", tz="UTC")


def test_instrument_id_carries_the_exchange_because_ib_identity_requires_it() -> None:
    """``AAPL`` alone is not an IB instrument; ``AAPL.NASDAQ`` is. The exchange is part of the
    identity and cannot be inferred from the ticker, so an unknown symbol must be refused
    rather than resolved to a plausible-looking guess."""
    from quant.data.sources.ib_source import IBSource, instrument_id_for_symbol

    assert instrument_id_for_symbol(Symbol.parse("us.stock.AAPL")) == "AAPL.NASDAQ"
    assert instrument_id_for_symbol(Symbol.parse("us.stock.SPY")) == "SPY.ARCA"
    assert instrument_id_for_symbol(Symbol.parse("fx.spot.EUR/USD")) == "EUR/USD.IDEALPRO"

    with pytest.raises(ValueError, match="exchange"):
        instrument_id_for_symbol(Symbol.parse("us.stock.ZZZZ_UNKNOWN"))

    assert IBSource(fetch_fn=_fake_fetch).supports(Symbol.parse("us.stock.AAPL"))
    assert not IBSource(fetch_fn=_fake_fetch).supports(Symbol.parse("cn.stock.000001"))


def test_an_empty_ib_response_is_an_empty_contract_frame_not_a_crash() -> None:
    """IB returns nothing for a holiday range or an unsubscribed instrument. Downstream code
    branches on ``.empty``; raising here would make a normal condition look like an outage."""
    from quant.data.sources.ib_source import IBSource

    out = IBSource(fetch_fn=lambda **_: []).fetch_bars(
        Symbol.parse("us.stock.AAPL"),
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime(2025, 1, 10, tzinfo=UTC),
    )
    assert out.empty
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_the_gateway_client_is_built_once_per_source_not_once_per_call() -> None:
    """A source-level guard for a crash that only appears on the SECOND call.

    Nautilus initialises its Rust logging subsystem when a client is constructed, and that can
    happen only once per process -- constructing a second one panics with "attempted to set a
    logger after the logging system was already initialized". The natural shape (build a
    client, run, drop it) therefore works for exactly one symbol and then kills the process on
    the next. Found by fetching two symbols in a row against a real gateway; no injectable
    fetch reproduces it, so what is pinned here is that construction stays inside the cached
    accessor rather than in the per-call path."""
    import inspect

    from quant.data.sources import ib_source

    per_call = inspect.getsource(ib_source.IBSource._fetch_from_gateway)
    assert "HistoricInteractiveBrokersClient(" not in per_call, (
        "constructing the client per call re-initialises Nautilus logging and panics on the "
        "second fetch"
    )
    cached = inspect.getsource(ib_source.IBSource._loop_and_client)
    assert "HistoricInteractiveBrokersClient(" in cached
