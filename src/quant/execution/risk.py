"""Pre-trade risk checks — the per-ORDER real-time gate. Keep it boring and obvious.

Two distinct risk layers, wired ONCE each (qs-lve.4 AC ⑤ — not double-implemented):

- ``RiskManager`` (this module) is the **per-order pre-trade gate**: every order the
  live/paper engine is about to submit passes ``check()`` (wired in
  ``execution.engine.LiveEngine`` — ``self.risk.check(order, account, mark)``). It
  enforces the SEC 15c3-5-style order-level controls: kill-switch / halt, reduce-only,
  fat-finger notional cap, price band, per-symbol + gross exposure caps, an order-rate
  throttle, a blacklist, and a latching intraday-drawdown breaker. It is a pure
  checker/generator — it never itself submits.
- ``execution.protections.ProtectionManager`` (qs-jl1) is the **book/strategy-level
  guard**: freqtrade-style entry/exit locks over a book's realized trades + equity
  curve (``StoplossGuard`` / ``MaxDrawdownStop`` / ``CooldownPeriod``), applied via
  ``protected_tick`` at the reconcile/book layer, not per venue order.

They are complementary, at different layers (one order, one book), each wired at a
single site — a per-order gate and a per-book guard, not two copies of the same control.
The drawdown concepts differ accordingly: ``max_intraday_drawdown_pct`` here is an
order-gate breaker on live equity; ``MaxDrawdownStop`` there is a peak-to-current
book-drawdown lock over a lookback.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from quant.core.types import Account, Order, OrderSide, OrderType


class TradingState(StrEnum):
    """Kill-switch state (Nautilus ``TradingState`` analog, qs-lve.4).

    ``ACTIVE`` = normal; ``REDUCING`` = only position-reducing orders pass
    (reduce-only); ``HALTED`` = all new orders denied. The drawdown circuit
    breaker latches to ``HALTED`` until an explicit :meth:`RiskManager.resume`.
    """

    ACTIVE = "active"
    REDUCING = "reducing"
    HALTED = "halted"


@dataclass
class RiskCheck:
    ok: bool
    reason: str = ""


class RiskManager:
    def __init__(
        self,
        max_position_pct: float = 0.10,
        max_gross_exposure: float = 1.0,
        symbol_blacklist: tuple[str, ...] = (),
        price_band_pct: float | None = None,
        max_orders_per_window: int | None = None,
        rate_window_sec: float = 60.0,
        max_symbol_position_pct: float | None = None,
        state: TradingState = TradingState.ACTIVE,
        max_order_notional: float | None = None,
        max_intraday_drawdown_pct: float | None = None,
    ) -> None:
        self.max_position_pct = max_position_pct
        self.max_gross_exposure = max_gross_exposure
        self.blacklist = set(symbol_blacklist)
        self.price_band_pct = price_band_pct
        self.max_orders_per_window = max_orders_per_window
        self.rate_window_sec = rate_window_sec
        self.max_symbol_position_pct = max_symbol_position_pct
        # qs-lve.4 real-time controls.
        self.state = state
        self.max_order_notional = max_order_notional  # absolute fat-finger size cap
        self.max_intraday_drawdown_pct = max_intraday_drawdown_pct  # latching circuit breaker
        self._peak_equity = 0.0
        self._halt_reason = ""
        self._approved_at: deque[datetime] = deque()

    # -- kill-switch / trading-state (qs-lve.4) --------------------------------
    def halt(self, reason: str = "") -> None:
        """Kill-switch: deny all new orders until :meth:`resume`."""
        self.state = TradingState.HALTED
        self._halt_reason = reason

    def set_reducing(self) -> None:
        """Reduce-only: only position-reducing orders pass."""
        self.state = TradingState.REDUCING

    def resume(self) -> None:
        """Clear halt/reduce-only back to ACTIVE (also re-arms the breaker)."""
        self.state = TradingState.ACTIVE
        self._halt_reason = ""

    def flatten_orders(self, account: Account, *, client_prefix: str = "flatten") -> list[Order]:
        """The kill-switch's OPTIONAL flatten (qs-lve.4 AC ①): the reduce-only MARKET
        orders that close every open position. RiskManager stays a pure generator — it
        returns the orders; the engine submits them.

        Workflow: a "kill-switch WITH flatten" is :meth:`set_reducing` (stop all new /
        opening orders) followed by submitting these — they are reduce-only, so they
        clear the ``REDUCING`` gate while every opening order is refused. A hard
        :meth:`halt` (``HALTED``) is instead a total freeze that holds everything,
        including exits, and does NOT pass its own flatten (use it when you want to stop
        and hold, not liquidate). A long is closed with a SELL, a short with a BUY; flat
        positions are skipped."""
        orders: list[Order] = []
        for pos in account.positions:
            if pos.qty == 0:
                continue
            side = OrderSide.SELL if pos.qty > 0 else OrderSide.BUY
            orders.append(
                Order(
                    client_id=f"{client_prefix}-{pos.symbol}",
                    symbol=pos.symbol,
                    side=side,
                    type=OrderType.MARKET,
                    qty=abs(pos.qty),
                )
            )
        return orders

    def _is_reducing(self, order: Order, account: Account) -> bool:
        """True iff ``order`` shrinks |net position| for its symbol (no zero-cross flip)."""
        sym_key = str(order.symbol)
        cur = sum(p.qty for p in account.positions if str(p.symbol) == sym_key)
        delta = order.qty if order.side == OrderSide.BUY else -order.qty
        resulting = cur + delta
        return abs(resulting) < abs(cur) and resulting * cur >= 0

    def check(
        self,
        order: Order,
        account: Account,
        mark_price: float,
        now: datetime | None = None,
    ) -> RiskCheck:
        sym_key = str(order.symbol)
        if sym_key in self.blacklist:
            return RiskCheck(False, f"{order.symbol} is blacklisted")
        if account.equity <= 0 and not self._is_reducing(order, account):
            # A blown/negative account must still be able to CLOSE what it holds —
            # a real margin call liquidates, it does not additionally freeze the
            # book open. Blocking every order unconditionally here (found
            # re-running cn_pead_neutral through the hardened path: an unhedged
            # drawdown drove equity negative and every subsequent flatten order —
            # including quant.portfolio.sizing.target_shares' own nav<=0 -> 0.0
            # floor — was rejected right here) stranded the position at whatever
            # size it was when equity crossed zero, so it kept mark-to-market
            # swinging for weeks with no way to exit (reconcile correlation
            # collapsed to 0.09, MaxDD printed -152%). Reducing/exit orders must
            # still pass; only NEW or INCREASING exposure is refused.
            return RiskCheck(False, "non-positive equity")
        if mark_price <= 0:
            # A zero/garbage mark would zero out every notional check below,
            # silently waving any order size through.
            return RiskCheck(False, f"non-positive mark price {mark_price}")

        # Intraday drawdown circuit breaker (qs-lve.4): track peak equity across
        # ticks; a breach latches to HALTED (stays until an explicit resume()).
        if self.max_intraday_drawdown_pct is not None:
            self._peak_equity = max(self._peak_equity, account.equity)
            if self._peak_equity > 0:
                dd = (self._peak_equity - account.equity) / self._peak_equity
                if dd > self.max_intraday_drawdown_pct and self.state != TradingState.HALTED:
                    self.state = TradingState.HALTED
                    self._halt_reason = (
                        f"intraday drawdown {dd:.1%} > {self.max_intraday_drawdown_pct:.1%}"
                    )

        # Trading-state gate (kill-switch / reduce-only).
        if self.state == TradingState.HALTED:
            return RiskCheck(False, f"trading halted ({self._halt_reason or 'kill-switch'})")
        if self.state == TradingState.REDUCING and not self._is_reducing(order, account):
            return RiskCheck(False, "reduce-only: opening/increasing orders blocked")

        # Absolute fat-finger notional cap (independent of equity-relative caps).
        if self.max_order_notional is not None and order.qty * mark_price > self.max_order_notional:
            return RiskCheck(
                False,
                f"fat-finger: order notional {order.qty * mark_price:.0f} > cap "
                f"{self.max_order_notional:.0f}",
            )
        if (
            self.price_band_pct is not None
            and order.limit_price is not None
            and abs(order.limit_price / mark_price - 1.0) > self.price_band_pct
        ):
            return RiskCheck(
                False,
                f"limit {order.limit_price} outside price band "
                f"±{self.price_band_pct:.0%} of mark {mark_price}",
            )
        if self.max_symbol_position_pct is not None:
            cur = sum(p.qty for p in account.positions if str(p.symbol) == sym_key)
            delta = order.qty if order.side == OrderSide.BUY else -order.qty
            resulting = cur + delta
            # Risk-reducing orders always pass: the exit door stays open even
            # when the position is already over the cap.
            reducing = abs(resulting) < abs(cur) and resulting * cur >= 0
            if (
                not reducing
                and abs(resulting) * mark_price / account.equity > self.max_symbol_position_pct
            ):
                return RiskCheck(
                    False,
                    f"resulting position {resulting:.0f} x {mark_price} exceeds "
                    f"{self.max_symbol_position_pct:.0%} per-symbol position limit",
                )
        notional = order.qty * mark_price
        if order.side == OrderSide.BUY and not self._is_reducing(order, account):
            # Reducing orders (covering a short, trimming a long) are exempt —
            # same "the exit door stays open" rule max_symbol_position_pct
            # already applies just above. Without this, a short that grows
            # oversized relative to a SHRUNKEN equity (the exact propshop
            # failure mode this cap exists for) can never be covered: the
            # covering BUY's notional is, by construction, close to the
            # position's ORIGINAL (pre-drawdown) size, so it trips this same
            # cap and gets rejected — trapping the position open while the
            # loss keeps compounding (found re-running cn_pead_neutral: the
            # book's -1.0 INDEX short grew to ~10x max_position_pct of the
            # shrunken equity and every covering attempt was refused for
            # weeks). A blocked exit is strictly worse than an oversized one.
            if notional / account.equity > self.max_position_pct:
                return RiskCheck(
                    False,
                    f"single-trade notional {notional:.0f} > {self.max_position_pct:.0%} of equity",
                )
            current_gross = sum(abs(p.market_value or 0.0) for p in account.positions)
            if (current_gross + notional) / account.equity > self.max_gross_exposure:
                return RiskCheck(False, "gross exposure would exceed limit")
        # Rate throttle last: it guards venue message rate, so only orders that
        # clear every other check consume window quota.
        if self.max_orders_per_window is not None:
            ts = now or order.created_at or datetime.now(UTC)
            while (
                self._approved_at
                and (ts - self._approved_at[0]).total_seconds() >= self.rate_window_sec
            ):
                self._approved_at.popleft()
            if len(self._approved_at) >= self.max_orders_per_window:
                return RiskCheck(
                    False,
                    f"order rate limit: {self.max_orders_per_window} per "
                    f"{self.rate_window_sec:.0f}s window reached",
                )
            self._approved_at.append(ts)
        return RiskCheck(True)
