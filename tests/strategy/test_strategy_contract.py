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
* the live strategy and the backtest book must select the same names from the same data.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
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
    or a holiday shortens the session."""
    import inspect

    from quant.strategy import overnight_etf

    src = inspect.getsource(overnight_etf)
    for banned in ('"09:30"', '"16:00"', "time(16, 0)", "time(9, 30)"):
        assert banned not in src, (
            f"{banned} restates the market calendar; derive it from market_config instead"
        )


def test_live_selection_matches_the_backtest_book_on_the_same_data() -> None:
    """The parity that makes the contract real.

    ``BookSpec.target_weights`` is what the measured track ran. The live strategy's
    ``select_longs`` must pick the same names from the same panel -- otherwise the thing being
    paper-traded is not the thing that was measured, and every number carried over from the
    backtest is about a different book."""
    from quant.papertrack.books import OVERNIGHT_ETF_SYMS, overnight_etf_book
    from quant.strategy.overnight_etf import select_longs

    rng = np.random.default_rng(5)
    n = 120
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    closes = pd.DataFrame(
        {c: 100 * np.cumprod(1 + rng.normal(0.0, 0.01, n)) for c in OVERNIGHT_ETF_SYMS},
        index=idx,
    )
    # Overnight gaps that differ per name, so the two implementations have something to
    # disagree ABOUT -- a panel where every name qualifies would agree vacuously.
    opens = closes.shift(1) * (
        1
        + pd.DataFrame(
            {c: rng.normal(0.0003 * (i - 1.5), 0.004, n) for i, c in enumerate(OVERNIGHT_ETF_SYMS)},
            index=idx,
        )
    )
    panel = {"open": opens.bfill(), "close": closes}

    spec = overnight_etf_book()
    asof = idx[-1]
    book_w = spec.target_weights(panel, asof, "close")
    live_picks = select_longs(panel["open"].loc[:asof], panel["close"].loc[:asof], window=40)

    assert book_w is not None and live_picks is not None
    book_picks = sorted(c for c, w in book_w.items() if w > 0)
    assert sorted(live_picks) == book_picks, (
        f"live strategy picks {sorted(live_picks)} but the measured book picks {book_picks} — "
        f"paper trading a different book than the one that was measured"
    )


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
    book the backtest never measured."""
    import dataclasses

    from quant.papertrack.books import us_diversified_book
    from quant.strategy.contract import decision_moments

    spec = dataclasses.replace(us_diversified_book(), mark_fields=("vwap",))
    with pytest.raises(ValueError, match="session anchor"):
        decision_moments(spec)
