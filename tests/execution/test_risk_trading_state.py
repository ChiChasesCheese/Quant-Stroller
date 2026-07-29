"""qs-lve.4 — real-time RiskManager controls: TradingState kill-switch / reduce-only,
intraday drawdown circuit breaker, absolute fat-finger notional cap. Correctness
gates (SEC 15c3-5 style), hermetic. Mirrors tests/execution/test_risk_wallets_gaps."""

from __future__ import annotations

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager, TradingState

AAPL = Symbol.parse("us.stock.AAPL")


def _acct(equity: float = 100_000.0, positions: tuple[Position, ...] = ()) -> Account:
    return Account(cash=equity, equity=equity, positions=list(positions))


def _order(side: OrderSide, qty: float) -> Order:
    return Order(client_id="t", symbol=AAPL, side=side, type=OrderType.MARKET, qty=qty)


def _buy(qty: float = 1.0) -> Order:
    return _order(OrderSide.BUY, qty)


def _sell(qty: float = 1.0) -> Order:
    return _order(OrderSide.SELL, qty)


# --- kill-switch / halt --------------------------------------------------------
def test_halt_blocks_all_new_orders() -> None:
    rm = RiskManager()
    rm.halt("manual kill-switch")
    chk = rm.check(_buy(), _acct(), mark_price=100.0)
    assert not chk.ok
    assert "halt" in chk.reason.lower()


def test_resume_reactivates_after_halt() -> None:
    rm = RiskManager()
    rm.halt()
    rm.resume()
    assert rm.state == TradingState.ACTIVE
    assert rm.check(_buy(), _acct(), mark_price=100.0).ok


# --- reduce-only ---------------------------------------------------------------
def test_reducing_state_allows_reducing_blocks_opening() -> None:
    rm = RiskManager()
    rm.set_reducing()
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acc = _acct(positions=(held,))
    # SELL shrinks the long -> allowed
    assert rm.check(_sell(10.0), acc, mark_price=100.0).ok
    # BUY grows the long -> blocked
    blocked = rm.check(_buy(10.0), acc, mark_price=100.0)
    assert not blocked.ok
    assert "reduce-only" in blocked.reason.lower()


# --- non-positive equity: liquidate, never freeze open ------------------------
def test_non_positive_equity_still_allows_closing_a_held_position() -> None:
    """A blown/negative account must still be closeable — a real margin call
    liquidates, it does not additionally strand the book open. Found re-running
    cn_pead_neutral through the hardened path: an unhedged drawdown drove equity
    negative and every subsequent flatten order (including
    quant.portfolio.sizing.target_shares' own nav<=0 -> 0.0 floor) was rejected
    right here, stranding the position at whatever size it was when equity
    crossed zero for weeks (reconcile correlation collapsed to 0.09, MaxDD
    printed -152%)."""
    rm = RiskManager()
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acc = _acct(equity=-50_000.0, positions=(held,))
    # SELL shrinks the long toward flat -> still allowed despite equity <= 0
    assert rm.check(_sell(50.0), acc, mark_price=100.0).ok
    assert rm.check(_sell(100.0), acc, mark_price=100.0).ok  # full flatten
    # BUY (increasing the long further) -> still blocked
    blocked = rm.check(_buy(10.0), acc, mark_price=100.0)
    assert not blocked.ok
    assert "non-positive equity" in blocked.reason.lower()


def test_non_positive_equity_blocks_a_fresh_entry_with_no_position() -> None:
    rm = RiskManager()
    acc = _acct(equity=0.0)
    blocked = rm.check(_buy(10.0), acc, mark_price=100.0)
    assert not blocked.ok
    assert "non-positive equity" in blocked.reason.lower()


