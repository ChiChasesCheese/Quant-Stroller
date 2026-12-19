"""BookStrategy -- the generic Nautilus strategy every registered book drives live (qs-wnok).

Retires ``tests/strategy/test_overnight_nautilus.py``. Of its five pinned properties, THREE
already live at the book layer and stayed there unchanged (``select_longs``'s positive-momentum
selection, its "no picks -> [] not equal-weight fallback", and its warm-up -> ``None``):

* ``test_close_tick_holds_only_names_with_positive_overnight_momentum``
* ``test_open_tick_always_flattens``
* ``test_close_tick_keeps_targets_during_warmup``

all in ``tests/papertrack/test_papertrack.py``, calling ``overnight_etf_book().target_weights``
directly -- the SAME function ``BookStrategy._decide`` now calls with zero reimplementation
(``overnight_etf.select_longs`` was a hand copy of exactly that closure; it is gone). The other
two -- "sizes off the account, not a constant" and "no price -> no order" -- migrate below,
against ``size_target`` (the tested seam ``BookStrategy._rebalance`` calls, itself a thin,
directly-testable name for the shared ``quant.portfolio.sizing.target_shares``).

**qs-ohjv (ADR-0011 decision 4) additions.** ``_timer_kwargs``/``_align_to_boundary`` are the
pure functions that compile a declared moment into ``Clock.set_timer``'s kwargs -- tested
directly here (no running ``TradingNode`` needed) for both ``SessionMoment`` (the pre-existing
shape, now reading ``moment.interval`` instead of a literal ``timedelta(days=1)``) and the new
``PeriodicMoment`` (``within="session"``/``"24x7"``), including the crypto 24x7 path that has no
market session to bound to.
"""

from __future__ import annotations

import datetime as dt
import importlib.util

import pytest

from quant.papertrack.books import BOOK_REGISTRY

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus


def test_target_qty_sizes_off_the_account_not_a_constant() -> None:
    """A hardcoded notional silently becomes the wrong fraction as soon as equity moves.

    Same numbers as the retired ``overnight_etf.target_qty`` test: ``gross=0.95``/``n_slots``
    are no longer BookStrategy's concern (they are baked into the WEIGHT ``target_weights``
    already returns), so the old ``gross/n_slots`` argument pair becomes one ``weight`` float --
    ``0.95/4`` and ``0.95/3`` below reproduce the exact same fractions the old test used."""
    from quant.strategy.book_strategy import size_target

    # 400k equity, weight 0.95/4 (== old gross=0.95, n_slots=4), 100/share -> 950 whole shares.
    assert size_target(equity=400_000.0, weight=0.95 / 4, price=100.0, lot=1.0) == 950
    assert size_target(equity=800_000.0, weight=0.95 / 4, price=100.0, lot=1.0) == 1900
    # Whole shares only, rounded DOWN: rounding up overdraws, and an overdrawn order is
    # rejected outright rather than partially filled.
    assert size_target(equity=400_000.0, weight=0.95 / 3, price=97.0, lot=1.0) == 1305


def test_no_price_means_no_order_rather_than_a_stale_one() -> None:
    from quant.strategy.book_strategy import size_target

    assert size_target(equity=400_000.0, weight=0.2375, price=0.0, lot=1.0) == 0
    # Strictly stronger than the retired test (which only ever exercised n_slots=0): a wiped
    # account must never size UP a position because the sign of `equity * weight` flipped back
    # positive -- see quant.portfolio.sizing.target_shares's docstring for the incident this
    # floor exists to prevent.
    assert size_target(equity=0.0, weight=0.2375, price=100.0, lot=1.0) == 0


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_builds_a_book_strategy(name: str) -> None:
    """The universal form of the contract: ANY book that exists must be drivable by
    ``BookStrategy`` with zero per-book Nautilus code -- mirrors
    ``tests/strategy/test_contract_is_universal.py``'s pattern, so a book registered tomorrow is
    covered automatically instead of by nothing."""
    from nautilus_trader.model.data import BarType

    from quant.backtest.nautilus_engine import _instrument_for
    from quant.papertrack.books import certify_book
    from quant.strategy.book_strategy import BookStrategy

    spec = BOOK_REGISTRY[name]()
    token = certify_book(spec)
    instruments = {code: _instrument_for(f"{spec.market}.{code}") for code in spec.universe}
    bar_types = [BarType.from_str(f"{ins.id}-1-DAY-LAST-EXTERNAL") for ins in instruments.values()]
    venue = next(iter(instruments.values())).id.venue

    strategy = BookStrategy(token, bar_types=bar_types, venue=venue)

    assert strategy is not None


