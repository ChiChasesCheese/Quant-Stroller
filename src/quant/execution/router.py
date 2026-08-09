"""Route orders to the appropriate broker based on symbol.market_full."""

from __future__ import annotations

from dataclasses import dataclass, field

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderStatus, Position
from quant.execution.trade_db import TradeDB


class MixedCurrencyAccountError(RuntimeError):
    """:meth:`BrokerRouter.account` was asked to sum venues quoting different currencies.

    Not a "should not happen" — a router with a JPY venue and a USD venue is a perfectly
    constructible object. What cannot exist is a single ``equity`` number for it without
    an FX rate, which this seam has no honest way to obtain (qs-e1nu.8).
    """


@dataclass(frozen=True)
class BrokerActionResult:
    """Per-broker outcome of a :meth:`BrokerRouter.cancel_all` /
    :meth:`~BrokerRouter.flatten_all` sweep (qs-nl2f).

    The sweep is a **python-level loop over every configured broker, not an atomic
    cross-venue transaction**: one broker raising (network down, key revoked) never
    stops the others — this is best-effort, and every per-order failure is reported
    here rather than raised. ``error`` is set only when the broker-level *discovery*
    call itself failed (its ``open_orders()``/``account()`` raised), in which case
    ``attempted`` is 0 and no individual order could even be tried.
    """

    broker: str
    attempted: int
    succeeded: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and not self.failed


@dataclass(frozen=True)
class FlattenSweepResult:
    """:meth:`BrokerRouter.flatten_all` always cancels resting orders first — an
    unfilled limit could otherwise fight the flatten fill — so it reports both legs."""

    cancel: list[BrokerActionResult]
    flatten: list[BrokerActionResult]

    @property
    def ok(self) -> bool:
        return all(r.ok for r in (*self.cancel, *self.flatten))


