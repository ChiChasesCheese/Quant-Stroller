"""The contract between a backtested book and the live strategy that runs it.

Tonight's failure was structural, not a bug: a book was measured as a ``BookSpec``
(``mark_fields=("open","close")`` -- buy at the close, sell at the next open) and then a
SEPARATE Nautilus strategy was hand-written for live with its own hardcoded times. Nothing
forced the two to agree, and they did not: the live version traded on bar arrival and held
through the intraday session the measured book avoids.

How a desk avoids this is not discipline, it is structure -- **one definition, three execution
modes**. The book declares WHEN it decides; backtest, paper and live all DERIVE their moments
from that declaration. A second source of truth is the defect, so these tests make one
impossible:

* decision moments come from ``BookSpec.mark_fields`` crossed with the market's own session
  config, never from constants inside a strategy;
* the market yaml is the single source of session times -- a strategy that restates 09:30/16:00
  has already forked from the calendar it is supposed to follow;
* the live strategy calls ``BookSpec.target_weights`` directly (``quant.strategy.book_strategy``,
  qs-wnok) -- there is no second, hand-written selection left to fork from it in the first place.
"""

from __future__ import annotations

import datetime as dt

import pytest


def test_decision_moments_come_from_the_book_and_the_market_calendar() -> None:
    """``mark_fields`` says WHICH session points the book trades at; the market yaml says WHEN
    those are. Neither belongs in strategy code."""
    from quant.papertrack.books import overnight_etf_book, us_diversified_book
    from quant.strategy.contract import decision_moments

    overnight = decision_moments(overnight_etf_book())
    assert [m.field for m in overnight] == ["open", "close"]
    # 09:30 / 16:00 from config/markets/us_stock.yaml, offset inward so an order can fill.
    assert overnight[0].at.hour == 9 and overnight[1].at.hour == 15
    assert all(str(m.tz) == "America/New_York" for m in overnight)

    daily = decision_moments(us_diversified_book())
    assert [m.field for m in daily] == ["close"], "a close-only book has ONE moment"


def test_a_strategy_may_not_restate_session_times() -> None:
    """A hardcoded 09:30/16:00 inside a strategy has already forked from the calendar it is
    meant to follow -- and forks silently, since nothing fails when the exchange changes hours
    or a holiday shortens the session.

    Targets ``quant.strategy.book_strategy`` (qs-wnok): ``overnight_etf.py``'s hand-written
    Nautilus strategy -- the thing this test used to scan -- is retired; ``BookStrategy`` is the
    one Nautilus strategy every registered book drives through now, so it is the one place a
    restated session time could reappear."""
    import inspect

    from quant.strategy import book_strategy

    src = inspect.getsource(book_strategy)
    for banned in ('"09:30"', '"16:00"', "time(16, 0)", "time(9, 30)"):
        assert banned not in src, (
            f"{banned} restates the market calendar; derive it from market_config instead"
        )


def test_overnight_etf_module_is_retired() -> None:
    """The parity test this replaces
    (``test_live_selection_matches_the_backtest_book_on_the_same_data``) asserted a hand-copied
    ``overnight_etf.select_longs`` picked the same names as ``overnight_etf_book().target_weights``
    -- i.e. it asserted two INDEPENDENT implementations happened to agree. qs-wnok deletes the
    copy entirely: ``BookStrategy`` (``quant.strategy.book_strategy``) calls ``target_weights``
    directly, with no reimplementation for a parity test to compare against any more (see
    ``tests/strategy/test_book_strategy.py`` and ``tests/papertrack/test_papertrack.py``'s
    ``test_close_tick_holds_only_names_with_positive_overnight_momentum`` for where that behavior
    is still pinned -- once, at the book layer). Pinning "the module is gone" is the honest
    replacement here, not a runtime spy on ``target_weights``: ``BookSpec`` is
    ``dataclass(frozen=True)``, so its fields cannot be monkeypatched to observe calls."""
    import importlib

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("quant.strategy.overnight_etf")


def test_the_exit_moment_exists_only_when_the_book_declares_one() -> None:
    """A close-only book has nothing to flatten at the open. Scheduling an exit anyway would
    invent a trade the measured book never made."""
    from quant.papertrack.books import us_diversified_book
    from quant.strategy.contract import decision_moments

    assert all(m.field != "open" for m in decision_moments(us_diversified_book()))


def test_a_moment_rolls_to_tomorrow_once_it_has_passed() -> None:
    """A timer armed after the moment must wait, not fire immediately and trade at the wrong
    time -- which is exactly what a restart in the afternoon would otherwise do."""
    from zoneinfo import ZoneInfo

    from quant.strategy.contract import DecisionMoment, SessionAnchor

    et = ZoneInfo("America/New_York")
    m = DecisionMoment(SessionAnchor.CLOSE, "close", dt.time(15, 55), et)
    before = dt.datetime(2026, 7, 28, 10, 0, tzinfo=et)
    after = dt.datetime(2026, 7, 28, 17, 0, tzinfo=et)

    assert m.next_utc(now=before).astimezone(et).date() == before.date()
    assert m.next_utc(now=after).astimezone(et).date() == dt.date(2026, 7, 29)
    assert m.next_utc(now=before).tzinfo is dt.UTC


def test_an_unanchorable_mark_field_is_refused_rather_than_guessed() -> None:
    """A mark point with no place on the clock cannot be traded live. Inventing one would run a
    book the backtest never measured.

    Changed by qs-ohjv (ADR-0011 decision 3): ``BookSpec.mark_fields`` is now a property DERIVED
    from ``moments``, so it can no longer be hand-set to an invalid string via
    ``dataclasses.replace(spec, mark_fields=...)`` -- ``BookSpec`` itself now makes the bug class
    this test used to construct unreachable (a book either declares ``moments`` built through
    :func:`~quant.strategy.contract.session_moment`, which validates the anchor against the
    market at construction time, or gets the always-placeable ``("close",)`` default). The
    fallback path this test exercises (``moments_of`` deriving anchors FROM ``mark_fields``) is
    still real -- it is how any OTHER structural :class:`~quant.strategy.contract.TradableBook`
    implementer (not necessarily a ``BookSpec``) reaches ``decision_moments`` -- so the guard
    moves to a minimal stand-in that can still express the invalid state directly."""
    from types import SimpleNamespace

    from quant.strategy.contract import decision_moments

    stub = SimpleNamespace(market="us.stock", mark_fields=("vwap",))
    with pytest.raises(ValueError, match="session anchor"):
        decision_moments(stub)
