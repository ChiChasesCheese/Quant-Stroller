"""ReplayFeed + reconnect machinery (qs-lve.10) — the hermetic driver for .13/.17.

``ReplayFeed`` is a first-class deliverable, not a test fixture: every downstream live
ticket needs a deterministic ``LiveFeed`` it can drive without venue credentials.
"""

from __future__ import annotations

import inspect

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.feed.base import LiveFeed, ReconnectingFeed
from quant.data.feed.events import FeedGap, GapReason, QuoteTick, TradeTick
from quant.data.feed.reconnect import BackoffPolicy, FeedDisconnectedError, FeedUnrecoverableError
from quant.data.feed.replay import ReplayFeed, ReplayTransport, collect
from quant.data.feed.sequencer import SequencePolicy
from quant.data.ingest import _SOURCE_BUILDERS
from quant.data.tick.base import TickLobSource

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _trade(
    sec: int, *, symbol: Symbol = AAPL, price: float = 100.0, seq: int | None = None
) -> TradeTick:
    return TradeTick(
        symbol=symbol,
        ts=_ts(f"2024-01-02 14:30:{sec:02d}"),
        price=price,
        size=1.0,
        side="B",
        recv_ts=_ts(f"2024-01-02 14:30:{sec:02d}"),
        seq=seq,
    )


# --------------------------------------------------------------------------- seams


def test_live_feed_is_an_abc_parallel_to_tick_lob_source() -> None:
    with pytest.raises(TypeError):
        LiveFeed()  # type: ignore[abstract]
    # parallel typed family — live must NOT be bolted onto the recorded/historical ABC
    assert not issubclass(LiveFeed, TickLobSource)
    assert not issubclass(ReplayFeed, TickLobSource)


def test_live_feed_is_never_the_bars_sot_nor_an_ingest_builder() -> None:
    assert LiveFeed.is_sot is False
    assert ReplayFeed.is_sot is False
    for key in ("feed", "live", "live_feed", "replay"):
        assert key not in _SOURCE_BUILDERS


def test_stream_is_async() -> None:
    feed = ReplayFeed([_trade(0)])
    assert inspect.isasyncgen(feed.stream())


# ----------------------------------------------------------------- subscribe/replay


def test_subscribe_is_idempotent_and_ordered() -> None:
    feed = ReplayFeed([])
    assert feed.subscribe([AAPL, MSFT]) == (AAPL, MSFT)
    assert feed.subscribe([MSFT, AAPL]) == (AAPL, MSFT)
    assert feed.symbols == (AAPL, MSFT)


async def test_replay_yields_only_subscribed_symbols_in_order() -> None:
    feed = ReplayFeed([_trade(0), _trade(1, symbol=MSFT), _trade(2)], symbols=[AAPL])
    out = await collect(feed)
    assert [e.symbol for e in out] == [AAPL, AAPL]
    assert [e.ts.second for e in out] == [0, 2]  # type: ignore[union-attr]


async def test_replay_is_deterministic_across_runs() -> None:
    events = [_trade(0), _trade(1), _trade(2)]
    first = await collect(ReplayFeed(list(events)))
    second = await collect(ReplayFeed(list(events)))
    assert first == second


async def test_replay_from_recorded_frames_drives_the_same_stream() -> None:
    ticks = pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00"), _ts("2024-01-02 14:30:01")],
            "price": [100.0, 100.5],
            "size": [1.0, 2.0],
            "side": ["B", "S"],
        }
    )
    lob = pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00.500")],
            "bid_px": [100.0],
            "bid_sz": [5.0],
            "ask_px": [100.2],
            "ask_sz": [4.0],
        }
    )
    feed = ReplayFeed(ticks={AAPL: ticks}, quotes={AAPL: lob})
    out = await collect(feed)
    assert [type(e).__name__ for e in out] == ["TradeTick", "QuoteTick", "TradeTick"]
    assert isinstance(out[1], QuoteTick)


def test_mixing_a_scripted_tape_with_recorded_frames_is_rejected() -> None:
    """Merge order would be a guess — we refuse rather than silently pick one."""
    frame = pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00")],
            "price": [1.0],
            "size": [1.0],
            "side": ["B"],
        }
    )
    with pytest.raises(ValueError, match="not both"):
        ReplayFeed([_trade(0)], ticks={AAPL: frame})


async def test_scripted_tape_is_replayed_verbatim_not_sorted() -> None:
    """A replay driver that quietly sorts its input cannot reproduce a venue's misbehaviour."""
    feed = ReplayFeed([_trade(5), _trade(3)])
    assert [e.ts.second for e in feed.events] == [5, 3]


async def test_out_of_order_input_surfaces_as_dropped_records_not_silent_loss() -> None:
    feed = ReplayFeed([_trade(5), _trade(3), _trade(6)])
    out = await collect(feed)
    kinds = [type(e).__name__ for e in out]
    assert kinds == ["TradeTick", "DroppedEvent", "TradeTick"]


async def test_sequence_gap_surfaces_in_the_stream() -> None:
    feed = ReplayFeed([_trade(1, seq=1), _trade(2, seq=4)])
    out = await collect(feed)
    gaps = [e for e in out if isinstance(e, FeedGap)]
    assert len(gaps) == 1
    assert gaps[0].reason is GapReason.SEQUENCE
    assert gaps[0].missing_count == 2


