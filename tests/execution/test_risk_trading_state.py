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
def test_drawdown_breaker_trips_and_latches() -> None:
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    # peak established at 100k
    assert rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok
    # equity down 12% from peak -> breaker trips -> deny + HALTED
    tripped = rm.check(_buy(), _acct(equity=88_000.0), mark_price=100.0)
    assert not tripped.ok
    assert "drawdown" in tripped.reason.lower()
    assert rm.state == TradingState.HALTED
    # latches: recovered equity still halted until an explicit resume()
    assert not rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok


def test_drawdown_breaker_does_not_trip_within_threshold() -> None:
    rm = RiskManager(max_intraday_drawdown_pct=0.10)
    assert rm.check(_buy(), _acct(equity=100_000.0), mark_price=100.0).ok
    # 8% drawdown < 10% threshold -> still active
    assert rm.check(_buy(), _acct(equity=92_000.0), mark_price=100.0).ok
    assert rm.state == TradingState.ACTIVE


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
