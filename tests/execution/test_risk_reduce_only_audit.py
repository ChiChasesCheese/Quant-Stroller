"""qs-5hjo — systematic audit: every RiskManager cap that exists to stop an
order from OPENING too much exposure must exempt the part of an order that
REDUCES exposure. A blocked exit is strictly worse than an oversized position:
it strands the book open while the loss compounds (the v0.5 cn_pead_neutral
failure mode that PR #483 first hit on ``max_position_pct``).

The exemption is defined on exposure, never on ``order.side``: a BUY against a
short is an exit, but a BUY *past* flat opens a new long, and that opening part
must still be capped. Each cap gets a test in both directions.

Caps audited here that are deliberately NOT exempt (they deny an exit, but only
transiently or by design) are pinned at the bottom so the choice is explicit.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _pos(symbol: Symbol, qty: float, mark: float) -> Position:
    return Position(symbol=symbol, qty=qty, avg_price=mark, market_price=mark)


def _acct(equity: float, *positions: Position) -> Account:
    return Account(cash=equity, equity=equity, positions=list(positions))


def _order(side: OrderSide, qty: float, symbol: Symbol = AAPL) -> Order:
    return Order(client_id="t", symbol=symbol, side=side, type=OrderType.MARKET, qty=qty)


# --- the headline invariant ----------------------------------------------------
def test_full_flatten_of_an_oversized_short_clears_every_cap() -> None:
    """A short sized against a healthy book, then a drawdown: the position is now
    many multiples of every equity-relative cap AND of the absolute fat-finger
    cap. Covering it in full must clear all of them at once — that is the only
    order that makes the account safer."""
    rm = RiskManager(
        max_position_pct=0.10,
        max_gross_exposure=1.0,
        max_symbol_position_pct=0.05,
        max_order_notional=10_000.0,
    )
    held = _pos(AAPL, -500.0, 1300.0)  # |mv| 650k against a shrunken 3k equity
    acct = Account(cash=653_000.0, equity=3_000.0, positions=[held])
    cover = _order(OrderSide.BUY, 500.0)
    chk = rm.check(cover, acct, mark_price=1300.0)
    assert chk.ok, chk.reason


# --- absolute fat-finger notional cap (max_order_notional) --------------------
def test_fat_finger_cap_does_not_trap_a_position_larger_than_the_cap() -> None:
    # 500 short @100 = 50k notional to cover, against a 20k fat-finger cap.
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0, max_order_notional=20_000.0)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    chk = rm.check(_order(OrderSide.BUY, 500.0), acct, mark_price=100.0)
    assert chk.ok, chk.reason


def test_fat_finger_cap_binds_the_opening_part_of_a_zero_crossing_buy() -> None:
    """Cross-zero boundary: BUY 700 against a 500 short covers 500 and opens 200.
    Only the 200 (20k) is new exposure — under the 30k cap. BUY 1000 opens 500
    (50k) and must be refused. Side alone cannot tell these apart."""
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0, max_order_notional=30_000.0)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    ok = rm.check(_order(OrderSide.BUY, 700.0), acct, mark_price=100.0)
    assert ok.ok, ok.reason
    blocked = rm.check(_order(OrderSide.BUY, 1000.0), acct, mark_price=100.0)
    assert not blocked.ok
    assert "fat-finger" in blocked.reason


def test_fat_finger_cap_still_blocks_a_fresh_oversized_entry() -> None:
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0, max_order_notional=30_000.0)
    blocked = rm.check(_order(OrderSide.BUY, 700.0), _acct(100_000.0), mark_price=100.0)
    assert not blocked.ok
    assert "fat-finger" in blocked.reason


# --- single-trade notional cap (max_position_pct) -----------------------------
def test_single_trade_notional_cap_binds_the_opening_part_of_a_zero_crossing_buy() -> None:
    """PR #483 exempted a pure cover; the cross-zero case still charged the whole
    order. BUY 700 over a 500 short opens 200 (20% of equity, under the 30% cap);
    BUY 1000 opens 500 (50%) and must be refused."""
    rm = RiskManager(max_position_pct=0.30, max_gross_exposure=10.0)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    ok = rm.check(_order(OrderSide.BUY, 700.0), acct, mark_price=100.0)
    assert ok.ok, ok.reason
    blocked = rm.check(_order(OrderSide.BUY, 1000.0), acct, mark_price=100.0)
    assert not blocked.ok
    assert "single-trade notional" in blocked.reason


# --- gross exposure cap (max_gross_exposure) ----------------------------------
def test_gross_exposure_cap_charges_the_net_change_not_the_raw_notional() -> None:
    """Gross exposure after a zero-crossing BUY is 90k - 50k + 20k = 60k, well
    inside a 1.0x ceiling on 100k equity — adding the raw 70k notional to the
    current 90k (1.6x) would wrongly refuse an order that *shrinks* AAPL risk."""
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=1.0)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0), _pos(MSFT, 400.0, 100.0))
    ok = rm.check(_order(OrderSide.BUY, 700.0), acct, mark_price=100.0)
    assert ok.ok, ok.reason
    # 1500 leaves +1000 AAPL: 90k - 50k + 100k = 140k = 1.4x -> refused.
    blocked = rm.check(_order(OrderSide.BUY, 1500.0), acct, mark_price=100.0)
    assert not blocked.ok
    assert "gross exposure" in blocked.reason


# --- per-symbol position cap (max_symbol_position_pct) — already exempt -------
def test_per_symbol_cap_exempts_a_cover_but_binds_a_zero_crossing_buy() -> None:
    """Regression pin for the exemption this cap already had (the one
    max_position_pct was missing). Covering a short that is 3x the cap passes;
    a BUY that flips it to a long past the cap does not."""
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0, max_symbol_position_pct=0.20)
    acct = _acct(100_000.0, _pos(AAPL, -600.0, 100.0))  # 60% of equity, cap 20%
    assert rm.check(_order(OrderSide.BUY, 600.0), acct, mark_price=100.0).ok
    blocked = rm.check(_order(OrderSide.BUY, 900.0), acct, mark_price=100.0)  # -> +300 = 30%
    assert not blocked.ok
    assert "per-symbol position limit" in blocked.reason


# --- caps that deliberately deny exits too (pinned, not changed) --------------
def test_blacklist_blocks_the_exit_too_by_design() -> None:
    """A blacklist is a "do not trade this symbol at all" control (compliance /
    restricted list), not a size cap — so it refuses exits as well. Pinned
    explicitly: if a held name is ever blacklisted, the position is stranded and
    must be unwound by removing it from the list."""
    rm = RiskManager(symbol_blacklist=(str(AAPL),))
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    chk = rm.check(_order(OrderSide.BUY, 500.0), acct, mark_price=100.0)
    assert not chk.ok
    assert "blacklisted" in chk.reason


def test_rate_throttle_delays_an_exit_but_never_strands_it() -> None:
    """The throttle guards venue message rate; it denies exits too, but only for
    the remainder of the window — unlike a notional cap it cannot latch."""
    rm = RiskManager(max_orders_per_window=1, rate_window_sec=60.0)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    t0 = datetime(2026, 7, 27, tzinfo=UTC)
    assert rm.check(_order(OrderSide.SELL, 1.0, MSFT), acct, mark_price=100.0, now=t0).ok
    throttled = rm.check(_order(OrderSide.BUY, 500.0), acct, mark_price=100.0, now=t0)
    assert not throttled.ok and "rate limit" in throttled.reason
    later = t0 + timedelta(seconds=61)
    assert rm.check(_order(OrderSide.BUY, 500.0), acct, mark_price=100.0, now=later).ok


def test_price_band_applies_to_a_reducing_limit_order() -> None:
    """Not a size cap: an exit priced 20% off mark is a bad *price*, and the fix
    is to resubmit inside the band (or MARKET), not to wave it through."""
    rm = RiskManager(price_band_pct=0.05)
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    far = Order(
        client_id="t",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=500.0,
        limit_price=120.0,
    )
    assert not rm.check(far, acct, mark_price=100.0).ok
    near = far.model_copy(update={"limit_price": 103.0})
    assert rm.check(near, acct, mark_price=100.0).ok


def test_non_positive_mark_blocks_an_exit_too() -> None:
    """Without a usable mark every notional check silently passes, so the gate
    refuses outright rather than sizing an exit off a garbage price."""
    rm = RiskManager()
    acct = _acct(100_000.0, _pos(AAPL, -500.0, 100.0))
    chk = rm.check(_order(OrderSide.BUY, 500.0), acct, mark_price=0.0)
    assert not chk.ok
    assert "mark price" in chk.reason