class BrokerRouter:
    def __init__(self, brokers: list[BaseBroker]) -> None:
        if not brokers:
            raise ValueError("At least one broker required")
        self._brokers = brokers
        self._order_broker: dict[str, BaseBroker] = {}

    @property
    def brokers(self) -> tuple[BaseBroker, ...]:
        """Read-only view of the configured venues, in routing order.

        Exists so a cross-venue sweep (``boot_reconcile.reconcile_boot_router``) can ask
        every broker for its truth without reaching into ``_brokers``. A tuple, not the
        live list: callers enumerate venues, they do not reconfigure the router.
        """
        return tuple(self._brokers)

    def for_symbol(self, symbol: Symbol) -> BaseBroker:
        for b in self._brokers:
            if b.supports(symbol):
                return b
        raise LookupError(f"No broker supports {symbol.market_full}")

    def submit(self, order: Order) -> Order:
        broker = self.for_symbol(order.symbol)
        result = broker.submit(order)
        if result.id is not None:
            self._order_broker[result.id] = broker
        return result

    def cancel(self, order_id: str) -> None:
        self._broker_for(order_id).cancel(order_id)

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        return self._broker_for(order_id).modify(order_id, qty=qty, limit_price=limit_price)

    def acknowledge(self, order_id: str) -> Order:
        return self._broker_for(order_id).acknowledge(order_id)

    def _broker_for(self, order_id: str) -> BaseBroker:
        broker = self._order_broker.get(order_id)
        if broker is None:
            raise LookupError(f"unknown order_id={order_id}")
        return broker

    def positions(self) -> list[Position]:
        out: list[Position] = []
        for b in self._brokers:
            out.extend(b.positions())
        return out

    def account(self) -> Account:
        """One account across every configured venue — **same denomination only**.

        Aggregation across brokers is a plain sum, which is only a number when every
        venue quotes the same currency. Before qs-e1nu.8 this loop added a JPY equity to
        a USD one and let the LAST broker's ``currency`` label the total: a book with a
        JPY venue reported an equity that was neither USD nor JPY, and the two things that
        read it — ``LiveEngine.tick`` (target notional per symbol) and ``RiskManager``
        (exposure as a % of equity) — sized every order off it.

        Mixed currencies raise rather than convert: converting needs an FX rate, an FX
        rate needs a source and an as-of, and inventing one inside a broker router would
        put an unaudited price in the sizing path. A caller that genuinely runs venues in
        different currencies should hold one router per denomination (or supply a
        conversion layer above this seam) — an explicit refusal names that choice instead
        of hiding it in a number.
        """
        eq = 0.0
        cash = 0.0
        positions: list[Position] = []
        currencies: dict[str, str] = {}
        for b in self._brokers:
            a = b.account()
            currencies.setdefault(a.currency, b.name)
            eq += a.equity
            cash += a.cash
            positions.extend(a.positions)
        if len(currencies) > 1:
            pairs = ", ".join(f"{name}→{ccy}" for ccy, name in sorted(currencies.items()))
            raise MixedCurrencyAccountError(
                f"BrokerRouter.account() cannot sum accounts in different currencies ({pairs}) — "
                f"there is no FX rate in this seam, and a silent sum would size every order off "
                f"a number that is in no currency at all"
            )
        ccy = next(iter(currencies), "USD")
        return Account(cash=cash, equity=eq, currency=ccy, positions=positions)

    # -- kill switch: aggregate cancel/flatten (qs-nl2f) -------------------------

    def cancel_all(self) -> list[BrokerActionResult]:
        """Best-effort cancel of every open order on every configured broker.

        Deliberately does **not** consult ``_order_broker``: a kill often runs after
        a crash/restart or in a brand-new process (the ``quant kill`` CLI) that never
        saw the original submits, so that in-memory map is empty or stale. Instead it
        queries each broker's own :meth:`~quant.broker.base.BaseBroker.open_orders`
        — the same venue-truth source ``boot_reconcile`` uses — and cancels whatever
        comes back. This is a loop over ``self._brokers``, **not an atomic cross-venue
        transaction**: see :class:`BrokerActionResult` for the best-effort contract.
        """
        results: list[BrokerActionResult] = []
        for broker in self._brokers:
            try:
                orders = broker.open_orders()
            except Exception as exc:
                results.append(BrokerActionResult(broker=broker.name, attempted=0, error=str(exc)))
                continue
            succeeded: list[str] = []
            failed: list[tuple[str, str]] = []
            for order in orders:
                if order.id is None:
                    failed.append((order.client_id, "order has no venue id — cannot cancel"))
                    continue
                try:
                    broker.cancel(order.id)
                    succeeded.append(order.id)
                    self._order_broker.pop(order.id, None)
                except Exception as exc:
                    failed.append((order.id, str(exc)))
            results.append(
                BrokerActionResult(
                    broker=broker.name, attempted=len(orders), succeeded=succeeded, failed=failed
                )
            )
        return results

    def flatten_all(
        self, *, client_prefix: str = "kill-flatten", trade_db: TradeDB | None = None
    ) -> FlattenSweepResult:
        """Best-effort flatten (close every position) on every configured broker.

        Runs :meth:`cancel_all` first — a resting limit could otherwise fight the
        flatten fill — then, per broker, builds reduce-only MARKET orders from
        :meth:`quant.execution.risk.RiskManager.flatten_orders` (its first production
        call site: qs-lve.4 shipped it as a pure generator with zero callers) and
        submits them **directly against that broker** (``broker.submit``, not
        ``BrokerRouter.submit``/``for_symbol``-based routing) — this matters because
        two brokers in the same router can both nominally support a market (e.g. two
        paper venues), and routing-by-symbol could hand the closing order to a broker
        that never held the position. The closing orders bypass
        ``RiskManager.check`` / ``LiveEngine`` entirely and are submitted straight to
        the venue: kill-switch exits must never be blocked by the same
        exposure/rate/drawdown gates a kill is invoked to escape (REDUCING and HALTED
        both leave the exit door open — see qs-cyre / PR #591). Not an atomic
        cross-venue transaction — see :class:`BrokerActionResult`.

        ``trade_db`` (qs-offm, optional): when given, every order that actually
        reached the venue (submit didn't raise) is journaled with ``book="kill"`` —
        an explicit, queryable marker that this fill came from the kill switch, not
        a book's normal rebalance path. ``None`` (default) keeps the pre-qs-offm
        behavior: ``flatten_all`` writes nothing durable on its own, same as before
        this ticket (the caller — a book's own persisted trade_db, if any — already
        owns the normal audit trail via ``LiveEngine.tick``).
        """
        cancel_results = self.cancel_all()
        from quant.execution.risk import RiskManager  # local: avoid import-time coupling

        risk = RiskManager()  # only used for flatten_orders(); .check() is never called
        flatten_results: list[BrokerActionResult] = []
        for broker in self._brokers:
            try:
                account = broker.account()
            except Exception as exc:
                flatten_results.append(
                    BrokerActionResult(broker=broker.name, attempted=0, error=str(exc))
                )
                continue
            orders = risk.flatten_orders(account, client_prefix=client_prefix)
            succeeded: list[str] = []
            failed: list[tuple[str, str]] = []
            for order in orders:
                try:
                    result = broker.submit(order)
                except Exception as exc:
                    failed.append((str(order.symbol), str(exc)))
                    continue
                if result.status == OrderStatus.REJECTED:
                    failed.append((str(order.symbol), "broker rejected the flatten order"))
                    continue
                if result.id is not None:
                    self._order_broker[result.id] = broker
                if trade_db is not None:
                    trade_db.record(result, book="kill")
                succeeded.append(result.id or result.client_id)
            flatten_results.append(
                BrokerActionResult(
                    broker=broker.name, attempted=len(orders), succeeded=succeeded, failed=failed
                )
            )
        return FlattenSweepResult(cancel=cancel_results, flatten=flatten_results)
