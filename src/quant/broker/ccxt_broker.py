"""CCXT-based crypto broker adapter. Supports 150+ exchanges via a single API."""

from __future__ import annotations

from typing import Any

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position

_CCXT_TERMINAL_STATUS: dict[str, OrderStatus] = {
    "canceled": OrderStatus.CANCELED,
    "cancelled": OrderStatus.CANCELED,
    "expired": OrderStatus.CANCELED,
    "rejected": OrderStatus.REJECTED,
}


class CCXTBroker(BaseBroker):
    name = "ccxt"
    supported_markets = ("crypto.spot", "crypto.perp")

    def __init__(
        self,
        exchange: str,
        api_key: str,
        api_secret: str,
        passphrase: str | None = None,
        sandbox: bool = True,
    ) -> None:
        import ccxt

        klass = getattr(ccxt, exchange)
        params: dict[str, object] = {
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
        }
        if passphrase:
            params["password"] = passphrase
        self._ex = klass(params)
        if sandbox and hasattr(self._ex, "set_sandbox_mode"):
            self._ex.set_sandbox_mode(True)
        self.exchange = exchange

    def market_info(self, code: str) -> dict[str, Any]:
        """Return the ccxt unified market dict (precision + limits) for ``code``.

        Loads markets once when empty. Tests inject a pre-populated ``markets``
        map on the mock exchange so this stays hermetic (no network).
        """
        markets = getattr(self._ex, "markets", None) or {}
        if not markets:
            self._ex.load_markets()
        return self._ex.market(code)  # type: ignore[no-any-return]

    def submit(self, order: Order) -> Order:
        code = order.symbol.code
        side = "buy" if order.side == OrderSide.BUY else "sell"
        otype = "market" if order.type == OrderType.MARKET else "limit"

        # Round to venue precision *before* create_order so sandbox/live do not
        # 400 on amount/price tick size (freqtrade Exchange B4 / Wave2.4).
        qty = float(self._ex.amount_to_precision(code, order.qty))
        price: float | None = None
        if order.type == OrderType.LIMIT:
            if order.limit_price is None:
                raise ValueError("limit_price required for LIMIT order")
            price = float(self._ex.price_to_precision(code, order.limit_price))

        info = self.market_info(code)
        limits = info.get("limits") or {}
        min_amount = (limits.get("amount") or {}).get("min")
        if min_amount is not None and qty < float(min_amount):
            raise ValueError(f"{code} qty {qty} below exchange min amount {min_amount}")

        min_cost = (limits.get("cost") or {}).get("min")
        if min_cost is not None:
            ref = price
            if ref is None:
                tkr = self._ex.fetch_ticker(code)
                last = tkr.get("last") if isinstance(tkr, dict) else None
                if last is None:
                    raise ValueError(f"{code}: cannot check min cost without a reference price")
                ref = float(last)
            notional = qty * ref
            if notional < float(min_cost):
                raise ValueError(f"{code} notional {notional} below exchange min cost {min_cost}")

        order.qty = qty
        if price is not None:
            order.limit_price = price

        params: dict[str, object] = {}
        if order.post_only:
            params["postOnly"] = True  # ccxt unified; venue rejects if it would take
        resp = self._ex.create_order(code, otype, side, qty, price, params)
        order.id = str(resp.get("id"))
        # Sync venue response = ack; never leave the local book in SUBMITTED (in-flight).
        filled = float(resp.get("filled") or 0.0)
        order.filled_qty = filled
        avg = resp.get("average")
        order.avg_fill_price = float(avg) if avg else None
        raw_status = str(resp.get("status") or "").lower()
        if raw_status in _CCXT_TERMINAL_STATUS:
            order.status = _CCXT_TERMINAL_STATUS[raw_status]
        elif raw_status == "closed" or (filled >= order.qty and order.qty > 0):
            order.status = OrderStatus.FILLED
        elif filled > 0:
            order.status = OrderStatus.PARTIAL
        else:
            order.status = OrderStatus.OPEN
        return order

    def cancel(self, order_id: str) -> None:
        self._ex.cancel_order(order_id)

    def positions(self) -> list[Position]:
        bal = self._ex.fetch_balance()
        total = bal.get("total", {})
        out: list[Position] = []
        for asset, qty in total.items():
            if qty and qty > 0 and asset not in {"USDT", "USDC", "USD", "BUSD"}:
                pair = f"{asset}/USDT"
                sym = Symbol(market="crypto", kind="spot", code=pair)
                try:
                    tkr = self._ex.fetch_ticker(pair)
                    mp = float(tkr["last"]) if tkr.get("last") else None
                except Exception:
                    mp = None
                out.append(
                    Position(symbol=sym, qty=float(qty), avg_price=mp or 0.0, market_price=mp)
                )
        return out

    def account(self) -> Account:
        bal = self._ex.fetch_balance()
        total = bal.get("total", {})
        cash = float(total.get("USDT") or total.get("USD") or total.get("USDC") or 0.0)
        positions = self.positions()
        equity = cash + sum((p.market_value or 0.0) for p in positions)
        return Account(cash=cash, equity=equity, positions=positions)
