"""CCXT-based crypto broker adapter. Supports 150+ exchanges via a single API."""

from __future__ import annotations

from typing import Any

from quant.broker.base import BaseBroker, venue_client_id
from quant.broker.order_state import advance
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position

_CCXT_TERMINAL_STATUS: dict[str, OrderStatus] = {
    "canceled": OrderStatus.CANCELED,
    "cancelled": OrderStatus.CANCELED,
    "expired": OrderStatus.EXPIRED,
    "rejected": OrderStatus.REJECTED,
}


def _status_from_ccxt(raw_status: str, *, filled: float, qty: float) -> OrderStatus:
    """Shared by :meth:`CCXTBroker.submit` and :meth:`CCXTBroker.open_orders` so a
    venue status string is never interpreted two different ways on the two read
    paths (mirrors ``AlpacaBroker._to_order`` sharing ``_ALPACA_STATUS_MAP``)."""
    if raw_status in _CCXT_TERMINAL_STATUS:
        return _CCXT_TERMINAL_STATUS[raw_status]
    if raw_status == "closed" or (filled >= qty and qty > 0):
        return OrderStatus.FILLED
    if filled > 0:
        return OrderStatus.PARTIAL
    return OrderStatus.OPEN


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
            # Same proxy trap as CCXTSource -- see the comment there. An order path that dies
            # behind a proxy while the data path works is worse than either failing alone.
            "requests_trust_env": True,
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
        if (cid := venue_client_id(order)) is not None:
            params["clientOrderId"] = cid  # qs-rnyt: ccxt unified; okx maps it to clOrdId
        resp = self._ex.create_order(code, otype, side, qty, price, params)
        order.id = str(resp.get("id"))
        # Sync venue response = ack; never leave the local book in SUBMITTED (in-flight).
        filled = float(resp.get("filled") or 0.0)
        order.filled_qty = filled
        avg = resp.get("average")
        order.avg_fill_price = float(avg) if avg else None
        raw_status = str(resp.get("status") or "").lower()
        # ``_status_from_ccxt`` says what the venue MEANS; ``advance`` says whether the
        # lifecycle can get there from here (qs-p6sx). Same standing as the identical
        # call in ``AlpacaBroker.submit`` — defense-in-depth, not a live gate: orders
        # reach submit() freshly built (PENDING) and the map's whole range is reachable
        # from PENDING, so this is an identity today. See that call site for why it is
        # wired regardless.
        order.status = advance(
            order.status, _status_from_ccxt(raw_status, filled=filled, qty=order.qty)
        )
        return order

    def cancel(self, order_id: str) -> None:
        self._ex.cancel_order(order_id)

    def open_orders(self) -> list[Order]:
        """Venue-side resting orders (qs-nl2f), for boot-reconcile and the aggregate
        kill sweep (:meth:`~quant.execution.router.BrokerRouter.cancel_all`).

        ccxt's unified ``fetch_open_orders()`` already filters to non-terminal orders
        venue-side, so every row it returns is, by construction, cancellable — unlike
        Alpaca's adapter this needs no explicit status filter param. Kind is hardcoded
        to ``spot`` on the return :class:`Symbol`, same simplification as
        :meth:`positions` — this venue's spot/perp split is not yet round-tripped from
        a raw ccxt response (tracked, not solved, in this ticket)."""
        raw = self._ex.fetch_open_orders()
        out: list[Order] = []
        for o in raw:
            code = str(o.get("symbol") or "")
            side = OrderSide.BUY if str(o.get("side") or "").lower() == "buy" else OrderSide.SELL
            otype = (
                OrderType.LIMIT if str(o.get("type") or "").lower() == "limit" else OrderType.MARKET
            )
            qty = float(o.get("amount") or 0.0)
            filled = float(o.get("filled") or 0.0)
            avg = o.get("average")
            price = o.get("price")
            raw_status = str(o.get("status") or "").lower()
            oid = str(o.get("id"))
            out.append(
                Order(
                    id=oid,
                    client_id=str(o.get("clientOrderId") or oid),
                    symbol=Symbol(market="crypto", kind="spot", code=code),
                    side=side,
                    type=otype,
                    qty=qty,
                    limit_price=float(price) if price else None,
                    status=_status_from_ccxt(raw_status, filled=filled, qty=qty),
                    filled_qty=filled,
                    avg_fill_price=float(avg) if avg else None,
                )
            )
        return out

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
