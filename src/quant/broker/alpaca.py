"""Alpaca broker adapter. Handles US equities + crypto via a single account.

Set ALPACA_API_KEY / ALPACA_API_SECRET / ALPACA_BASE_URL in .env.
Default base URL points at paper trading.
"""

from __future__ import annotations

from typing import cast

from quant.broker.base import BaseBroker
from quant.config import settings
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position

_ALPACA_STATUS_MAP: dict[str, OrderStatus] = {
    "accepted": OrderStatus.OPEN,
    "accepted_for_bidding": OrderStatus.OPEN,
    "calculated": OrderStatus.OPEN,
    "new": OrderStatus.OPEN,
    "partially_filled": OrderStatus.PARTIAL,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "done_for_day": OrderStatus.CANCELED,
    "expired": OrderStatus.CANCELED,
    "rejected": OrderStatus.REJECTED,
    "stopped": OrderStatus.CANCELED,
}


def _to_alpaca_symbol(symbol: Symbol) -> str:
    if symbol.market_full == "us.stock":
        return symbol.code
    if symbol.market_full == "crypto.spot":
        # Alpaca crypto uses 'BTC/USD' style, same as our SymbolCode
        return symbol.code
    raise ValueError(f"Alpaca does not support {symbol.market_full}")


class AlpacaBroker(BaseBroker):
    name = "alpaca"
    supported_markets = ("us.stock", "crypto.spot")

    def __init__(self) -> None:
        cfg = settings()
        if not cfg.alpaca_api_key:
            raise RuntimeError("ALPACA_API_KEY not set")
        from alpaca.trading.client import TradingClient

        paper = "paper" in cfg.alpaca_base_url
        self._client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_api_secret, paper=paper)

    def submit(self, order: Order) -> Order:
        from alpaca.trading.enums import OrderSide as AlpacaSide
        from alpaca.trading.enums import TimeInForce
        from alpaca.trading.models import Order as AlpacaOrder
        from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest

        side = AlpacaSide.BUY if order.side == OrderSide.BUY else AlpacaSide.SELL
        sym = _to_alpaca_symbol(order.symbol)
        tif = TimeInForce.DAY if order.symbol.market_full == "us.stock" else TimeInForce.GTC
        req: MarketOrderRequest | LimitOrderRequest
        if order.type == OrderType.MARKET:
            req = MarketOrderRequest(symbol=sym, qty=order.qty, side=side, time_in_force=tif)
        else:
            if order.limit_price is None:
                raise ValueError("limit_price required for LIMIT order")
            req = LimitOrderRequest(
                symbol=sym,
                qty=order.qty,
                side=side,
                time_in_force=tif,
                limit_price=order.limit_price,
            )
        # submit_order returns Order | RawData(dict); we always call with the
        # default raw_data=False, so it is an Order model.
        resp = cast(AlpacaOrder, self._client.submit_order(req))
        order.id = str(resp.id)
        raw_status = str(resp.status).split(".")[-1].lower()
        # A synchronous response is acknowledged, but terminal venue states must
        # remain terminal. Unknown non-terminal states conservatively stay OPEN.
        order.status = _ALPACA_STATUS_MAP.get(raw_status, OrderStatus.OPEN)
        order.filled_qty = float(resp.filled_qty or 0.0)
        order.avg_fill_price = float(resp.filled_avg_price) if resp.filled_avg_price else None
        return order

    def cancel(self, order_id: str) -> None:
        self._client.cancel_order_by_id(order_id)

    def positions(self) -> list[Position]:
        from alpaca.trading.models import Position as AlpacaPosition

        out: list[Position] = []
        # get_all_positions returns list[Position] | RawData(dict) with the
        # default raw_data=False, so it is a list of Position models.
        for p in cast("list[AlpacaPosition]", self._client.get_all_positions()):
            code = p.symbol
            # Heuristic: Alpaca crypto codes contain '/'
            if "/" in code:
                sym = Symbol(market="crypto", kind="spot", code=code)
            else:
                sym = Symbol(market="us", kind="stock", code=code)
            out.append(
                Position(
                    symbol=sym,
                    qty=float(p.qty),
                    avg_price=float(p.avg_entry_price),
                    market_price=float(p.current_price) if p.current_price else None,
                )
            )
        return out

    def account(self) -> Account:
        from alpaca.trading.models import TradeAccount

        a = cast(TradeAccount, self._client.get_account())
        # cash/equity are Optional[str] in the model but always present for a
        # funded account; preserve the original float() coercion semantics.
        return Account(
            cash=float(a.cash),  # type: ignore[arg-type]
            equity=float(a.equity),  # type: ignore[arg-type]
            currency=str(a.currency),
            positions=self.positions(),
        )
