"""Overnight ETF strategy as a native Nautilus Strategy (qs-lve.19).

This one sends REAL orders to the IBKR paper account, so its behaviour is pinned before it is
ever armed. Three properties matter more than the signal:

* **It never holds through a session it did not intend to.** The book's whole premise is
  close->open: an open position at the next close means the exit did not happen, and a strategy
  that silently rolls into an intraday hold is trading a different book than the one measured.
* **It sizes off the account, not off a constant.** A hardcoded notional silently becomes the
  wrong fraction the moment the account moves.
* **It refuses to trade an instrument it has no price for.** A missing bar must skip the name,
  never send an order at a stale or invented price.

The signal itself (40-day overnight momentum) is the demoted qs-z2m8 book's, unchanged.
"""

from __future__ import annotations

import importlib.util

import pytest

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus


def test_selects_only_names_with_positive_overnight_momentum() -> None:
    """The signal, isolated from Nautilus machinery so it can be tested as arithmetic."""
    import pandas as pd

    from quant.strategy.overnight_etf import select_longs

    idx = pd.bdate_range("2024-01-02", periods=50, tz="UTC")
    # AAA gaps up every night, BBB gaps down every night.
    opens = pd.DataFrame({"AAA": 101.0, "BBB": 99.0}, index=idx)
    closes = pd.DataFrame({"AAA": 100.0, "BBB": 100.0}, index=idx)

    picks = select_longs(opens, closes, window=40)

    assert picks == ["AAA"], "only the positive-overnight name is held"


def test_no_positive_name_means_no_position_not_an_equal_weight_fallback() -> None:
    """Falling back to "hold everything" when nothing qualifies would turn a signal-driven book
    into a long-only ETF basket on exactly the days the signal says stay out."""
    import pandas as pd

    from quant.strategy.overnight_etf import select_longs

    idx = pd.bdate_range("2024-01-02", periods=50, tz="UTC")
    opens = pd.DataFrame({"AAA": 99.0, "BBB": 99.0}, index=idx)
    closes = pd.DataFrame({"AAA": 100.0, "BBB": 100.0}, index=idx)

    assert select_longs(opens, closes, window=40) == []


def test_warmup_returns_none_so_the_caller_can_tell_it_apart_from_no_picks() -> None:
    """ "Not enough history yet" and "the signal says hold nothing" must not look alike: the
    first should leave existing positions alone, the second should flatten them."""
    import pandas as pd

    from quant.strategy.overnight_etf import select_longs

    idx = pd.bdate_range("2024-01-02", periods=5, tz="UTC")
    opens = pd.DataFrame({"AAA": 101.0}, index=idx)
    closes = pd.DataFrame({"AAA": 100.0}, index=idx)

    assert select_longs(opens, closes, window=40) is None


def test_target_qty_sizes_off_the_account_not_a_constant() -> None:
    """A hardcoded notional silently becomes the wrong fraction as soon as equity moves."""
    from quant.strategy.overnight_etf import target_qty

    # 400k equity, gross 0.95, 4 slots -> 95k per slot; at 100/share that is 950 shares.
    assert target_qty(equity=400_000.0, n_slots=4, price=100.0, gross=0.95) == 950
    assert target_qty(equity=800_000.0, n_slots=4, price=100.0, gross=0.95) == 1900
    # Whole shares only, rounded DOWN: rounding up overdraws, and an overdrawn order is
    # rejected outright rather than partially filled.
    assert target_qty(equity=400_000.0, n_slots=3, price=97.0, gross=0.95) == 1305


def test_no_price_means_no_order_rather_than_a_stale_one() -> None:
    from quant.strategy.overnight_etf import target_qty

    assert target_qty(equity=400_000.0, n_slots=4, price=0.0, gross=0.95) == 0
    assert target_qty(equity=400_000.0, n_slots=0, price=100.0, gross=0.95) == 0


def test_the_two_trading_moments_are_scheduled_times_not_bar_arrivals() -> None:
    """The book is close->open, so the strategy must act at the CLOCK, not when a bar shows up.

    Driving it off bar arrival was my mistake and it silently changed the book: daily bars only
    reach a live node after the close, so a bar-driven strategy holds through the intraday
    session the measured book deliberately avoids. Writing the two moments down fixes it --
    that is a design choice, not an inherent live/backtest divergence.

    Times are US/Eastern because that is when the venue opens and closes; a UTC constant would
    silently drift by an hour twice a year."""
    from quant.strategy.overnight_etf import ENTRY_ET, EXIT_ET

    assert (ENTRY_ET.hour, ENTRY_ET.minute) == (15, 55), "buy just before the 16:00 ET close"
    assert (EXIT_ET.hour, EXIT_ET.minute) == (9, 31), "sell just after the 09:30 ET open"


def test_next_fire_rolls_to_the_following_day_once_the_moment_has_passed() -> None:
    """A timer set to a time already gone today must not fire immediately and trade at the
    wrong moment -- it has to wait for tomorrow."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    from quant.strategy.overnight_etf import ENTRY_ET, next_fire_utc

    et = ZoneInfo("America/New_York")
    before = dt.datetime(2026, 7, 28, 10, 0, tzinfo=et)
    after = dt.datetime(2026, 7, 28, 17, 0, tzinfo=et)

    assert next_fire_utc(ENTRY_ET, now=before).astimezone(et).date() == before.date()
    assert next_fire_utc(ENTRY_ET, now=after).astimezone(et).date() == dt.date(2026, 7, 29)
    assert next_fire_utc(ENTRY_ET, now=before).tzinfo is dt.UTC
