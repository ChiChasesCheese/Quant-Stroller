"""LiveHeartbeat — outer while/cron loop around ``LiveEngine.tick``.

``LiveEngine`` is deliberately one reconcile tick. Scheduling (Prefect/cron/
``while True``) lives here so the tick stays unit-testable and dry/live
identical. After each tick, submitted orders are journaled to ``TradeDB``
(idempotent). No second OMS — submit path remains router → broker only.

Ticks go through :func:`~quant.execution.protections.protected_tick`, the same
production tick protocol ``papertrack.track._replay`` and
``scheduler.flows.daily`` use (qs-e1nu.8). Before that, this module called
``engine.tick`` directly, so the one driver meant for a long-running live
process was the one driver with no ``ProtectionManager`` in front of it — the
same engine, less safe, purely as a function of which loop was driving it.
``protections=None`` (the default) makes ``protected_tick`` a pass-through to
``engine.tick``, so an existing caller's behavior is unchanged.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import pandas as pd

from quant.core.symbols import Symbol
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.protections import ProtectionContext, ProtectionManager, protected_tick
from quant.execution.trade_db import TradeDB


class _StopFlag(Protocol):
    def is_set(self) -> bool: ...


@dataclass
class LiveHeartbeat:
    """Drive ``LiveEngine.tick`` on a cadence and persist fills/orders.

    ``protections`` (qs-e1nu.8): the ``ProtectionManager`` consulted before every
    tick. ``None`` keeps the plain reconcile. When set, each tick is
    ``manager.update(ctx)`` → locked symbols → ``engine.tick(..., locked=)``, and
    the equity history the protections reason over comes from ``trade_db`` — the
    only place a cross-restart equity curve lives (qs-84th). This heartbeat also
    APPENDS its post-tick equity point there, because a manager whose history
    nobody writes is wired but inert: exactly the failure qs-84th found on the
    book path, where ``MaxDrawdownStop`` could never see a cross-day drawdown.
    Writing only when ``protections`` is set keeps the default path's TradeDB
    contents byte-identical to the pre-qs-e1nu.8 heartbeat.
    """

    engine: LiveEngine
    trade_db: TradeDB
    protections: ProtectionManager | None = None

    def run_once(
        self,
        marks: dict[Symbol, float],
        target_weights: dict[Symbol, float],
        locked: set[str] | None = None,
        now: datetime | None = None,
        *,
        scenario: str = "central",
        fee_bps: float | None = None,
        equity_curve: pd.Series | None = None,
    ) -> TickResult:
        """One cron-style heartbeat: protections → tick → journal submitted orders.

        ``scenario``/``fee_bps`` pass straight through to ``LiveEngine.tick``
        (qs-6b3 lot/cost enforcement) — real measured cost by default.

        ``locked`` is still honored verbatim — ``protected_tick`` unions a caller's lock
        set with the manager's, so wiring protections in never drops one.

        ``equity_curve`` overrides the history loaded from ``trade_db`` (tests, or a
        caller that already holds the book's curve). Ignored without ``protections``.
        """
        ctx: ProtectionContext | None = None
        candidates: list[str] | None = None
        tick_now = now or datetime.now(tz=UTC)
        if self.protections is not None:
            equity = self.trade_db.load_equity_curve() if equity_curve is None else equity_curve
            if equity.empty:
                # First tick of a fresh book: a single point is all the history there is.
                # MaxDrawdownStop cannot fire on it (peak == current), which is the honest
                # outcome, not a bypass — the point appended below stops it being true.
                equity = pd.Series(
                    [self.engine.router.account().equity],
                    index=[pd.Timestamp(tick_now)],
                    name="equity",
                )
            ctx = ProtectionContext(now=tick_now, equity=equity)
            candidates = sorted({*(str(s) for s in marks), *(str(s) for s in target_weights)})

        result = protected_tick(
            self.engine,
            self.protections,
            marks=marks,
            target_weights=target_weights,
            ctx=ctx,
            candidates=candidates,
            locked=locked,
            now=now,
            scenario=scenario,
            fee_bps=fee_bps,
        )
        for order in result.submitted:
            self.trade_db.record(order)
        if self.protections is not None:
            self.trade_db.save_equity_point(tick_now, self.engine.router.account().equity)
        return result

    def run(
        self,
        *,
        marks_fn: Callable[[], dict[Symbol, float]],
        weights_fn: Callable[[], dict[Symbol, float]],
        interval_sec: float = 0.0,
        max_ticks: int | None = None,
        locked_fn: Callable[[], set[str] | None] | None = None,
        stop: _StopFlag | None = None,
        now_fn: Callable[[], datetime | None] | None = None,
        scenario: str = "central",
        fee_bps: float | None = None,
    ) -> int:
        """``while`` loop heartbeat. Returns number of ticks executed.

        Stops when ``max_ticks`` is reached and/or ``stop.is_set()``.
        ``interval_sec=0`` is for hermetic tests (no sleep).
        """
        n = 0
        while True:
            if stop is not None and stop.is_set():
                break
            if max_ticks is not None and n >= max_ticks:
                break
            locked = locked_fn() if locked_fn is not None else None
            now = now_fn() if now_fn is not None else None
            self.run_once(
                marks_fn(), weights_fn(), locked=locked, now=now, scenario=scenario, fee_bps=fee_bps
            )
            n += 1
            if max_ticks is not None and n >= max_ticks:
                break
            if stop is not None and stop.is_set():
                break
            if interval_sec > 0:
                time.sleep(interval_sec)
        return n