class TestTimerKwargs:
    """``_timer_kwargs`` compiles ONE declared moment into ``Clock.set_timer``'s kwargs
    (ADR-0011 decision 4) -- the one place ``SessionMoment``/``PeriodicMoment`` become a real
    Nautilus timer call."""

    def test_session_moment_fires_once_a_day_unbounded(self) -> None:
        """Unchanged shape from before qs-ohjv: ``overnight_etf.py`` already called
        ``set_timer(interval=timedelta(days=1), start_time=moment.next_utc(), ...)`` -- the only
        change is reading ``interval`` off ``moment.interval`` instead of a literal."""
        from quant.strategy.book_strategy import _timer_kwargs
        from quant.strategy.contract import SessionAnchor, session_moment

        moment = session_moment("us.stock", SessionAnchor.CLOSE)
        now = dt.datetime(2026, 7, 28, 10, 0, tzinfo=dt.UTC)
        kwargs = _timer_kwargs(moment, "us.stock", now=now)

        assert kwargs["interval"] == dt.timedelta(days=1)
        assert kwargs["start_time"] == moment.next_utc(now=now)
        assert kwargs["stop_time"] is None

    def test_periodic_moment_within_session_bounds_to_the_markets_own_open_close(self) -> None:
        """``stop_time`` is Nautilus's OWN native window clipping (ADR-0011 decision 4: "clip the
        session window natively with stop_time, do not build an RTH mask ourselves") -- nobody here
        rebuilds an RTH mask."""
        from quant.strategy.book_strategy import _timer_kwargs
        from quant.strategy.contract import PeriodicMoment, session_bounds_utc

        moment = PeriodicMoment(every=dt.timedelta(minutes=5), within="session")
        kwargs = _timer_kwargs(moment, "us.stock")

        open_utc, close_utc = session_bounds_utc("us.stock")
        assert kwargs["interval"] == dt.timedelta(minutes=5)
        assert kwargs["start_time"] == open_utc
        assert kwargs["stop_time"] == close_utc

    def test_periodic_moment_within_24x7_never_touches_market_session_config(self) -> None:
        """The crypto path (item 5): ``crypto.spot`` has no ``regular_open``/``regular_close`` --
        a ``SessionMoment`` refuses it (``session_bounds_utc``/``session_moment`` both raise, see
        ``tests/strategy/test_moment_primitive.py``), but ``within="24x7"`` never asks, so it
        compiles cleanly on exactly the market a ``SessionMoment`` cannot serve."""
        from quant.strategy.book_strategy import _timer_kwargs
        from quant.strategy.contract import PeriodicMoment

        moment = PeriodicMoment(every=dt.timedelta(minutes=1), within="24x7")
        now = dt.datetime(2026, 7, 28, 10, 30, 17, tzinfo=dt.UTC)
        kwargs = _timer_kwargs(moment, "crypto.spot", now=now)

        assert kwargs["interval"] == dt.timedelta(minutes=1)
        assert kwargs["stop_time"] is None  # unbounded -- 24x7 has no session edge to stop at
        # aligned to the next whole-minute UTC boundary, not `now` itself
        assert kwargs["start_time"] == dt.datetime(2026, 7, 28, 10, 31, 0, tzinfo=dt.UTC)

    def test_align_to_boundary_is_idempotent_exactly_on_a_boundary(self) -> None:
        from quant.strategy.book_strategy import _align_to_boundary

        on_boundary = dt.datetime(2026, 7, 28, 10, 31, 0, tzinfo=dt.UTC)
        assert _align_to_boundary(on_boundary, dt.timedelta(minutes=1)) == on_boundary

    def test_an_event_moment_shaped_object_is_refused_not_silently_skipped(self) -> None:
        """``EventMoment`` is not landed by this ticket -- ``_timer_kwargs`` must say so loudly
        rather than pretend an unrecognized moment shape schedules fine."""
        from types import SimpleNamespace

        from quant.strategy.book_strategy import _timer_kwargs

        with pytest.raises(TypeError, match="EventMoment"):
            _timer_kwargs(SimpleNamespace(), "us.stock")  # type: ignore[arg-type]


