"""Alpaca broker adapter. Handles US equities + crypto via a single account.

Set ALPACA_API_KEY / ALPACA_API_SECRET / ALPACA_BASE_URL in .env.
Default base URL points at paper trading.
"""

from __future__ import annotations

from typing import cast

from quant.broker.base import BaseBroker, venue_client_id
from quant.broker.order_state import advance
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
    "expired": OrderStatus.EXPIRED,
    "rejected": OrderStatus.REJECTED,
    "stopped": OrderStatus.CANCELED,
}


def _from_alpaca_symbol(code: str) -> Symbol:
    """Venue code -> :class:`Symbol`. Heuristic: Alpaca crypto codes contain '/'."""
    if "/" in code:
        return Symbol(market="crypto", kind="spot", code=code)
    return Symbol(market="us", kind="stock", code=code)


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
        cid = venue_client_id(order)  # qs-rnyt: the venue can look the order up by our id
        req: MarketOrderRequest | LimitOrderRequest
        if order.type == OrderType.MARKET:
            req = MarketOrderRequest(
                symbol=sym,
                qty=order.qty,
                side=side,
                time_in_force=tif,
                client_order_id=cid,
            )
        else:
            if order.limit_price is None:
                raise ValueError("limit_price required for LIMIT order")
            req = LimitOrderRequest(
                symbol=sym,
                qty=order.qty,
                side=side,
                time_in_force=tif,
                limit_price=order.limit_price,
                client_order_id=cid,
            )
        # submit_order returns Order | RawData(dict); we always call with the
        # default raw_data=False, so it is an Order model.
        resp = cast(AlpacaOrder, self._client.submit_order(req))
        order.id = str(resp.id)
        raw_status = str(resp.status).split(".")[-1].lower()
        # A synchronous response is acknowledged, but terminal venue states must
        # remain terminal. Unknown non-terminal states conservatively stay OPEN.
        # The map says what the venue MEANS; ``advance`` says whether the lifecycle can
        # get there from here (qs-p6sx). NB this is defense-in-depth, not a live gate:
        # every order reaching submit() today is freshly built (PENDING), and the whole
        # range of the map is reachable from PENDING, so ``advance`` is currently an
        # identity here. It is wired anyway because the real defense lives in TradeDB,
        # and the day an order arrives carrying prior state (a reconcile/poll loop
        # re-submitting a recovered order) this call is already correct rather than
        # something someone has to remember. Swallow-not-raise for the same reason:
        # out-of-order venue messages must not take the process down mid-submit.
        order.status = advance(order.status, _ALPACA_STATUS_MAP.get(raw_status, OrderStatus.OPEN))
        order.filled_qty = float(resp.filled_qty or 0.0)
        order.avg_fill_price = float(resp.filled_avg_price) if resp.filled_avg_price else None
        return order

    def cancel(self, order_id: str) -> None:
        self._client.cancel_order_by_id(order_id)

    def _to_order(self, raw: object) -> Order:
        """One venue order -> our :class:`Order`, sharing ``_ALPACA_STATUS_MAP`` with ``submit``
        so a status is never interpreted two different ways on the two read paths."""
        raw_status = str(getattr(raw, "status", "")).split(".")[-1].lower()
        side_raw = str(getattr(getattr(raw, "side", ""), "value", getattr(raw, "side", ""))).lower()
        limit = getattr(raw, "limit_price", None)
        filled_avg = getattr(raw, "filled_avg_price", None)
        oid = str(getattr(raw, "id", ""))
        return Order(
            id=oid,
            client_id=str(getattr(raw, "client_order_id", None) or oid),
            symbol=_from_alpaca_symbol(str(getattr(raw, "symbol", ""))),
            side=OrderSide.SELL if side_raw.endswith("sell") else OrderSide.BUY,
            type=OrderType.LIMIT if limit is not None else OrderType.MARKET,
            qty=float(getattr(raw, "qty", 0.0) or 0.0),
            limit_price=float(limit) if limit is not None else None,
            status=_ALPACA_STATUS_MAP.get(raw_status, OrderStatus.OPEN),
            filled_qty=float(getattr(raw, "filled_qty", 0.0) or 0.0),
            avg_fill_price=float(filled_avg) if filled_avg is not None else None,
        )

    def acknowledge(self, order_id: str) -> Order:
        """Poll the venue for an order's CURRENT state.

        A live loop cannot close without this: a resting order fills on the venue's clock,
        not ours. This stayed unimplemented (inheriting the base ``NotImplementedError``)
        until a probe against the real paper account hit it -- no hermetic test could have
        found it, because nothing local ever asked the venue anything."""
        return self._to_order(self._client.get_order_by_id(order_id))

    def open_orders(self) -> list[Order]:
        """Venue-side resting / in-flight orders, for boot-reconcile (qs-lve.3).

        Must ASK the venue with the OPEN query status. A probe order submitted pre-market
        sat at venue status ``accepted`` while this returned the inherited empty default --
        live and invisible. Boot-reconcile diffs this set against the local TradeDB before
        the first tick, so an order the venue holds but we cannot see is exactly how a live
        engine double-submits. Alpaca's ``QueryOrderStatus.OPEN`` covers new / accepted /
        partially_filled, which is why the set is queried rather than filtered locally."""
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        raw = self._client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN))
        return [self._to_order(o) for o in cast("list[object]", raw)]

    def positions(self) -> list[Position]:
        from alpaca.trading.models import Position as AlpacaPosition

        out: list[Position] = []
        # get_all_positions returns list[Position] | RawData(dict) with the
        # default raw_data=False, so it is a list of Position models.
        for p in cast(list[AlpacaPosition], self._client.get_all_positions()):
            out.append(
                Position(
                    symbol=_from_alpaca_symbol(p.symbol),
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
