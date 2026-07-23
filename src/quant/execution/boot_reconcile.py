"""boot_reconcile — the institutional-grade startup check between local state and a venue.

Before a live engine sends its FIRST order after a (re)start, it must pull the venue's
ACTUAL positions and open orders and diff them against local state (the ``TradeDB`` the
process persisted). Anything that doesn't line up — an orphan order resting on the venue
that local doesn't know about, a local in-flight order the venue has already filled or
cancelled, a position that doesn't match — means the two sides disagree about reality.
Trading on top of that disagreement is how a restart doubles a position or fights a
manual intervention.

Discipline (ADR-0008, SEC 15c3-5 floor): **fail-closed**. Drift → HALT and alert by
default; continuing requires an explicit operator override (``allow_drift=True``), never
a silent proceed. This is the crash-recovery correctness gate that pairs with the
idempotent ``TradeDB`` (qs-1yp.3) and the live-arming guardrails (qs-lve.6).

Scope: this module owns the SNAPSHOT + DIFF + HALT decision. The live engine calls
:func:`require_aligned_boot` once before its first tick. Producing/repairing the venue
side (cancelling orphans, adopting positions) is an operator action on the reported
drift, not something this gate does automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from loguru import logger

from quant.broker.base import BaseBroker
from quant.core.types import Order, Position
from quant.execution.trade_db import TradeDB

# default absolute qty tolerance for calling two positions "equal" (lots/shares are
# whole, crypto is fractional — a tiny epsilon absorbs float noise without masking a
# genuine 1-unit mismatch).
_QTY_TOL = 1e-6


@dataclass(frozen=True)
class PositionMismatch:
    symbol: str
    venue_qty: float
    local_qty: float

    @property
    def delta(self) -> float:
        return self.venue_qty - self.local_qty


@dataclass(frozen=True)
class ReconcileDrift:
    """Every way the venue and local state disagree at boot. Empty == aligned."""

    orphan_venue_orders: list[Order] = field(default_factory=list)
    """Resting on the venue, unknown to local — someone/something placed it, or local
    lost the record. Trading without cancelling/adopting it risks a surprise fill."""

    missing_venue_orders: list[Order] = field(default_factory=list)
    """Local thinks in-flight, but the venue has no such open order — it was filled or
    cancelled externally while the process was down; local state is stale."""

    position_mismatches: list[PositionMismatch] = field(default_factory=list)
    """Same symbol, different qty (or present on one side only) beyond tolerance."""

    @property
    def has_drift(self) -> bool:
        return bool(
            self.orphan_venue_orders or self.missing_venue_orders or self.position_mismatches
        )

    def summary(self) -> str:
        return (
            f"orphan_venue_orders={len(self.orphan_venue_orders)} "
            f"missing_venue_orders={len(self.missing_venue_orders)} "
            f"position_mismatches={len(self.position_mismatches)}"
        )


@dataclass(frozen=True)
class BootReconcileResult:
    aligned: bool
    drift: ReconcileDrift
    venue_positions: list[Position]
    venue_open_orders: list[Order]


class BootReconcileHaltError(RuntimeError):
    """Boot reconcile found drift and no override was given — the engine must NOT tick.
    The message carries the drift summary so the operator can act on it."""


def _order_key(o: Order) -> str:
    # client_id is the local idempotency key; fall back to venue id if a venue-born
    # order has no client_id (an orphan we never issued).
    return o.client_id or (o.id or "")


def reconcile_boot(
    broker: BaseBroker,
    trade_db: TradeDB,
    *,
    qty_tol: float = _QTY_TOL,
) -> BootReconcileResult:
    """Snapshot the venue (positions + open orders) and diff against local ``trade_db``.

    Pure query + diff, no side effects, no orders sent. Returns the full drift breakdown;
    the caller decides whether to halt (see :func:`require_aligned_boot`).
    """
    venue_positions = broker.positions()
    venue_orders = broker.open_orders()

    local_account = trade_db.load_account()
    local_positions = local_account[1] if local_account is not None else []
    local_orders = trade_db.open_orders()

    # ---- orders: keyed by client_id (local idempotency key) ---------------------
    venue_by_key = {_order_key(o): o for o in venue_orders}
    local_by_key = {_order_key(o): o for o in local_orders}
    orphan = [o for k, o in venue_by_key.items() if k not in local_by_key]
    missing = [o for k, o in local_by_key.items() if k not in venue_by_key]

    # ---- positions: keyed by symbol --------------------------------------------
    venue_pos = {str(p.symbol): p.qty for p in venue_positions}
    local_pos = {str(p.symbol): p.qty for p in local_positions}
    mismatches: list[PositionMismatch] = []
    for sym in venue_pos.keys() | local_pos.keys():
        vq = venue_pos.get(sym, 0.0)
        lq = local_pos.get(sym, 0.0)
        if abs(vq - lq) > qty_tol:
            mismatches.append(PositionMismatch(symbol=sym, venue_qty=vq, local_qty=lq))

    drift = ReconcileDrift(
        orphan_venue_orders=orphan,
        missing_venue_orders=missing,
        position_mismatches=sorted(mismatches, key=lambda m: m.symbol),
    )
    return BootReconcileResult(
        aligned=not drift.has_drift,
        drift=drift,
        venue_positions=venue_positions,
        venue_open_orders=venue_orders,
    )


def require_aligned_boot(
    broker: BaseBroker,
    trade_db: TradeDB,
    *,
    allow_drift: bool = False,
    qty_tol: float = _QTY_TOL,
) -> BootReconcileResult:
    """The live-engine boot gate: reconcile, and HALT (fail-closed) on drift unless the
    operator explicitly passes ``allow_drift=True``. Returns the result on success (or on
    an allowed-drift override, after logging the drift loudly)."""
    result = reconcile_boot(broker, trade_db, qty_tol=qty_tol)
    if result.aligned:
        logger.info("boot-reconcile: venue and local state aligned — first tick allowed")
        return result

    if allow_drift:
        logger.warning(
            "boot-reconcile: DRIFT DETECTED but allow_drift=True — proceeding on operator "
            "override ({})",
            result.drift.summary(),
        )
        return result

    logger.error(
        "boot-reconcile: DRIFT DETECTED — HALT, refusing first tick ({}). Resolve the "
        "drift (cancel/adopt orphan orders, reconcile positions) or pass allow_drift=True.",
        result.drift.summary(),
    )
    raise BootReconcileHaltError(
        f"boot reconcile found drift, refusing to trade: {result.drift.summary()}"
    )