# --- drawdown circuit breaker --------------------------------------------------
def test_drawdown_breaker_trips_and_latches_to_reducing_not_halted() -> None:
    """qs-cyre: the AUTOMATIC breaker's latch target changed from HALTED to
    REDUCING. Renamed from ``test_drawdown_breaker_trips_and_latches`` (which
    asserted ``TradingState.HALTED`` here) — this pinned the old, deliberately
    chosen behavior, so the rename+rewrite is not a silent loosening, it is the
    ticket's whole point. Evidence: Nautilus ``risk/engine.pyx`` (v1.221.0)
    denies reduce-only under HALTED but passes it under REDUCING, and our
    ``TradingState`` is a documented analog of Nautilus's enum — so a book that
    trips its OWN drawdown breaker should still be able to exit, matching a
    real margin-call liquidation, not freeze solid until a human calls
    resume(). HALTED remains available (unchanged) for a deliberate manual
    "stop and hold" — see test_hard_halt_freezes_even_flatten below."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    # peak established at 100k
    assert rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok
    # equity down 12% from peak -> breaker trips -> opening order denied, latches to REDUCING
    tripped = rm.check(_buy(), _acct(equity=88_000.0), mark_price=100.0)
    assert not tripped.ok
    assert "drawdown" in tripped.reason.lower()
    assert rm.state == TradingState.REDUCING
    # latches: recovered equity still reduce-only (opening still denied) until an
    # explicit resume() — this order is a BUY on a flat account, i.e. opening.
    assert not rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok


def test_drawdown_breaker_does_not_trip_within_threshold() -> None:
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    assert rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok
    # 8% drawdown < 10% threshold -> still active
    assert rm.check(_buy(), _acct(equity=92_000.0), mark_price=100.0).ok
    assert rm.state == TradingState.ACTIVE


def test_drawdown_breaker_reducing_state_passes_reduce_only_and_blocks_opening() -> None:
    """The core qs-cyre behavior change: once tripped to REDUCING, a held
    position stays exitable (even the very order that trips the breaker, if it
    is itself reduce-only), while opening/increasing orders are denied — same
    contract as manual set_reducing(), and matching Nautilus REDUCING."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acct_peak = _acct(equity=100_000.0, positions=(held,))
    assert rm.check(_sell(1.0), acct_peak, mark_price=100.0).ok  # establishes peak, no trip yet

    acct_dd = _acct(equity=88_000.0, positions=(held,))  # -12% -> breach
    # the tripping order itself is a SELL (reduce-only) -> still passes despite the trip
    tripped = rm.check(_sell(10.0), acct_dd, mark_price=100.0)
    assert tripped.ok, "reduce-only order must clear the gate even on the tripping tick"
    assert rm.state == TradingState.REDUCING

    # opening/increasing (BUY, grows the long) is blocked, and the trip reason surfaces
    blocked = rm.check(_buy(10.0), acct_dd, mark_price=100.0)
    assert not blocked.ok
    assert "reduce-only" in blocked.reason.lower()
    assert "drawdown" in blocked.reason.lower()

    # a full flatten (closes the remaining 90) is still fine
    assert rm.check(_order(OrderSide.SELL, 90.0), acct_dd, mark_price=100.0).ok


def test_drawdown_breaker_reducing_allows_covering_a_short() -> None:
    """Reduce-only is symmetric: a BUY that covers a short must pass too."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    short = Position(symbol=AAPL, qty=-100.0, avg_price=100.0, market_price=100.0)
    acct_peak = _acct(equity=100_000.0, positions=(short,))
    assert rm.check(_buy(1.0), acct_peak, mark_price=100.0).ok  # covering BUY, establishes peak

    acct_dd = _acct(equity=88_000.0, positions=(short,))
    cover = rm.check(_buy(10.0), acct_dd, mark_price=100.0)
    assert cover.ok
    assert rm.state == TradingState.REDUCING

    # SELL grows the short further -> blocked
    grow_short = rm.check(_sell(10.0), acct_dd, mark_price=100.0)
    assert not grow_short.ok


def test_drawdown_breaker_reducing_denies_flip_through_flat() -> None:
    """``_is_reducing`` (and therefore REDUCING) matches Nautilus reduce-only
    strictly: an order that would flip the position through zero into the
    opposite side both closes the old side AND opens a new one, so it is not
    reduce-only and must still be denied — same rule as manual REDUCING
    (test_reducing_state_allows_reducing_blocks_opening), just also exercised
    post-breaker-trip here."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acct_peak = _acct(equity=100_000.0, positions=(held,))
    assert rm.check(_sell(1.0), acct_peak, mark_price=100.0).ok

    acct_dd = _acct(equity=88_000.0, positions=(held,))
    assert rm.check(_sell(10.0), acct_dd, mark_price=100.0).ok  # trips via a reduce-only order
    assert rm.state == TradingState.REDUCING

    flip = rm.check(
        _order(OrderSide.SELL, 200.0), acct_dd, mark_price=100.0
    )  # closes 100 long + opens 100 short
    assert not flip.ok


