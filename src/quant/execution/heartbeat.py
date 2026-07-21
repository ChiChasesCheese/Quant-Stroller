"""LiveHeartbeat — outer while/cron loop around ``LiveEngine.tick``.

``LiveEngine`` is deliberately one reconcile tick. Scheduling (Prefect/cron/
``while True``) lives here so the tick stays unit-testable and dry/live
identical. After each tick, submitted orders are journaled to ``TradeDB``
(idempotent). No second OMS — submit path remains router → broker only.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from quant.core.symbols import Symbol
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.trade_db import TradeDB


class _StopFlag(Protocol):
    def is_set(self) -> bool: ...


@dataclass
class LiveHeartbeat:
    """Drive ``LiveEngine.tick`` on a cadence and persist fills/orders."""

    engine: LiveEngine
    trade_db: TradeDB

    def run_once(
        self,
        marks: dict[Symbol, float],
        target_weights: dict[Symbol, float],
        locked: set[str] | None = None,
        now: datetime | None = None,
        *,
        scenario: str = "central",
        fee_bps: float | None = None,
    ) -> TickResult:
        """One cron-style heartbeat: tick → journal submitted orders.

        ``scenario``/``fee_bps`` pass straight through to ``LiveEngine.tick``
        (qs-6b3 lot/cost enforcement) — real measured cost by default."""
        result = self.engine.tick(
            marks, target_weights, locked=locked, now=now, scenario=scenario, fee_bps=fee_bps
        )
        for order in result.submitted:
            self.trade_db.record(order)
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
