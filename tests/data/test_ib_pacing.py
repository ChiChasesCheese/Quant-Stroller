"""IBSource must throttle itself, and must not read a throttled silence as "no data".

Measured 2026-07-27: after a burst of historical requests, IB stopped answering. Every later
request hung ~2 minutes and then surfaced as ``Unable to resolve contract details`` -- a
message about the CONTRACT, for a problem that was about the RATE. ``request_bars`` turns that
into an empty list, and an empty list reads downstream as "that instrument did not trade in
this window". A backtest built on it sees a gap, not an outage.

Two properties, and the second is the one that matters:

* requests are spaced, so a batch does not earn the violation in the first place;
* a run of empty responses is reported as suspicious rather than returned as data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from quant.core.symbols import Symbol


def _bar(ts_ns: int) -> SimpleNamespace:
    # ts_init (qs-3jxz: bar CLOSE) is what IBSource.fetch_bars reads; ts_event (bar OPEN) is
    # kept too so this stand-in matches a real Nautilus Bar's shape.
    return SimpleNamespace(
        ts_event=ts_ns, ts_init=ts_ns, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0
    )


def test_requests_are_spaced_by_the_configured_minimum() -> None:
    """IB's historical pacing (~60 requests / 10 min) is a hard venue limit, so the spacing has
    to be enforced by us -- there is no error to react to, only silence."""
    from quant.data.sources.ib_source import IBSource

    clock = {"t": 0.0}
    slept: list[float] = []

    src = IBSource(
        fetch_fn=lambda **_: [_bar(1735776000_000000000)],
        min_request_interval=11.0,
        _now=lambda: clock["t"],
        _sleep=lambda s: (slept.append(s), clock.__setitem__("t", clock["t"] + s))[0],
    )
    for _ in range(3):
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 10, tzinfo=UTC),
        )
    assert slept and all(s == pytest.approx(11.0) for s in slept)
    assert len(slept) == 2, "first request is free; each later one waits out the interval"


def test_a_run_of_empty_responses_is_raised_not_returned_as_no_data() -> None:
    """The property that matters. A throttled IB returns empty, and empty is indistinguishable
    from a genuine holiday -- so a silent stream of empties would quietly hand a backtest a
    hole instead of an outage."""
    from quant.data.sources.ib_source import IBPacingSuspectedError, IBSource

    src = IBSource(fetch_fn=lambda **_: [], empty_streak_limit=3, min_request_interval=0.0)
    for _ in range(2):  # under the limit: a holiday range really can be empty
        out = src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 10, tzinfo=UTC),
        )
        assert out.empty

    with pytest.raises(IBPacingSuspectedError, match="pacing"):
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 10, tzinfo=UTC),
        )


def test_a_successful_response_clears_the_streak() -> None:
    """Otherwise scattered holidays across a long ingest would eventually trip the guard and
    turn a working pull into a false outage."""
    from quant.data.sources.ib_source import IBPacingSuspectedError, IBSource

    answers: list[list[object]] = [[], [], [_bar(1735776000_000000000)], [], []]
    src = IBSource(
        fetch_fn=lambda **_: answers.pop(0), empty_streak_limit=3, min_request_interval=0.0
    )
    for _ in range(5):
        try:
            src.fetch_bars(
                Symbol.parse("us.stock.AAPL"),
                datetime(2025, 1, 1, tzinfo=UTC),
                datetime(2025, 1, 10, tzinfo=UTC),
            )
        except IBPacingSuspectedError:  # pragma: no cover - must not happen
            pytest.fail("a success in the middle must reset the streak")
