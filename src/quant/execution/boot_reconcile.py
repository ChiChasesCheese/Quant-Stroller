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

Scope: this module owns the SNAPSHOT + DIFF + HALT decision. Producing/repairing the
venue side (cancelling orphans, adopting positions) is an operator action on the
reported drift, not something this gate does automatically.

**Wiring (qs-e1nu.1)**: for a year this gate was correct, tested, and called by nobody
— ``require_aligned_boot`` had ZERO production callers and ``LiveEngine.tick`` had no
boot gate at all, so a restart's first order never asked the venue anything. A guard a
caller must remember to invoke is a guard that will eventually not be invoked. The fix
is a type, not a rule: :func:`require_aligned_boot` now MINTS a :class:`BootClearance`,
and :class:`~quant.execution.engine.LiveEngine` takes one as a required, no-default
field. "An engine that never reconciled" stopped being a state you can construct.

Honest about Python's limits (same discipline as ``quant.experiment.battery``'s
``_Seal``, deliberately copied rather than shared — see :mod:`quant.execution._boot_seal`):

- :class:`BootClearance`'s mint capability lives in the import-linter-``protected``
  module :mod:`quant.execution._boot_seal`; only this module may import it
  (``protect-boot-seal``), and the AST guard in
  ``tests/architecture/test_import_linter_contract.py`` blocks symbol-level reach.
  That is CI-strength, not compiler-strength: a determined caller can still reach
  ``boot_reconcile._SEAL``.
- ``frozen=True`` is accident-resistance, not tamper-proofing.
- **``dataclasses.replace`` can UPGRADE an exemption into a forged real clearance**
  (found in review of qs-e1nu.1, pinned by
  ``test_replace_can_upgrade_an_exemption_to_a_forged_clearance_known_limit``): ``replace``
  carries the genuine ``_seal`` across untouched, so
  ``replace(BootClearance.for_simulated_venue("x"), venue_snapshot=<any
  BootReconcileResult>, exemption="")`` satisfies both ``__post_init__`` checks and yields
  ``reconciled is True`` without importing the seal — invisible to BOTH the import-linter
  contract and the AST guard. No live exploit today: nothing in ``src`` reads
  ``.reconciled`` or ``.venue_snapshot``, so the forgery has nothing to fool. It becomes a
  REAL bypass the moment qs-e1nu.8 wires a live venue and someone writes the natural
  ``assert clearance.reconciled``. The proper fix is a per-mint nonce checked at read time
  (deferred to qs-e1nu.8, where the reader that needs it is being built) — not a
  ``__replace__`` override, which only closes this one spelling.

The one sanctioned way to hold a clearance without having reconciled is
:meth:`BootClearance.for_simulated_venue` — a NAMED exemption that records its reason
and answers ``reconciled == False``, for drivers whose "venue" is an in-process
``PaperBroker`` they constructed themselves three lines earlier. It is deliberately not
an ``Optional[BootClearance]`` on the engine: an optional field makes the un-reconciled
case the quiet default, whereas a named constructor makes every exemption greppable and
forces its author to write down why.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import final

from loguru import logger

from quant.broker.base import BaseBroker
from quant.core.types import Order, Position
from quant.execution._boot_seal import _SEAL, _Seal
from quant.execution.router import BrokerRouter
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


