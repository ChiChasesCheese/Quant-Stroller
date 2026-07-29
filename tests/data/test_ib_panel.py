"""One request for the whole universe -- the Nautilus-native shape (qs-lve.19).

``HistoricInteractiveBrokersClient.request_bars`` takes a LIST of instrument ids and returns
one flat list of bars tagged with their ``bar_type``. Asking once for everything is both the
documented usage and the answer to three problems a per-symbol loop created:

* **pacing** -- one request instead of N, so IB's ~60/10min limit is never approached;
* **event-loop binding** -- a single ``asyncio.run`` owns connect, request and disconnect, so
  the client is never driven by a loop it was not built on (a mismatch that made every request
  return an empty list, indistinguishable from "IB has no data");
* **readiness** -- one settle wait, not one per symbol.

These tests cover the pure transformation (bars -> wide close panel). The network half is
exercised by the forward-track script against a real gateway.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest


def _bar(iid: str, ts_ns: int, close: float) -> SimpleNamespace:
    """Shape of a Nautilus Bar: bar_type carries the instrument id.

    ``ts_ns`` stands in for ``ts_init`` (bar close, qs-3jxz) -- what
    :func:`~quant.data.sources.ib_source.bars_to_close_panel`/``bars_to_panels`` actually key
    the panel index on. ``ts_event`` (bar open) is also set, matching a real Nautilus ``Bar``
    shape, but these panel-plumbing tests don't exercise open-vs-close distinctness (that is
    pinned directly in ``tests/data/test_ib_source.py``)."""
    return SimpleNamespace(
        bar_type=SimpleNamespace(instrument_id=iid),
        ts_event=ts_ns,
        ts_init=ts_ns,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1.0,
    )


D1, D2 = 1735776000_000000000, 1735862400_000000000  # 2025-01-02, 2025-01-03


def test_bars_from_one_request_become_a_wide_close_panel() -> None:
    from quant.data.sources.ib_source import bars_to_close_panel

    bars = [
        _bar("SPY.ARCA", D2, 2.2),
        _bar("AAPL.NASDAQ", D1, 1.1),
        _bar("SPY.ARCA", D1, 2.0),
        _bar("AAPL.NASDAQ", D2, 1.3),
    ]
    panel = bars_to_close_panel(
        bars, start=datetime(2025, 1, 1, tzinfo=UTC), end=datetime(2025, 1, 31, tzinfo=UTC)
    )

    assert list(panel.columns) == ["AAPL", "SPY"]  # ticker, not IB's exchange-qualified id
    assert panel.index.is_monotonic_increasing and str(panel.index.tz) == "UTC"
    assert panel.loc[panel.index[-1], "SPY"] == 2.2


def test_ib_padding_is_clipped_out_of_the_panel() -> None:
    """IB rounds a request up to its own duration units and returns bars from before the
    requested start. Passing them through hands a backtest data from before its declared
    start -- a look-ahead nothing downstream can see, because the extra bars look ordinary."""
    from quant.data.sources.ib_source import bars_to_close_panel

    bars = [_bar("SPY.ARCA", 1732060800_000000000, 9.9), _bar("SPY.ARCA", D1, 2.0)]
    panel = bars_to_close_panel(
        bars, start=datetime(2025, 1, 1, tzinfo=UTC), end=datetime(2025, 1, 31, tzinfo=UTC)
    )

    assert len(panel) == 1
    assert panel["SPY"].iloc[0] == 2.0


def test_an_empty_response_is_an_empty_panel_not_a_crash() -> None:
    from quant.data.sources.ib_source import bars_to_close_panel

    panel = bars_to_close_panel(
        [], start=datetime(2025, 1, 1, tzinfo=UTC), end=datetime(2025, 1, 31, tzinfo=UTC)
    )
    assert panel.empty


def test_a_symbol_ib_returned_nothing_for_is_absent_rather_than_all_nan() -> None:
    """A silently all-NaN column is worse than a missing one: the book would carry the name at
    zero weight and no one would see it drop out."""
    from quant.data.sources.ib_source import bars_to_close_panel

    panel = bars_to_close_panel(
        [_bar("SPY.ARCA", D1, 2.0)],
        start=datetime(2025, 1, 1, tzinfo=UTC),
        end=datetime(2025, 1, 31, tzinfo=UTC),
    )
    assert list(panel.columns) == ["SPY"]


def test_instrument_ids_for_a_universe_round_trip() -> None:
    from quant.data.sources.ib_source import instrument_ids_for

    ids = instrument_ids_for(("SPY", "QQQ", "TLT"))
    assert ids == ["SPY.ARCA", "QQQ.NASDAQ", "TLT.NASDAQ"]
    with pytest.raises(ValueError, match="exchange"):
        instrument_ids_for(("SPY", "ZZZZ_UNKNOWN"))


def test_multiple_fields_come_from_the_same_single_request() -> None:
    """A daily book that trades close->open needs BOTH marks, and they must come from one
    request: two requests would double the pacing exposure and could straddle a data update,
    leaving open and close describing different snapshots of the same day."""
    from quant.data.sources.ib_source import bars_to_panels

    bars = [
        SimpleNamespace(
            bar_type=SimpleNamespace(instrument_id="SPY.ARCA"),
            ts_event=D1,
            ts_init=D1,
            open=1.0,
            high=1.5,
            low=0.9,
            close=1.2,
            volume=10.0,
        ),
        SimpleNamespace(
            bar_type=SimpleNamespace(instrument_id="SPY.ARCA"),
            ts_event=D2,
            ts_init=D2,
            open=2.0,
            high=2.5,
            low=1.8,
            close=2.2,
            volume=20.0,
        ),
    ]
    panels = bars_to_panels(
        bars, start=datetime(2025, 1, 1, tzinfo=UTC), end=datetime(2025, 1, 31, tzinfo=UTC)
    )

    assert set(panels) >= {"open", "close"}
    assert panels["open"]["SPY"].tolist() == [1.0, 2.0]
    assert panels["close"]["SPY"].tolist() == [1.2, 2.2]
    assert panels["open"].index.equals(panels["close"].index), (
        "open and close must share an index — a book marking on both would otherwise be "
        "reading two different days"
    )