def _fake_bar(
    bar_type: object,
    ts_event: int,
    *,
    o: float = 100.0,
    h: float = 101.0,
    lo: float = 99.0,
    c: float = 100.5,
    v: float = 1000.0,
) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(
        bar_type=bar_type, ts_event=ts_event, open=o, high=h, low=lo, close=c, volume=v
    )


def _build_strategy(name: str) -> tuple[object, list[object]]:
    from nautilus_trader.model.data import BarType

    from quant.backtest.nautilus_engine import _instrument_for
    from quant.papertrack.books import BOOK_REGISTRY, certify_book
    from quant.strategy.book_strategy import BookStrategy

    spec = BOOK_REGISTRY[name]()
    token = certify_book(spec)
    instruments = {code: _instrument_for(f"{spec.market}.{code}") for code in spec.universe}
    bar_types = [BarType.from_str(f"{ins.id}-1-DAY-LAST-EXTERNAL") for ins in instruments.values()]
    venue = next(iter(instruments.values())).id.venue
    return BookStrategy(token, bar_types=bar_types, venue=venue), bar_types


class TestOnDecisionHook:
    """``_on_decision`` (qs-x7u0): a hook ``_decide`` calls for EVERY evaluated decision --
    including a warm-up ``None`` -- before ``_rebalance`` ever runs. A no-op on ``BookStrategy``
    itself: this is the extension point ``ShadowRecorder``
    (``tests/strategy/test_shadow_recorder.py``) overrides to record instead of trade."""

    def test_default_hook_is_a_no_op(self) -> None:
        import pandas as pd

        strategy, _ = _build_strategy(sorted(BOOK_REGISTRY)[0])
        moment = pd.Timestamp("2023-01-03", tz="UTC")
        assert strategy._on_decision(moment, "close", None) is None
        assert strategy._on_decision(moment, "close", {"AAA": 0.5}) is None

    def test_decide_calls_the_hook_even_during_warmup(self) -> None:
        """A single day of history is certainly not enough for any registered book's lookback --
        ``target_weights`` returns ``None`` (warm-up) -- and the hook must still fire with that
        ``None``: a warm-up IS a decision (keep current targets), not a gap, mirroring
        ``Decision``'s own docstring in ``quant.experiment.replay_decisions``."""
        import pandas as pd

        name = sorted(BOOK_REGISTRY)[0]
        strategy, bar_types = _build_strategy(name)
        seen: list[tuple[object, object, object]] = []
        strategy._on_decision = lambda moment, field, weights: seen.append(  # type: ignore[method-assign]
            (moment, field, weights)
        )

        ts = int(pd.Timestamp("2023-01-03", tz="UTC").value)
        for bt in bar_types:
            strategy.on_bar(_fake_bar(bt, ts))
        strategy._decide("close")

        assert len(seen) == 1
        moment, field, weights = seen[0]
        assert moment == pd.Timestamp("2023-01-03", tz="UTC")
        assert field == "close"
        assert weights is None  # one day of history -- certainly warm-up
