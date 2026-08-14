"""Minimal in-memory paper broker.

Market orders fill immediately at the supplied mark (± slippage). Limit orders enter
``SUBMITTED`` (in-flight) until :meth:`acknowledge` moves them to ``OPEN``; resting
OPEN limits fill on mark touch (or optional expire/chase) — no silent full-fill on
submit (qs-m7l / qs-8ps aligned vocabulary).

**post-only reject-on-cross** (qs-yjt6): a ``post_only=True`` LIMIT order that would
take liquidity at submission (its limit already crosses the current mark) is
REJECTED outright — mirroring real venues, which never let a maker-only order rest
*and* never silently fill it. This is checked once, synchronously, at ``submit()``;
an order priced away from the market rests normally and may still be filled later
(as an ordinary maker touch-fill) once the market moves to it.

**queue-position approximation** (qs-yjt6, ``queue_ahead_multiple``): PaperBroker has
no L2/L3 order book, so it cannot know a real queue position. Instead it uses a
simple, explicitly-approximate proxy: a freshly-resting order is assumed to have
``queue_ahead_multiple * order.qty`` worth of same-price volume ahead of it (default
0.0 = disabled, exactly the legacy immediate touch-fill). That queue is drained by
the ``volume`` optionally passed to :meth:`set_mark` on ticks where the mark touches
the order's limit; the order only fills once the queue reaches zero. This makes
maker fill *not* a constant 100% — it is now a function of how much competing volume
trades through the price before expiry (and, with ``chase_on_expire``, converts to a
taker fill instead). Explicit non-goals: no partial fills as the queue drains (all-
or-nothing once queue hits zero), no adverse-selection/toxicity model, no per-price-
level book depth — this is a queue-ahead-volume heuristic, not a book simulator. A
caller that enables the model but never supplies ``volume`` gets the pessimistic
(never-drains) side of the assumption rather than an optimistic default.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from quant.broker.base import BaseBroker
from quant.broker.order_state import TERMINAL, ensure_mutable, transition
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
        queue_ahead_multiple: float = 0.0,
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
        self.queue_ahead_multiple = queue_ahead_multiple
        self._resting_age: dict[str, int] = {}
        # order_id -> remaining same-price queue-ahead qty (qs-yjt6 approximation).
        self._queue_ahead: dict[str, float] = {}

    def charge_fee(self, symbol: Symbol, amount: float) -> None:
        """Debit a transaction cost (quote currency) not already in the fill price.

        Optional duck-typed hook (mirrors ``set_mark``): ``LiveEngine.tick`` calls
        this after every fill with the market's measured cost (qs-6b3) — real
        venue brokers (Alpaca/CCXT) omit it because the venue already nets fees
        into the account it reports."""
        del symbol  # single shared cash account; kept for a future per-symbol ledger
        self._cash -= amount

    def set_mark(self, symbol: Symbol, price: float, volume: float = 0.0) -> None:
        """Push a new mark (and, optionally, the volume traded at/around it).

        ``volume`` (qs-yjt6) feeds the queue-position approximation: on a tick
        where the mark touches a resting order's limit, it is subtracted from
        that order's remaining queue-ahead qty. Omitted (default 0.0) — the
        legacy immediate touch-fill behavior is unaffected unless the broker was
        also constructed with ``queue_ahead_multiple > 0``.
        """
        key = str(symbol)
        self._marks[key] = price
        if (pos := self._positions.get(key)) is not None:
            self._positions[key] = pos.model_copy(update={"market_price": price})
        self._process_resting(symbol, price, volume)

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
        if order.post_only and self._crosses_market(order, mark):
            # Reject-on-cross (qs-yjt6): a maker-only order that would take
            # liquidity right now is refused synchronously at submit — never
            # rested and never silently filled, matching real venue semantics.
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
        if self.queue_ahead_multiple > 0.0:
            self._queue_ahead[order_id] = self.queue_ahead_multiple * order.qty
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
        self._queue_ahead.pop(order_id, None)

    def open_orders(self) -> list[Order]:
        """Every non-terminal order this venue is holding — resting AND in-flight.

        This is the ``BaseBroker.open_orders`` contract as its own docstring states it
        ("resting / in-flight orders — the set startup boot-reconcile diffs against the
        local TradeDB"), and it is what ``CCXTBroker`` returns (ccxt's
        ``fetch_open_orders`` is already non-terminal) and what ``TradeDB.open_orders``
        means by open. Until qs-e1nu.8 this method returned ``OPEN`` only, and that
        asymmetry manufactured drift: a LIMIT order sits in ``SUBMITTED`` here until
        :meth:`acknowledge`, local journalled it as in-flight, and boot-reconcile read
        "local has an order the venue does not" — a false HALT every tick, for an order
        the venue is demonstrably holding (it is in this very dict).

        The excluded-``SUBMITTED`` rule was reasoned from :func:`~quant.broker.
        order_state.MUTABLE`'s in-flight barrier — an unacked order cannot be cancelled.
        True, but that is a fact about *cancellability*, not about what the venue holds,
        and ``BrokerRouter.cancel_all`` is the caller that cares: it now sees the in-flight
        order and reports ``InFlightBarrierError`` against it, which is strictly better
        information than a kill sweep that silently could not see it at all.

        Since this broker is a plain in-memory dict, a *fresh* ``PaperBroker`` built in a
        new process (e.g. the ``quant kill`` CLI) starts empty — there is nothing to
        discover across a process boundary, unlike a real venue whose order book lives on
        the venue's servers.
        """
        return [o for o in self._orders.values() if o.status not in TERMINAL]

    def _process_resting(self, symbol: Symbol, mark: float, volume: float = 0.0) -> None:
        key = str(symbol)
        for oid, order in list(self._orders.items()):
            if str(order.symbol) != key or order.status != OrderStatus.OPEN:
                continue
            fillable = False
            if self._limit_is_marketable(order, mark):
                queue = self._queue_ahead.get(oid, 0.0)
                if queue > 0.0:
                    # Queue-ahead approximation (qs-yjt6): touching the price is
                    # necessary but not sufficient — consume the queue by the
                    # volume traded at this mark; fill only once it clears.
                    remaining = max(0.0, queue - volume)
                    self._queue_ahead[oid] = remaining
                    fillable = remaining <= 0.0
                else:
                    fillable = True
            if fillable:
                self._fill_at(order, float(order.limit_price or mark))
                self._resting_age.pop(oid, None)
                self._queue_ahead.pop(oid, None)
                continue
            age = self._resting_age.get(oid, 0) + 1
            self._resting_age[oid] = age
            if self.limit_expire_marks is not None and age >= self.limit_expire_marks:
                if self.chase_on_expire:
                    self._fill_market(order, mark)
                else:
                    order.status = transition(order.status, OrderStatus.EXPIRED)
                self._resting_age.pop(oid, None)
                self._queue_ahead.pop(oid, None)

    @staticmethod
    def _limit_is_marketable(order: Order, mark: float) -> bool:
        """Inclusive touch test: has the market reached this limit's price at all?

        Used for resting-order fills (a limit resting at exactly the mark has
        been *touched*, so a already-queued order may now be at the front)."""
        px = order.limit_price
        if px is None:
            return False
        if order.side == OrderSide.BUY:
            return mark <= px
        return mark >= px

    @staticmethod
    def _crosses_market(order: Order, mark: float) -> bool:
        """Strict cross test: would this order take liquidity right now?

        Distinct from :meth:`_limit_is_marketable`'s inclusive touch test — a
        post-only order priced exactly AT the current mark is joining the touch
        (legitimate passive rest, not a cross); one priced *through* it would
        take liquidity immediately and is what reject-on-cross (qs-yjt6) guards
        against. PaperBroker has no bid/ask, only a single ``mark``, so this is
        an approximation of "through the touch" using strict inequality."""
        px = order.limit_price
        if px is None:
            return False
        if order.side == OrderSide.BUY:
            return mark < px
        return mark > px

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
            # Opposite signs alone do NOT mean "shrinking" (qs-7hjy). An opposite-sign
            # fill either *reduces* the existing leg or *flips past flat*, and the two
            # carry different cost bases — so the discriminant is magnitude, not sign.
            #
            # Reversal: the old leg is fully closed and a brand-new leg opens at this
            # fill, so the new position's cost IS the fill. Carrying the old average
            # forward would hand it a price this venue never quoted for it.
            # Reduction: the surviving leg's cost basis is untouched by closing part
            # of it, so the old average stands.
            #
            # This is the rule the resident keeper already applies (its "flipped past
            # flat" branch — quant.execution.positions.PositionState.apply), which is
            # why a reversal through paper used to reconcile against it as a price
            # break. `abs(qty_delta) == abs(existing.qty)` cannot reach here: it means
            # `new_qty == 0.0` exactly, popped as flat above.
            reverses = abs(qty_delta) > abs(existing.qty)
            avg = fill_price if reverses else existing.avg_price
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
