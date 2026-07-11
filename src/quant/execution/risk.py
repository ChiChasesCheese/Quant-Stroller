"""Pre-trade risk checks. Keep it boring and obvious."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

from quant.core.types import Account, Order, OrderSide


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
    ) -> None:
        self.max_position_pct = max_position_pct
        self.max_gross_exposure = max_gross_exposure
        self.blacklist = set(symbol_blacklist)
        self.price_band_pct = price_band_pct
        self.max_orders_per_window = max_orders_per_window
        self.rate_window_sec = rate_window_sec
        self.max_symbol_position_pct = max_symbol_position_pct
        self._approved_at: deque[datetime] = deque()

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
        if account.equity <= 0:
            return RiskCheck(False, "non-positive equity")
        if mark_price <= 0:
            # A zero/garbage mark would zero out every notional check below,
            # silently waving any order size through.
            return RiskCheck(False, f"non-positive mark price {mark_price}")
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
        if order.side == OrderSide.BUY:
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
