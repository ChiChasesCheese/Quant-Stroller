"""Minimal in-memory paper broker.

Market orders fill immediately at the supplied mark (± slippage). Limit orders enter
``SUBMITTED`` (in-flight) until :meth:`acknowledge` moves them to ``OPEN``; resting
OPEN limits fill on mark touch (or optional expire/chase) — no silent full-fill on
submit (qs-m7l / qs-8ps aligned vocabulary).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from quant.broker.base import BaseBroker
from quant.broker.order_state import ensure_mutable, transition
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position


class PaperBroker(BaseBroker):
    name = "paper"
    supported_markets = ("us.stock", "crypto.spot", "crypto.perp", "cn.stock", "onchain.eth")

    def __init__(
        self,
        initial_cash: float = 100_000.0,
        slippage_bps: float = 2.0,
        *,
        limit_expire_marks: int | None = None,
        chase_on_expire: bool = False,
        positions: list[Position] | None = None,
    ) -> None:
        self._cash = initial_cash
        self._positions: dict[str, Position] = {str(p.symbol): p for p in positions or []}
        self._orders: dict[str, Order] = {}
        # Seed marks from any restored positions' last-known price so account()/
        # equity is sane before the first set_mark of a resumed session (qs-1kr).
        self._marks: dict[str, float] = {
            key: p.market_price for key, p in self._positions.items() if p.market_price is not None
        }
        self.slippage = slippage_bps / 10_000
        self.limit_expire_marks = limit_expire_marks
        self.chase_on_expire = chase_on_expire
        self._resting_age: dict[str, int] = {}

    def charge_fee(self, symbol: Symbol, amount: float) -> None:
        """Debit a transaction cost (quote currency) not already in the fill price.

        Optional duck-typed hook (mirrors ``set_mark``): ``LiveEngine.tick`` calls
        this after every fill with the market's measured cost (qs-6b3) — real
        venue brokers (Alpaca/CCXT) omit it because the venue already nets fees
        into the account it reports."""
        del symbol  # single shared cash account; kept for a future per-symbol ledger
        self._cash -= amount

    def set_mark(self, symbol: Symbol, price: float) -> None:
        key = str(symbol)
        self._marks[key] = price
        if (pos := self._positions.get(key)) is not None:
            self._positions[key] = pos.model_copy(update={"market_price": price})
        self._process_resting(symbol, price)

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    def submit(self, order: Order) -> Order:
        if order.id is not None and order.id in self._orders:
            return self._orders[order.id]  # retry-safe: no double-submit of a registered order
        if order.type == OrderType.LIMIT:
            return self._submit_limit(order)
        return self._submit_market(order)

    def _submit_limit(self, order: Order) -> Order:
        if order.limit_price is None or order.limit_price <= 0:
            order.status = OrderStatus.REJECTED
            return order
        mark = self._marks.get(str(order.symbol))
        if mark is None:
            order.status = OrderStatus.REJECTED
            return order
        # TCA arrival mid = mark when the order hits the broker (qs-lop).
        order.arrival_price = mark
        order.id = uuid4().hex
        order.status = transition(OrderStatus.PENDING, OrderStatus.SUBMITTED)
        order.filled_qty = 0.0
        order.avg_fill_price = None
        order.created_at = datetime.now(tz=UTC)
        self._orders[order.id] = order
        return order

    def _submit_market(self, order: Order) -> Order:
        mark = self._marks.get(str(order.symbol))
        if mark is None:
            order.status = OrderStatus.REJECTED
            return order
        return self._fill_market(order, mark)

    def acknowledge(self, order_id: str) -> Order:
        order = self._require(order_id)
        if order.status in (OrderStatus.OPEN, OrderStatus.PARTIAL, OrderStatus.FILLED):
            return order  # idempotent re-ack: ack already applied (or overtaken by fill)
        order.status = transition(order.status, OrderStatus.OPEN)
        mark = self._marks.get(str(order.symbol))
        if mark is not None and self._limit_is_marketable(order, mark):
            return self._fill_at(order, float(order.limit_price or mark))
        self._resting_age[order_id] = 0
        return order

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        order = self._require(order_id)
        ensure_mutable(order.status, action="modify")
        if qty is not None:
            order.qty = qty
        if limit_price is not None:
            order.limit_price = limit_price
        return order

    def cancel(self, order_id: str) -> None:
        order = self._require(order_id)
        ensure_mutable(order.status, action="cancel")
        order.status = transition(order.status, OrderStatus.CANCELED)
        self._resting_age.pop(order_id, None)

    def _process_resting(self, symbol: Symbol, mark: float) -> None:
        key = str(symbol)
        for oid, order in list(self._orders.items()):
            if str(order.symbol) != key or order.status != OrderStatus.OPEN:
                continue
            if self._limit_is_marketable(order, mark):
                self._fill_at(order, float(order.limit_price or mark))
                self._resting_age.pop(oid, None)
                continue
            age = self._resting_age.get(oid, 0) + 1
            self._resting_age[oid] = age
            if self.limit_expire_marks is not None and age >= self.limit_expire_marks:
                if self.chase_on_expire:
                    self._fill_market(order, mark)
                else:
                    order.status = transition(order.status, OrderStatus.CANCELED)
                self._resting_age.pop(oid, None)

    @staticmethod
    def _limit_is_marketable(order: Order, mark: float) -> bool:
        px = order.limit_price
        if px is None:
            return False
        if order.side == OrderSide.BUY:
            return mark <= px
        return mark >= px

    def _fill_market(self, order: Order, mark: float) -> Order:
        # Arrival mid = mark when the order hits the broker (paper is instantaneous;
        # live brokers may see a different mid). Decision is stamped upstream by
        # LiveEngine. Guarded so an expire-chase keeps the submit-time arrival.
        if order.arrival_price is None:
            order.arrival_price = mark
        slip = mark * self.slippage * (1 if order.side == OrderSide.BUY else -1)
        return self._fill_at(order, mark + slip)

    def _fill_at(self, order: Order, fill: float) -> Order:
        notional = fill * order.qty
        if order.side == OrderSide.BUY:
            if notional > self._cash:
                order.status = OrderStatus.REJECTED
                return order
            self._cash -= notional
            self._upsert_position(order.symbol, order.qty, fill)
        else:
            self._cash += notional
            self._upsert_position(order.symbol, -order.qty, fill)

        if order.id is None:
            order.id = uuid4().hex
        order.status = transition(order.status, OrderStatus.FILLED)
        order.filled_qty = order.qty
        order.avg_fill_price = fill
        order.created_at = order.created_at or datetime.now(tz=UTC)
        self._orders[order.id] = order
        self._resting_age.pop(order.id, None)
        return order

    def _require(self, order_id: str) -> Order:
        order = self._orders.get(order_id)
        if order is None:
            raise LookupError(f"unknown order_id={order_id}")
        return order

    def _upsert_position(self, symbol: Symbol, qty_delta: float, fill_price: float) -> None:
        key = str(symbol)
        mark = self._marks.get(key, fill_price)
        existing = self._positions.get(key)
        if existing is None:
            if qty_delta == 0:
                return
            self._positions[key] = Position(
                symbol=symbol, qty=qty_delta, avg_price=fill_price, market_price=mark
            )
            return
        new_qty = existing.qty + qty_delta
        if abs(new_qty) < 1e-12:
            self._positions.pop(key, None)
            return
        if existing.qty * qty_delta < 0:
            avg = existing.avg_price  # shrinking
        else:
            avg = (existing.avg_price * existing.qty + fill_price * qty_delta) / new_qty
        self._positions[key] = Position(
            symbol=symbol, qty=new_qty, avg_price=avg, market_price=mark
        )

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def account(self) -> Account:
        equity = self._cash + sum((p.market_value or 0.0) for p in self._positions.values())
        return Account(cash=self._cash, equity=equity, positions=self.positions())
