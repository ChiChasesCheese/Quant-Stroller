"""Pre-trade risk checks. Keep it boring and obvious."""

from __future__ import annotations

from dataclasses import dataclass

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
    ) -> None:
        self.max_position_pct = max_position_pct
        self.max_gross_exposure = max_gross_exposure
        self.blacklist = set(symbol_blacklist)

    def check(self, order: Order, account: Account, mark_price: float) -> RiskCheck:
        if str(order.symbol) in self.blacklist:
            return RiskCheck(False, f"{order.symbol} is blacklisted")
        if account.equity <= 0:
            return RiskCheck(False, "non-positive equity")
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
        return RiskCheck(True)
