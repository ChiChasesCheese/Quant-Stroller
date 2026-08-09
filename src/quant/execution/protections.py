"""Protections — auto-lock state machine, freqtrade's ``plugins/protections`` analog.

freqtrade halts trading after things go wrong: ``CooldownPeriod`` (rest a pair
after it closes), ``StoplossGuard`` (too many stoplosses in a window -> stop),
``MaxDrawdown`` (book drawdown too deep -> stop). Each emits a *lock* (global or
per-pair) for a duration; while locked, no new entries open (exits still allowed).

We do the portfolio-native version. A ``Protection`` reads a ``ProtectionContext``
(now, the equity curve so far, recently closed trades) and emits ``PairLock``s.
``ProtectionManager`` accumulates active locks and answers ``is_locked``; the
``LiveEngine`` consults it each tick to forbid *increasing* exposure on locked
symbols while still permitting reductions/exits.

This is live-side risk **state** (stop the bleeding), distinct from the research
gates (stop overfitting) — the two never mix.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import pandas as pd

if TYPE_CHECKING:
    from quant.core.symbols import Symbol
    from quant.execution.engine import LiveEngine, TickResult


@dataclass(frozen=True)
class PairLock:
    """A trading lock. ``symbol=None`` means a global halt (covers every symbol).
    ``until`` is exclusive: the lock is active for ``now < until``."""

    symbol: str | None
    until: datetime
    reason: str

    def covers(self, symbol: str, now: datetime) -> bool:
        return now < self.until and (self.symbol is None or self.symbol == symbol)


@dataclass(frozen=True)
class ClosedTrade:
    """Minimal closed-trade record protections reason about."""

    symbol: str
    pnl: float
    close_time: datetime


@dataclass
class ProtectionContext:
    """What a protection gets to look at on each evaluation."""

    now: datetime
    equity: pd.Series | None = None
    closed_trades: list[ClosedTrade] = field(default_factory=list)


@runtime_checkable
class Protection(Protocol):
    name: str

    def evaluate(self, ctx: ProtectionContext) -> list[PairLock]: ...


@dataclass
class CooldownPeriod:
    """Rest a symbol for ``duration`` after each of its trades closes."""

    duration: timedelta
    name: str = "cooldown"

    def evaluate(self, ctx: ProtectionContext) -> list[PairLock]:
        return [
            PairLock(t.symbol, t.close_time + self.duration, "cooldown after close")
            for t in ctx.closed_trades
        ]


@dataclass
class StoplossGuard:
    """Global (or per-pair) halt when too many losing trades close in a window."""

    window: timedelta
    max_losses: int
    lock: timedelta
    per_pair: bool = False
    name: str = "stoploss_guard"

    def evaluate(self, ctx: ProtectionContext) -> list[PairLock]:
        lo = ctx.now - self.window
        losers = [t for t in ctx.closed_trades if t.pnl < 0 and lo <= t.close_time <= ctx.now]
        if not self.per_pair:
            if len(losers) >= self.max_losses:
                return [PairLock(None, ctx.now + self.lock, f"{len(losers)} stoplosses in window")]
            return []
        out: list[PairLock] = []
        by_pair: dict[str, int] = {}
        for t in losers:
            by_pair[t.symbol] = by_pair.get(t.symbol, 0) + 1
        for sym, n in by_pair.items():
            if n >= self.max_losses:
                out.append(PairLock(sym, ctx.now + self.lock, f"{n} stoplosses on {sym}"))
        return out


@dataclass
class MaxDrawdownStop:
    """Global halt when peak-to-current drawdown over ``lookback`` breaches a limit."""

    max_drawdown: float
    lookback: timedelta
    lock: timedelta
    name: str = "max_drawdown"

    def evaluate(self, ctx: ProtectionContext) -> list[PairLock]:
        eq = ctx.equity
        if eq is None or eq.empty:
            return []
        window = eq[eq.index >= ctx.now - self.lookback]
        if window.empty:
            return []
        peak = float(window.max())
        if peak <= 0:
            return []
        drawdown = 1.0 - float(window.iloc[-1]) / peak
        if drawdown >= self.max_drawdown:
            return [PairLock(None, ctx.now + self.lock, f"drawdown {drawdown:.1%}")]
        return []


class ProtectionManager:
    """Accumulates active locks across ticks and answers membership queries."""

    def __init__(self, protections: list[Protection]) -> None:
        self._protections = protections
        self._locks: list[PairLock] = []

    def update(self, ctx: ProtectionContext) -> list[PairLock]:
        """Re-evaluate all protections, drop expired locks, keep the active ones."""
        fresh = [lock for p in self._protections for lock in p.evaluate(ctx)]
        kept = [lk for lk in self._locks if lk.until > ctx.now]
        kept.extend(lk for lk in fresh if lk.until > ctx.now)
        self._locks = kept
        return self.active_locks(ctx.now)

    def is_locked(self, symbol: str, now: datetime) -> bool:
        return any(lk.covers(symbol, now) for lk in self._locks)

    def active_locks(self, now: datetime) -> list[PairLock]:
        return [lk for lk in self._locks if lk.until > now]

    def locked_symbols(self, candidates: list[str], now: datetime) -> set[str]:
        return {s for s in candidates if self.is_locked(s, now)}


def default_live_protections(
    *,
    max_drawdown: float = 0.15,
    lookback: timedelta = timedelta(days=60),
    lock: timedelta = timedelta(days=5),
) -> ProtectionManager:
    """Production-default protections for the live schedule (not research gates).

    Starts with ``MaxDrawdownStop`` — the propshop kill-switch that stops new
    entries after a book drawdown breach while still allowing exits.
    """
    return ProtectionManager(
        [MaxDrawdownStop(max_drawdown=max_drawdown, lookback=lookback, lock=lock)]
    )


def protected_tick(
    engine: LiveEngine,
    manager: ProtectionManager | None,
    *,
    marks: dict[Symbol, float],
    target_weights: dict[Symbol, float],
    ctx: ProtectionContext | None = None,
    candidates: list[str] | None = None,
    locked: set[str] | None = None,
    now: datetime | None = None,
    scenario: str = "central",
    fee_bps: float | None = None,
) -> TickResult:
    """Production tick protocol: ``manager.update`` → locked → ``engine.tick(..., locked=)``.

    The outer schedule / heartbeat owns this sequence (freqtrade Worker style).
    Pass ``manager=None`` for a plain reconcile (no locks). When ``manager`` is
    set, ``ctx`` is required. Does **not** touch Trade DB — that stays qs-1yp.3.

    ``scenario``/``fee_bps`` pass straight through to ``LiveEngine.tick`` (qs-6b3
    lot/cost enforcement) — the protection wrapper must never silently drop it.

    ``locked`` (qs-e1nu.8) is a caller-supplied lock set — e.g. ``LiveHeartbeat.run``'s
    ``locked_fn``, an operator freeze that no ``Protection`` models. It is UNIONed with
    the manager's locks, never replaced by or replacing them: both sources exist to stop
    exposure increasing, so combining them fail-closed is the only combination that cannot
    quietly drop one. ``None`` from both sides stays ``None`` (no lock filtering at all),
    which is what keeps a plain reconcile byte-identical.
    """
    tick_now = now
    if manager is not None:
        if ctx is None:
            raise ValueError("protected_tick requires ctx when manager is set")
        manager.update(ctx)
        cands = candidates if candidates is not None else [str(s) for s in target_weights]
        from_manager = manager.locked_symbols(cands, ctx.now)
        locked = from_manager if locked is None else (locked | from_manager)
        tick_now = now if now is not None else ctx.now
    return engine.tick(
        marks, target_weights, locked=locked, now=tick_now, scenario=scenario, fee_bps=fee_bps
    )