async def test_staleness_gap_surfaces_when_the_replay_clock_advances() -> None:
    clock = iter(
        [
            _ts("2024-01-02 14:30:00"),  # session arm
            _ts("2024-01-02 14:30:00"),  # poll after event 1
            _ts("2024-01-02 14:31:00"),  # poll after event 2 -> stale
        ]
    )
    feed = ReplayFeed(
        [_trade(0), _trade(1)],
        policy=SequencePolicy(stale_after_sec=5.0),
        clock=lambda: next(clock),
    )
    out = await collect(feed)
    stale = [e for e in out if isinstance(e, FeedGap) and e.reason is GapReason.STALE]
    assert len(stale) == 1


# -------------------------------------------------------------------- reconnect


async def test_disconnect_backoff_resubscribe_and_explicit_gap_marker() -> None:
    transport = ReplayTransport([_trade(0), _trade(1), _trade(2)], disconnect_after=[1])
    feed = ReconnectingFeed(
        transport,
        policy=SequencePolicy(stale_after_sec=None),  # staleness is covered above
        backoff=BackoffPolicy(initial_sec=0.5, factor=2.0, jitter=0.0, max_attempts=3),
        rand=lambda: 0.5,
    )
    feed.subscribe([AAPL])
    out = await collect(feed)

    kinds = [(type(e).__name__, getattr(e, "reason", None)) for e in out]
    assert kinds == [
        ("TradeTick", None),
        ("FeedGap", GapReason.DISCONNECT),
        ("FeedGap", GapReason.RECONNECT),
        ("TradeTick", None),
        ("TradeTick", None),
    ]
    # resubscribed with the same symbol set (a new session is a new subscription)
    assert transport.sessions == [(AAPL,), (AAPL,)]
    # bounded exponential backoff actually waited (recorded, not slept, in replay)
    assert feed.backoff_delays == [0.5]
    # the reconnect marker refuses to claim continuity
    marker = next(e for e in out if isinstance(e, FeedGap) and e.reason is GapReason.RECONNECT)
    assert "continuity" in marker.detail.lower()


async def test_reconnect_does_not_interpolate_across_the_gap() -> None:
    """No synthetic event is fabricated to bridge a disconnect."""
    transport = ReplayTransport([_trade(0), _trade(9)], disconnect_after=[1])
    feed = ReconnectingFeed(
        transport,
        policy=SequencePolicy(stale_after_sec=None),
        backoff=BackoffPolicy(jitter=0.0),
        rand=lambda: 0.5,
    )
    feed.subscribe([AAPL])
    out = await collect(feed)
    trades = [e for e in out if isinstance(e, TradeTick)]
    assert [t.ts.second for t in trades] == [0, 9]  # 1..8 are simply absent
    assert len(out) == 4  # two trades + disconnect + reconnect markers, nothing invented


async def test_bounded_retries_give_up_loudly() -> None:
    transport = ReplayTransport([_trade(0)], disconnect_after=[0, 0, 0, 0])
    feed = ReconnectingFeed(
        transport,
        policy=SequencePolicy(stale_after_sec=None),
        backoff=BackoffPolicy(initial_sec=0.1, jitter=0.0, max_attempts=2),
        rand=lambda: 0.5,
    )
    feed.subscribe([AAPL])
    with pytest.raises(FeedUnrecoverableError, match="2"):
        await collect(feed)


async def test_a_delivering_session_resets_the_backoff_ladder() -> None:
    transport = ReplayTransport(
        [_trade(0), _trade(1), _trade(2), _trade(3)], disconnect_after=[1, 3]
    )
    feed = ReconnectingFeed(
        transport,
        policy=SequencePolicy(stale_after_sec=None),
        backoff=BackoffPolicy(initial_sec=1.0, factor=2.0, jitter=0.0, max_attempts=5),
        rand=lambda: 0.5,
    )
    feed.subscribe([AAPL])
    await collect(feed)
    assert feed.backoff_delays == [1.0, 1.0]  # not [1.0, 2.0] — the ladder reset


# ---------------------------------------------------------------------- backoff


def test_backoff_is_bounded_exponential_with_jitter() -> None:
    policy = BackoffPolicy(initial_sec=1.0, factor=2.0, max_sec=8.0, jitter=0.5, max_attempts=10)
    mid = [policy.delay(a, rand=lambda: 0.5) for a in range(1, 6)]
    assert mid == [1.0, 2.0, 4.0, 8.0, 8.0]  # capped at max_sec
    assert policy.delay(1, rand=lambda: 0.0) == pytest.approx(0.5)  # -jitter
    assert policy.delay(1, rand=lambda: 1.0) == pytest.approx(1.5)  # +jitter
    assert policy.delay(9, rand=lambda: 1.0) <= policy.max_sec


def test_backoff_rejects_nonsense_config() -> None:
    with pytest.raises(ValueError):
        BackoffPolicy(initial_sec=0.0)
    with pytest.raises(ValueError):
        BackoffPolicy(factor=0.5)
    with pytest.raises(ValueError):
        BackoffPolicy(jitter=1.5)
    with pytest.raises(ValueError):
        BackoffPolicy(initial_sec=10.0, max_sec=1.0)


def test_unbounded_retries_are_opt_in() -> None:
    assert BackoffPolicy().max_attempts == 5  # bounded by default
    assert BackoffPolicy(max_attempts=None).exhausted(10_000) is False


def test_feed_disconnected_is_the_recoverable_signal() -> None:
    assert issubclass(FeedDisconnectedError, Exception)
    assert not issubclass(FeedUnrecoverableError, FeedDisconnectedError)
