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
    (reduce-only); ``HALTED`` = all new orders denied, INCLUDING reduce-only —
    a total freeze. This mirrors Nautilus's own semantics exactly (verified
    against ``risk/engine.pyx`` v1.221.0, qs-cyre): HALTED denies every
    Submit/Modify, REDUCING passes reduce-only and denies opening/increasing.

    The AUTOMATIC intraday-drawdown circuit breaker latches to ``REDUCING``
    (qs-cyre — changed from ``HALTED``): a stopped-out book should still be
    able to exit, same as a real margin-call liquidation, not freeze solid
    until a human calls :meth:`RiskManager.resume`. ``HALTED`` stays reserved
    for a deliberate MANUAL "stop and hold" via :meth:`RiskManager.halt` — the
    breaker never sets it, and never downgrades an existing manual HALTED.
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

    def _exposure_split(self, order: Order, account: Account) -> tuple[float, float, float]:
        """``(current, resulting, opening)`` net quantities for ``order``'s symbol.

        ``opening`` is the part of the order that *increases* ``|net position|`` —
        the only part a "don't open too much" cap may charge (qs-5hjo). The
        distinction cannot be made from ``order.side``: a BUY against a short is
        an exit, and an order that crosses zero is both halves at once (covering
        a 500 short with a BUY 700 reduces 500 and opens 200). Treating
        reduce-only as all-or-nothing would then charge the exit half for
        exposure it is removing, so the two halves are split here and every cap
        below charges ``opening`` only.
        """
        sym_key = str(order.symbol)
        cur = sum(p.qty for p in account.positions if str(p.symbol) == sym_key)
        delta = order.qty if order.side == OrderSide.BUY else -order.qty
        resulting = cur + delta
        if cur == 0.0 or (delta >= 0.0) == (cur > 0.0):
            opening = abs(delta)  # nothing to net against: the whole order opens
        else:
            opening = max(0.0, abs(delta) - abs(cur))  # covers first, opens the rest
        return cur, resulting, opening

    def _is_reducing(self, order: Order, account: Account) -> bool:
        """True iff ``order`` shrinks |net position| for its symbol (no zero-cross flip)."""
        _cur, _resulting, opening = self._exposure_split(order, account)
        return order.qty > 0 and opening == 0.0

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
        # ticks; a breach latches to REDUCING (qs-cyre — stays until an explicit
        # resume(); reduce-only stays open so a stopped-out book can still exit,
        # matching a real margin-call liquidation rather than freezing solid).
        # Only escalates from ACTIVE: it must never downgrade an operator's
        # explicit halt() (HALTED stays HALTED), and once already latched to
        # REDUCING there is nothing heavier to escalate to, so re-tripping is a
        # no-op (first trip's reason is kept, same latching feel as before).
        if self.max_intraday_drawdown_pct is not None:
            self._peak_equity = max(self._peak_equity, account.equity)
            if self._peak_equity > 0:
                dd = (self._peak_equity - account.equity) / self._peak_equity
                if dd > self.max_intraday_drawdown_pct and self.state == TradingState.ACTIVE:
                    self.state = TradingState.REDUCING
                    self._halt_reason = (
                        f"intraday drawdown {dd:.1%} > {self.max_intraday_drawdown_pct:.1%}"
                    )

        # Trading-state gate (kill-switch / reduce-only).
        if self.state == TradingState.HALTED:
            return RiskCheck(False, f"trading halted ({self._halt_reason or 'kill-switch'})")
        if self.state == TradingState.REDUCING and not self._is_reducing(order, account):
            detail = f" ({self._halt_reason})" if self._halt_reason else ""
            return RiskCheck(False, f"reduce-only: opening/increasing orders blocked{detail}")

        cur, resulting, opening_qty = self._exposure_split(order, account)
        opening_notional = opening_qty * mark_price

        # Absolute fat-finger notional cap (independent of equity-relative caps).
        # Charged on the OPENING part: a typo ("SELL 100000" for "SELL 1000")
        # still shows up as new exposure, while unwinding a position that is
        # itself larger than the cap must not be refused — the cap is there to
        # stop bad orders going out, not to weld an existing position shut.
        if self.max_order_notional is not None and opening_notional > self.max_order_notional:
            return RiskCheck(
                False,
                f"fat-finger: opening notional {opening_notional:.0f} > cap "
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
        # Risk-reducing orders always pass this one: the exit door stays open even
        # when the position is already over the cap. A zero-crossing order is not
        # reducing, and is capped on the position it would LEAVE.
        if (
            self.max_symbol_position_pct is not None
            and not self._is_reducing(order, account)
            and abs(resulting) * mark_price / account.equity > self.max_symbol_position_pct
        ):
            return RiskCheck(
                False,
                f"resulting position {resulting:.0f} x {mark_price} exceeds "
                f"{self.max_symbol_position_pct:.0%} per-symbol position limit",
            )
        if opening_qty > 0:
            # Gated on EXPOSURE via `opening_qty` (qs-243k), not on order.side —
            # closes qs-5hjo's mirror-image gap. Before this fix the gate was
            # `order.side == OrderSide.BUY`, so ANY sell — including a naked
            # short opened from flat — bypassed both caps outright; the default
            # papertrack config (max_position_pct=0.25 / max_gross_exposure=0.95)
            # then left short notional literally uncapped in every live/paper
            # path (pinned, now rewritten, by tests/risk/test_risk_router.py::
            # test_sell_opening_a_short_is_capped_by_max_position_pct).
            #
            # Only the OPENING part of the order is charged — same "the exit door
            # stays open" rule max_symbol_position_pct/max_order_notional already
            # apply just above, extended here for consistency (one split rule
            # across every cap in this file, not a bespoke fourth one). Without
            # it, a position that grows oversized relative to a SHRUNKEN equity
            # (the exact propshop failure mode this cap exists for) can never be
            # closed: the closing order's notional is, by construction, close to
            # the position's ORIGINAL (pre-drawdown) size, so it would trip this
            # same cap and get rejected — trapping the position open while the
            # loss keeps compounding (found re-running cn_pead_neutral: the
            # book's -1.0 INDEX short grew to ~10x max_position_pct of the
            # shrunken equity and every covering attempt was refused for weeks).
            # A blocked exit is strictly worse than an oversized one. A
            # flip-through-flat order is charged only on the excess past flat
            # (`opening_qty`), same split as the per-symbol/fat-finger caps.
            if opening_notional / account.equity > self.max_position_pct:
                return RiskCheck(
                    False,
                    f"single-trade notional {opening_notional:.0f} > "
                    f"{self.max_position_pct:.0%} of equity",
                )
            # abs() per LEG, not net across the book (qs-243k) — a 0.5 long +
            # 0.5 short account already counts as 1.0 gross here, never 0; this
            # was already correct before qs-243k (only the `opening_qty > 0`
            # gate above it was side-gated), verified by
            # test_gross_exposure_counts_long_and_short_absolute_not_net.
            current_gross = sum(abs(p.market_value or 0.0) for p in account.positions)
            # Gross AFTER the fill: charging the raw notional would double-count
            # a zero-crossing order's covering half as fresh exposure. Identical
            # to `current_gross + notional` for a pure open (|resulting| - |cur|
            # == qty), and never blocks an order that lowers gross.
            gross_after = current_gross + (abs(resulting) - abs(cur)) * mark_price
            if gross_after / account.equity > self.max_gross_exposure:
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


#: Conservative defaults for the pre-trade gateway. The only criterion for picking a value is
#: that it must **not misfire on a legitimate rebalance** -- a gate that blocks normal trading
#: gets widened or bypassed after its first misfire, which is the same as having no gate.
DEFAULT_PRICE_BAND_PCT = 0.20
#: Floor for the rate gate. It guards against runaway loops, not batch size: a full-universe
#: rebalance sends at most one order per symbol, so the real cap must be **derived from the
#: universe size** (see :func:`pretrade_gateway`). The `flow_risk_manager` docstring warned about
#: this long ago -- a hard-coded 500 would silently truncate a 500+ name small-cap rebalance.
MIN_ORDERS_PER_WINDOW = 500
#: Headroom per symbol when deriving the rate cap (order splits / retries / multiple mark times,
#: one order each).
ORDER_RATE_HEADROOM = 4


def pretrade_gateway(
    *,
    max_position_pct: float,
    max_gross_exposure: float,
    universe_size: int,
    price_band_pct: float | None = DEFAULT_PRICE_BAND_PCT,
    max_orders_per_window: int | None = None,
    max_symbol_position_pct: float | None = None,
    max_order_notional: float | None = None,
    max_intraday_drawdown_pct: float | None = None,
    symbol_blacklist: tuple[str, ...] = (),
) -> RiskManager:
    """Pre-trade gateway for one book -- the **single** construction point for every live/paper
    order path (qs-t435).

    Before this, three order paths each built `RiskManager(max_position_pct=...,
    max_gross_exposure=...)` themselves, silently leaving six of eight controls off, while
    `place_paper_orders` (whose docstring's first line calls itself a "NON-PROD SMA demo") set
    four via `flow_risk_manager`. So **the retired demo was better guarded than the book that
    was running**: protection was inversely proportional to the path's importance.

    The root cause is not "defaults not conservative enough" but that **the guard was
    optional**: a keyword argument the caller could omit, with the assertion "it was set"
    living only in prose elsewhere. This factory makes it structural -- the next order path
    either goes through here or states explicitly why it does not need a given gate.

    There is exactly one criterion for picking defaults: **do not misfire on a legitimate
    rebalance**.

    * ``price_band_pct`` -- applies only to orders carrying a ``limit_price``. MARKET orders
      are unaffected, so there is zero behaviour change for a book that rebalances at market
      today, and as soon as an execution policy starts placing LIMIT orders, an extra zero
      ("fat-finger") is blocked on the spot.
    * ``max_orders_per_window`` -- when ``None``, **derived from the universe size**
      (``max(MIN_ORDERS_PER_WINDOW, universe_size * ORDER_RATE_HEADROOM)``) rather than
      hard-coded. A hard-coded number would silently drop the tail of a large-universe
      rebalance -- a worse failure mode than no gate, because it is silent.
    * ``max_symbol_position_pct`` -- when ``None``, falls back to ``max_gross_exposure``: no
      single symbol may exceed the gross-exposure cap **the book itself declared**. Honestly,
      this is a **weak** gate (a single-symbol book sitting exactly at the cap still passes;
      the comparison is strictly greater-than). It stops "one name ate the whole book and
      then some", not portfolio concentration -- that is an investment-mandate decision that
      cannot be derived; write it explicitly in ``BookSpec`` for whichever book needs it.
    * ``max_order_notional`` / ``max_intraday_drawdown_pct`` -- stay ``None``. The former needs
      an absolute amount, and the latter **latches** to REDUCING until a manual resume; neither
      has a value that can be honestly derived from the book's shape, and inventing one would
      create the illusion of "a gate is set". Pass them explicitly when wanted.
    """
    rate = (
        max_orders_per_window
        if max_orders_per_window is not None
        else max(MIN_ORDERS_PER_WINDOW, universe_size * ORDER_RATE_HEADROOM)
    )
    return RiskManager(
        max_position_pct=max_position_pct,
        max_gross_exposure=max_gross_exposure,
        price_band_pct=price_band_pct,
        max_orders_per_window=rate,
        max_symbol_position_pct=(
            max_symbol_position_pct if max_symbol_position_pct is not None else max_gross_exposure
        ),
        max_order_notional=max_order_notional,
        max_intraday_drawdown_pct=max_intraday_drawdown_pct,
        symbol_blacklist=symbol_blacklist,
    )
