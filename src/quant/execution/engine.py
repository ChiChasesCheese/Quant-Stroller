"""LiveEngine — a single reconcile *tick*, the cross-sectional analog of
freqtrade's ``FreqtradeBot.process()`` loop.

freqtrade's bot wakes on a throttle, refreshes data, and for each pair decides
enter/exit, sizes via wallets, checks protections, and submits to the exchange.
We do the portfolio-native version: a tick takes the current marks and a desired
**target weight per symbol**, reconciles them against the broker's actual
positions, sizes each delta off live account equity, runs the same pre-trade
``RiskManager`` the daily flow uses, and submits through the ``BrokerRouter``.

Dry-run vs live is just *which broker is behind the router* (``PaperBroker`` for
dry-run, a real ``BaseBroker`` for live) — the reconcile logic is identical, so
what you validate on paper is exactly what runs live. The throttle/scheduling is
left to the caller (a Prefect flow or cron); this class is the one honest tick.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

_QTY_EPS = 1e-12


@dataclass
class TickResult:
    """Outcome of one reconcile tick."""

    submitted: list[Order] = field(default_factory=list)
    blocked: list[tuple[Order, str]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    locked: list[str] = field(default_factory=list)
    equity: float = 0.0


@dataclass
class LiveEngine:
    """Reconcile target weights against live positions in a single tick.

    ``min_trade_notional`` is a rebalance band: deltas worth less than it are
    skipped, so tiny weight drift does not churn the book (freqtrade avoids this
    via order minimums + ``adjust_trade_position``; we do it with one band)."""

    router: BrokerRouter
    risk: RiskManager
    dry_run: bool = True
    min_trade_notional: float = 0.0

    def tick(
        self,
        marks: dict[Symbol, float],
        target_weights: dict[Symbol, float],
        locked: set[str] | None = None,
        now: datetime | None = None,
    ) -> TickResult:
        # 1. Push marks so positions are valued and (paper) fills have a price.
        marks_by_key = {str(s): px for s, px in marks.items()}
        for sym, px in marks.items():
            broker = self.router.for_symbol(sym)
            set_mark = getattr(broker, "set_mark", None)
            if callable(set_mark):
                set_mark(sym, px)

        # 2. Snapshot account + current positions.
        account = self.router.account()
        equity = account.equity
        current_qty = {str(p.symbol): p.qty for p in self.router.positions()}
        held_marks = {str(p.symbol): p.market_price for p in self.router.positions()}

        # 3. Plan = every symbol we want OR currently hold (held but untargeted -> liquidate).
        plan: dict[str, tuple[Symbol, float]] = {str(s): (s, w) for s, w in target_weights.items()}
        for p in self.router.positions():
            plan.setdefault(str(p.symbol), (p.symbol, 0.0))

        result = TickResult(equity=equity)

        # 4. Reconcile in a deterministic order (stable replay / testability).
        for key in sorted(plan):
            sym, weight = plan[key]
            mark = marks_by_key.get(key) or held_marks.get(key)
            if mark is None or mark <= 0:
                result.skipped.append(key)
                continue

            cur = current_qty.get(key, 0.0)
            target_qty = weight * equity / mark
            delta = target_qty - cur
            notional = abs(delta) * mark
            if abs(delta) < _QTY_EPS or notional < self.min_trade_notional:
                result.skipped.append(key)
                continue

            # Protections: while locked, forbid opening/increasing exposure but
            # still allow reductions and exits (freqtrade's lock semantics).
            if locked and key in locked:
                reducing = target_qty == 0.0 or (
                    abs(target_qty) < abs(cur) and target_qty * cur >= 0
                )
                if not reducing:
                    result.locked.append(key)
                    continue

            order = Order(
                client_id=f"live-{key}",
                symbol=sym,
                side=OrderSide.BUY if delta > 0 else OrderSide.SELL,
                type=OrderType.MARKET,
                qty=abs(delta),
            )
            check = self.risk.check(order, account, mark, now=now)
            if not check.ok:
                result.blocked.append((order, check.reason))
                continue
            result.submitted.append(self.router.submit(order))

        return result