@final
@dataclass(frozen=True, slots=True)
class BootClearance:
    """Proof that this process asked the venue what it holds before its first order.

    Minted ONLY by :func:`require_aligned_boot` (a real reconcile) or
    :meth:`for_simulated_venue` (the named exemption) — a caller cannot build one, so a
    :class:`~quant.execution.engine.LiveEngine` that never reconciled is unconstructible
    rather than merely discouraged.

    ``venue_snapshot`` is ``None`` EXACTLY when this is an exemption: a snapshot that was
    never taken has no honest empty value (an all-empty ``BootReconcileResult`` reads as
    "we asked and the venue holds nothing", which is a different claim), so the type
    refuses to hand you one. ``exemption`` carries the words; the two are kept consistent
    by :meth:`__post_init__` rather than by convention.
    """

    venue_snapshot: BootReconcileResult | None
    cleared_at: datetime
    exemption: str
    _seal: _Seal = field(repr=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError(
                "BootClearance is minted only by require_aligned_boot() (or the named "
                "BootClearance.for_simulated_venue exemption) — you cannot fabricate one"
            )
        if (self.venue_snapshot is None) != bool(self.exemption):
            raise ValueError(
                "BootClearance invariant: venue_snapshot is None IFF this is an exemption"
            )

    @property
    def reconciled(self) -> bool:
        """True only when a venue was actually queried and diffed."""
        return self.venue_snapshot is not None

    @classmethod
    def for_simulated_venue(cls, reason: str) -> BootClearance:
        """The named exemption: there is no external venue whose state could have drifted.

        The venue is an object the driver constructed a few lines above the engine, against
        which "drifted since our last run" is not a statement that can be true. Reconciling
        it would be a tautology dressed as a check, which is worse than an exemption that
        says so out loud.

        All FIVE production users, and what actually guarantees "paper" at each — the two
        strengths are not the same and the difference is not decoration:

        - ``papertrack.track._replay`` — hard gate: raises ``LiveBrokerConfigError`` unless
          ``isinstance(broker, PaperBroker)``.
        - ``scheduler.flows.daily.book_engine`` — hard gate: same ``LiveBrokerConfigError``.
        - ``daily.rebalance_book`` (caller-supplied broker branch) — runtime
          ``isinstance(broker, PaperBroker)`` check at the branch itself.
        - ``daily.place_paper_orders`` — NON-PROD SMA demo; ``broker: PaperBroker`` is a type
          ANNOTATION only, no runtime check. Weakest of the five, and non-prod by its own
          docstring.
        - ``daily._run_book_path`` without a ``trade_db_path`` — the broker is built two
          lines above as ``PaperBroker(...)``; with a path this site takes the REAL gate
          instead.

        ``reason`` is required and lands in ``exemption``: every bypass has to write down
        why, and every one is greppable by this constructor's name.
        """
        if not reason.strip():
            raise ValueError("for_simulated_venue(reason=...) requires a reason — say why")
        return cls(
            venue_snapshot=None,
            cleared_at=datetime.now(tz=UTC),
            exemption=reason,
            _seal=_SEAL,
        )


def _order_key(o: Order) -> str:
    # client_id is the local idempotency key; fall back to venue id if a venue-born
    # order has no client_id (an orphan we never issued).
    return o.client_id or (o.id or "")


def _snapshot(brokers: Iterable[BaseBroker]) -> tuple[list[Position], list[Order]]:
    """Union the venue side across every broker. One broker == the old single-venue path."""
    positions: list[Position] = []
    orders: list[Order] = []
    for broker in brokers:
        positions.extend(broker.positions())
        orders.extend(broker.open_orders())
    return positions, orders


def _diff(
    venue_positions: list[Position],
    venue_orders: list[Order],
    trade_db: TradeDB,
    *,
    qty_tol: float,
) -> BootReconcileResult:
    """The diff itself — single-sourced so the single-broker and router paths cannot
    drift apart in what they call drift."""
    local_account = trade_db.load_account()
    local_positions = local_account[1] if local_account is not None else []
    local_orders = trade_db.open_orders()

    # ---- orders: keyed by client_id (local idempotency key) ---------------------
    venue_by_key = {_order_key(o): o for o in venue_orders}
    local_by_key = {_order_key(o): o for o in local_orders}
    orphan = [o for k, o in venue_by_key.items() if k not in local_by_key]
    missing = [o for k, o in local_by_key.items() if k not in venue_by_key]

    # ---- positions: keyed by symbol --------------------------------------------
    # Venue side is ADDED, not overwritten: with a multi-broker router the same symbol
    # can legitimately appear once per venue, and the net position is their sum — a dict
    # comprehension would silently report only the last venue's leg. Identical to the
    # pre-qs-e1nu.1 behavior for one broker (a broker returns one row per symbol).
    venue_pos: dict[str, float] = {}
    for p in venue_positions:
        venue_pos[str(p.symbol)] = venue_pos.get(str(p.symbol), 0.0) + p.qty
    # Local side stays a straight projection: ``load_account`` persists ONE snapshot with
    # one row per symbol, so there is no second leg to add.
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


def reconcile_boot(
    broker: BaseBroker,
    trade_db: TradeDB,
    *,
    qty_tol: float = _QTY_TOL,
) -> BootReconcileResult:
    """Snapshot ONE venue (positions + open orders) and diff against local ``trade_db``.

    Pure query + diff, no side effects, no orders sent. Kept as the single-venue primitive
    for callers that hold a bare ``BaseBroker``; the boot gate itself takes a router (see
    :func:`reconcile_boot_router`), because per-broker reconciliation of a multi-venue
    router would report every OTHER venue's local orders as missing.
    """
    positions, orders = _snapshot([broker])
    return _diff(positions, orders, trade_db, qty_tol=qty_tol)


def reconcile_boot_router(
    router: BrokerRouter,
    trade_db: TradeDB,
    *,
    qty_tol: float = _QTY_TOL,
) -> BootReconcileResult:
    """Snapshot EVERY venue behind ``router`` and diff the union against local state.

    Aggregation is at the union level, not per broker: local ``TradeDB`` state spans all
    venues, so diffing it against one venue at a time would flag every other venue's
    in-flight orders as ``missing_venue_orders`` — manufactured drift that fails closed on
    a perfectly aligned book. With a single-broker router this is bit-identical to
    :func:`reconcile_boot` (pinned by ``tests/execution/test_boot_reconcile.py``'s replay
    of the recorded Alpaca/OKX payloads).
    """
    positions, orders = _snapshot(router.brokers)
    return _diff(positions, orders, trade_db, qty_tol=qty_tol)


def require_aligned_boot(
    router: BrokerRouter,
    trade_db: TradeDB,
    *,
    allow_drift: bool = False,
    qty_tol: float = _QTY_TOL,
) -> BootClearance:
    """The live-engine boot gate: reconcile every venue behind ``router``, and HALT
    (fail-closed) on drift unless the operator explicitly passes ``allow_drift=True``.

    Returns the :class:`BootClearance` a :class:`~quant.execution.engine.LiveEngine`
    requires — this function is its only real mint, which is what makes "an engine that
    never reconciled" unconstructible rather than merely against the rules (qs-e1nu.1).

    Takes a ``BrokerRouter``, not a ``BaseBroker``: the engine trades through a router, so
    a gate that clears only one of its brokers clears the wrong thing. There is no
    multi-venue router in production today — which is exactly why the signature had to
    change before there is one.
    """
    result = reconcile_boot_router(router, trade_db, qty_tol=qty_tol)
    if result.aligned:
        logger.info("boot-reconcile: venue and local state aligned — first tick allowed")
        return _clear(result)

    if allow_drift:
        logger.warning(
            "boot-reconcile: DRIFT DETECTED but allow_drift=True — proceeding on operator "
            "override ({})",
            result.drift.summary(),
        )
        return _clear(result)

    logger.error(
        "boot-reconcile: DRIFT DETECTED — HALT, refusing first tick ({}). Resolve the "
        "drift (cancel/adopt orphan orders, reconcile positions) or pass allow_drift=True.",
        result.drift.summary(),
    )
    raise BootReconcileHaltError(
        f"boot reconcile found drift, refusing to trade: {result.drift.summary()}"
    )


def _clear(result: BootReconcileResult) -> BootClearance:
    """The single mint site of a REAL (non-exempt) clearance."""
    return BootClearance(
        venue_snapshot=result,
        cleared_at=datetime.now(tz=UTC),
        exemption="",
        _seal=_SEAL,
    )