def test_drawdown_breaker_does_not_downgrade_a_manual_halt_to_reducing() -> None:
    """The auto-trip only escalates from ACTIVE; it must never soften an
    operator's explicit halt() into the lighter REDUCING state — a manual
    "stop and hold" stays a full freeze regardless of what the equity curve
    does next."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    assert rm.check(_buy(1.0), _acct(equity=100_000.0), mark_price=100.0).ok  # establish peak
    rm.halt("manual: investigating a data feed issue")

    # -50% would trip the breaker if the book were ACTIVE
    blocked = rm.check(_buy(1.0), _acct(equity=50_000.0), mark_price=100.0)
    assert not blocked.ok
    assert rm.state == TradingState.HALTED
    assert "halt" in blocked.reason.lower()


def test_manual_halt_still_freezes_reduce_only_even_after_a_breaker_trip() -> None:
    """HALTED remains the heavier, fully-frozen state — unaffected by this
    ticket (qs-cyre only retargets the AUTOMATIC drawdown breaker). A manual
    halt() escalation on top of an auto-REDUCING book still blocks exits too,
    matching Nautilus HALTED (denies reduce-only) — see
    test_hard_halt_freezes_even_flatten for the single-call baseline."""
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acct_peak = _acct(equity=100_000.0, positions=(held,))
    assert rm.check(_sell(1.0), acct_peak, mark_price=100.0).ok

    acct_dd = _acct(equity=88_000.0, positions=(held,))
    assert rm.check(
        _sell(10.0), acct_dd, mark_price=100.0
    ).ok  # auto-trip -> REDUCING, exit still open
    assert rm.state == TradingState.REDUCING

    rm.halt("manual escalation to full freeze")
    assert rm.state == TradingState.HALTED
    frozen = rm.check(_sell(10.0), acct_dd, mark_price=100.0)
    assert not frozen.ok  # even reduce-only denied now


# --- absolute fat-finger notional cap -----------------------------------------
def test_max_order_notional_blocks_oversized_order() -> None:
    # 1000 * 100 = 100k > 50k cap (and only 10% of a 1M book, so the pct cap is fine).
    rm = RiskManager(max_order_notional=50_000.0)
    chk = rm.check(_buy(1000.0), _acct(equity=1_000_000.0), mark_price=100.0)
    assert not chk.ok
    assert "fat-finger" in chk.reason.lower()


# --- default (no new params) is unchanged -------------------------------------
def test_default_state_is_active_and_passes_sane_order() -> None:
    rm = RiskManager()
    assert rm.state == TradingState.ACTIVE
    assert rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok


# --- rate limiter (qs-lve.4 AC ③) ---------------------------------------------
def test_rate_limiter_blocks_burst_then_recovers_after_window() -> None:
    from datetime import UTC, datetime, timedelta

    rm = RiskManager(max_orders_per_window=2, rate_window_sec=60.0)
    t0 = datetime(2026, 7, 22, tzinfo=UTC)
    acct = _acct()
    assert rm.check(_buy(), acct, mark_price=100.0, now=t0).ok
    assert rm.check(_buy(), acct, mark_price=100.0, now=t0).ok
    # third within the window is throttled
    third = rm.check(_buy(), acct, mark_price=100.0, now=t0)
    assert not third.ok and "rate limit" in third.reason
    # once the window rolls past, quota frees again
    assert rm.check(_buy(), acct, mark_price=100.0, now=t0 + timedelta(seconds=61)).ok


def test_rate_limiter_only_counts_orders_that_clear_other_checks() -> None:
    # a rejected order must NOT consume rate quota (throttle runs last).
    from datetime import UTC, datetime

    rm = RiskManager(max_orders_per_window=1, max_order_notional=500.0)
    t0 = datetime(2026, 7, 22, tzinfo=UTC)
    acct = _acct()
    # oversized order rejected on fat-finger, does not use the single-slot window
    assert not rm.check(_buy(100.0), acct, mark_price=100.0, now=t0).ok
    # a sane order still gets the slot
    assert rm.check(_buy(1.0), acct, mark_price=100.0, now=t0).ok


# --- price band ----------------------------------------------------------------
def test_price_band_blocks_limit_far_from_mark() -> None:
    rm = RiskManager(price_band_pct=0.05)
    far = Order(
        client_id="t",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=120.0,
    )
    chk = rm.check(far, _acct(), mark_price=100.0)  # 20% above mark, band is 5%
    assert not chk.ok and "price band" in chk.reason
    near = Order(
        client_id="t",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=103.0,
    )
    assert rm.check(near, _acct(), mark_price=100.0).ok


# --- per-symbol position cap ---------------------------------------------------
def test_per_symbol_cap_blocks_oversized_but_allows_reducing() -> None:
    rm = RiskManager(max_symbol_position_pct=0.20)
    held = Position(symbol=AAPL, qty=180.0, avg_price=100.0, market_price=100.0)
    acct = _acct(equity=100_000.0, positions=(held,))
    # buying 100 more → 280 * 100 = 28k = 28% > 20% cap
    assert not rm.check(_buy(100.0), acct, mark_price=100.0).ok
    # selling (reducing) always allowed, even already over the cap
    assert rm.check(_sell(50.0), acct, mark_price=100.0).ok


# --- sell-side exposure cap (qs-243k) -------------------------------------------
# Before this ticket, max_position_pct/max_gross_exposure were gated on
# `order.side == OrderSide.BUY`, so ANY sell — including a naked short opened
# from flat — bypassed both caps outright (qs-5hjo's mirror-image gap: that
# ticket fixed reduce-only orders being wrongly BLOCKED, this one fixes
# opening orders being wrongly ALLOWED). These tests pin the fix: the gate is
# now EXPOSURE (opening vs reducing), never order.side.
def test_sell_opening_short_from_flat_beyond_position_pct_rejected() -> None:
    rm = RiskManager(max_position_pct=0.01)
    chk = rm.check(_sell(10.0), _acct(equity=10_000.0), mark_price=100.0)
    assert not chk.ok
    assert "single-trade notional" in chk.reason


def test_sell_opening_short_from_flat_within_position_pct_allowed() -> None:
    rm = RiskManager(max_position_pct=0.5)
    assert rm.check(_sell(10.0), _acct(equity=100_000.0), mark_price=100.0).ok


def test_sell_reducing_a_long_bypasses_position_pct_even_over_cap() -> None:
    # qs-5hjo precedent must survive: shrinking an existing long is an exit,
    # not new exposure, so it stays exempt even against a cap that would
    # otherwise reject its raw notional many times over.
    rm = RiskManager(max_position_pct=0.001)
    held = Position(symbol=AAPL, qty=100.0, avg_price=100.0, market_price=100.0)
    acct = _acct(equity=100_000.0, positions=(held,))
    assert rm.check(_sell(10.0), acct, mark_price=100.0).ok


def test_sell_growing_an_existing_short_beyond_gross_exposure_rejected() -> None:
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=0.6)
    short = Position(symbol=AAPL, qty=-50.0, avg_price=100.0, market_price=100.0)
    acct = _acct(equity=10_000.0, positions=(short,))
    # current gross = 5_000 (50%); growing the short by 20 -> 7_000 (70%) > 60% cap.
    chk = rm.check(_sell(20.0), acct, mark_price=100.0)
    assert not chk.ok
    assert "gross exposure" in chk.reason


def test_gross_exposure_counts_long_and_short_absolute_not_net() -> None:
    # A 0.5-long + 0.5-short book is 1.0 gross, never 0 net — abs() per leg,
    # not a net sum across the book. Long AAPL 50%, short MSFT 50%, equity 10k:
    # current gross is already 100% of equity, right at a 1.0 cap.
    msft = Symbol.parse("us.stock.MSFT")
    long_leg = Position(symbol=AAPL, qty=50.0, avg_price=100.0, market_price=100.0)
    short_leg = Position(symbol=msft, qty=-50.0, avg_price=100.0, market_price=100.0)
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=1.0)
    acct = _acct(equity=10_000.0, positions=(long_leg, short_leg))
    # Adding even 1 more share of the long pushes gross past 1.0 -> rejected.
    # If gross were computed as a NET sum (5_000 - 5_000 = 0) this would pass.
    chk = rm.check(_buy(1.0), acct, mark_price=100.0)
    assert not chk.ok
    assert "gross exposure" in chk.reason


def test_sell_flip_through_flat_charges_only_the_opening_leg_past_flat() -> None:
    # Flip-through-flat (long -> short in one order) is not "reducing" (sign
    # crosses zero), but qs-243k charges only the OPENING leg past flat against
    # max_position_pct -- same _exposure_split() precedent already used by
    # max_symbol_position_pct/max_order_notional, not the whole order notional.
    held = Position(symbol=AAPL, qty=50.0, avg_price=100.0, market_price=100.0)
    acct = _acct(equity=10_000.0, positions=(held,))
    rm = RiskManager(max_position_pct=0.5, max_gross_exposure=5.0)
    # SELL 80: closes the 50 long, opens a 30 short. Opening leg notional =
    # 30*100 = 3_000 = 30% of equity <= 50% cap -> passes, even though the
    # FULL order's notional (80*100=8_000=80%) would have blown the cap.
    assert rm.check(_sell(80.0), acct, mark_price=100.0).ok


def test_sell_flip_through_flat_rejected_when_opening_leg_itself_over_cap() -> None:
    held = Position(symbol=AAPL, qty=50.0, avg_price=100.0, market_price=100.0)
    acct = _acct(equity=10_000.0, positions=(held,))
    rm = RiskManager(max_position_pct=0.3, max_gross_exposure=5.0)
    # SELL 200: closes the 50 long, opens a 150 short. Opening leg notional =
    # 150*100 = 15_000 = 150% of equity > 30% cap -> rejected.
    chk = rm.check(_sell(200.0), acct, mark_price=100.0)
    assert not chk.ok
    assert "single-trade notional" in chk.reason


# --- blacklist -----------------------------------------------------------------
def test_blacklist_blocks_symbol() -> None:
    rm = RiskManager(symbol_blacklist=(str(AAPL),))
    chk = rm.check(_buy(), _acct(), mark_price=100.0)
    assert not chk.ok and "blacklist" in chk.reason


# --- kill-switch optional flatten (qs-lve.4 AC ①) -----------------------------
def test_flatten_orders_generates_reduce_only_closes() -> None:
    msft = Symbol.parse("us.stock.MSFT")
    acct = _acct(
        positions=(
            Position(symbol=AAPL, qty=100.0, avg_price=150.0, market_price=155.0),
            Position(symbol=msft, qty=-50.0, avg_price=300.0, market_price=295.0),
            Position(symbol=Symbol.parse("us.stock.NVDA"), qty=0.0, avg_price=0.0),  # flat: skip
        )
    )
    rm = RiskManager()
    orders = rm.flatten_orders(acct)
    by_sym = {str(o.symbol): o for o in orders}
    assert set(by_sym) == {str(AAPL), str(msft)}  # flat NVDA skipped
    assert by_sym[str(AAPL)].side == OrderSide.SELL and by_sym[str(AAPL)].qty == 100.0
    assert by_sym[str(msft)].side == OrderSide.BUY and by_sym[str(msft)].qty == 50.0


def test_flatten_orders_pass_in_reducing_state() -> None:
    # the "kill-switch WITH flatten" workflow: set_reducing() stops all new/opening
    # orders, and the reduce-only flatten orders still clear the gate to exit.
    acct = _acct(positions=(Position(symbol=AAPL, qty=100.0, avg_price=150.0, market_price=100.0),))
    rm = RiskManager()
    rm.set_reducing()
    assert not rm.check(_buy(10.0), acct, mark_price=100.0).ok  # opening blocked
    for o in rm.flatten_orders(acct):
        assert rm.check(o, acct, mark_price=100.0).ok, f"flatten order {o.client_id} was blocked"


def test_hard_halt_freezes_even_flatten() -> None:
    # a hard halt() is a total freeze (stop AND hold) — it does not pass its own flatten;
    # that is the deliberate difference from the reduce-only flatten workflow above.
    # Unchanged by qs-cyre: only the AUTOMATIC drawdown breaker's latch target moved to
    # REDUCING; a manual halt() is still the heavier, fully-frozen HALTED state, matching
    # Nautilus HALTED (denies reduce-only too, risk/engine.pyx v1.221.0).
    acct = _acct(positions=(Position(symbol=AAPL, qty=100.0, avg_price=150.0, market_price=100.0),))
    rm = RiskManager()
    rm.halt("total freeze")
    assert not rm.check(rm.flatten_orders(acct)[0], acct, mark_price=100.0).ok
