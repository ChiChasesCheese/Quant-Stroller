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
- ``dataclasses.replace`` used to UPGRADE an exemption into a forged real clearance
  (found in review of qs-e1nu.1): ``replace`` carries the genuine ``_seal`` across
  untouched, so ``replace(BootClearance.for_simulated_venue("x"),
  venue_snapshot=<any BootReconcileResult>, exemption="")`` satisfied both
  ``__post_init__`` checks and yielded ``reconciled is True`` without importing the
  seal — invisible to BOTH the import-linter contract and the AST guard. **Closed in
  qs-e1nu.8** by the per-mint token that ticket's own reader needed (see
  :class:`~quant.execution._boot_seal._MintToken`): the seal proves *a* mint happened,
  the token proves *these* values were what it minted, so a rewritten copy carries a
  token that no longer matches the fields it is attached to. Checked in
  ``__post_init__`` (``replace`` raises at the forge) AND again in
  :func:`require_reconciled` (a post-construction ``object.__setattr__`` on a
  ``slots=True`` frozen dataclass still works, and that one only the read-time check
  can catch). Deliberately not a ``__replace__`` override, which would have closed the
  one spelling ``replace`` rather than the shape "fields that do not match their mint".
- **The token is itself reachable and mutable** (found in review of qs-e1nu.8, and the
  reason the bullet above says "shape", not "property"): ``clearance._token`` is an
  attribute of every clearance, ``_MintToken`` has ``__slots__`` but no frozenness, so a
  caller who is already willing to use ``object.__setattr__`` can rewrite the token to
  agree with rewritten fields and pass :func:`require_reconciled`. This is INSIDE the
  CI-strength-not-compiler-strength limit stated above rather than a new hole — the same
  caller could always monkeypatch the reader — but it is the honest ceiling on what the
  token buys: it converts forgery from a one-liner (``dataclasses.replace``, which looks
  like ordinary library use) into deliberate attribute surgery on a private field. That
  is a real change in what a reviewer can miss, and it is not tamper-proofing.

**Reading a clearance (qs-e1nu.8)**: :func:`require_reconciled` is the one sanctioned
reader, and it exists because ``assert clearance.reconciled`` is not enough. A clearance
that is genuine can still be the WRONG one: minted against a different router (nothing
in qs-e1nu.1's shape recorded which venue it cleared), or minted hours ago (``cleared_at``
was written and never read). Both are the same class of bug as not reconciling at all —
"we asked a venue what it holds" is only load-bearing if it was *this* venue, *recently*.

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
from datetime import UTC, datetime, timedelta
from typing import final

from loguru import logger

from quant.broker.base import BaseBroker
from quant.core.types import Order, Position
from quant.execution._boot_seal import _SEAL, _MintToken, _Seal
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB

# default absolute qty tolerance for calling two positions "equal" (lots/shares are
# whole, crypto is fractional — a tiny epsilon absorbs float noise without masking a
# genuine 1-unit mismatch).
_QTY_TOL = 1e-6

#: How old a :class:`BootClearance` may be before :func:`require_reconciled` refuses it
#: (qs-e1nu.8).
#:
#: The ONE caller today (``daily._venue_clearance``, via ``_run_book_path``) mints and
#: spends a clearance within the same call — milliseconds — so this bound is slack for
#: every existing consumer and cannot be calibrated from one. It is sized for the reader
#: that will exist: a long-running driver that comes up at the open, holds one clearance,
#: and is still ticking at the close. One day is tight enough that last week's reconcile
#: can never clear today's first order (the failure the bound exists for) and loose enough
#: not to become a tripwire for a session that legitimately spans a trading day. A caller
#: that wants tighter passes ``max_age=``; there is no way to ask for no bound at all.
DEFAULT_CLEARANCE_MAX_AGE = timedelta(hours=24)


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


class BootClearanceError(RuntimeError):
    """A clearance was presented that does not clear THIS venue, right now (qs-e1nu.8).

    Distinct from :class:`BootReconcileHaltError`, which means "we reconciled and the two
    sides disagree". This one means the reconcile being relied on is the wrong reconcile:
    an exemption where a real one is required, one minted against a different router, one
    too old to still describe the venue, or one whose fields were rewritten after minting.
    """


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

    ``venue`` (qs-e1nu.8) names the router that was cleared — ``""`` for an exemption,
    which has no venue. It is for humans (logs, ``repr``); the machine-checkable binding
    is the private ``_token``, which holds the broker objects themselves so that two
    look-alike ``PaperBroker``s cannot pass for each other. Read both through
    :func:`require_reconciled`, never by hand.
    """

    venue_snapshot: BootReconcileResult | None
    cleared_at: datetime
    exemption: str
    # ``_seal`` sits before the qs-e1nu.8 fields deliberately: it is the only one without
    # a default, so this order keeps a hand-built ``BootClearance(...)`` failing on the
    # SEAL check — the error that explains the design — instead of on a missing ``_token``
    # argument, which would explain nothing. Every real mint passes all six by keyword.
    _seal: _Seal = field(repr=False)
    venue: str = ""
    _token: _MintToken | None = field(repr=False, default=None)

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
        if not self._authentic():
            raise TypeError(
                "BootClearance fields do not match what was minted — a rewritten clearance "
                "(dataclasses.replace) is not a clearance (qs-e1nu.8)"
            )

    def _authentic(self) -> bool:
        """Do these field values match the ones this instance's token was minted with?"""
        return self._token is not None and self._token.authenticates(
            venue_snapshot=self.venue_snapshot,
            cleared_at=self.cleared_at,
            exemption=self.exemption,
            venue=self.venue,
        )

    def _clears(self, router: BrokerRouter) -> bool:
        """Were THESE broker objects the ones reconciled? (identity, not equality)."""
        return self._token is not None and self._token.covers(tuple(router.brokers))

    @property
    def reconciled(self) -> bool:
        """True only when a venue was actually queried and diffed.

        Answers "was a snapshot taken", nothing about *which* venue or *when* — a live
        path must call :func:`require_reconciled`, which asks all three.
        """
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
        - ``daily.rebalance_book`` (caller-supplied broker branch) — runtime paper-venue
          check in ``daily._venue_clearance``; a non-paper broker there takes
          :func:`require_reconciled` instead of this exemption (qs-e1nu.8).
        - ``daily.place_paper_orders`` — NON-PROD SMA demo; runtime
          ``isinstance(broker, PaperBroker)`` since qs-e1nu.8 (it was an annotation only,
          i.e. the weakest of the five, until the venue switch reached this path too), and
          its caller resolves the broker through ``daily.demo_broker``.
        - ``daily._run_book_path`` in ``paper`` venue_mode — the broker comes from
          ``resolve_brokers(..., mode='paper')``, which by construction returns a paper
          venue; ``sandbox``/``live`` take the REAL gate at that site instead (qs-e1nu.8).

        ``reason`` is required and lands in ``exemption``: every bypass has to write down
        why, and every one is greppable by this constructor's name.

        An exemption never passes :func:`require_reconciled` — that is the whole point of
        keeping the two shapes in one type: a live path asks for a reconcile and gets a
        refusal naming the exemption, rather than a quiet ``None`` it might forget to check.
        """
        if not reason.strip():
            raise ValueError("for_simulated_venue(reason=...) requires a reason — say why")
        cleared_at = datetime.now(tz=UTC)
        return cls(
            venue_snapshot=None,
            cleared_at=cleared_at,
            exemption=reason,
            venue="",
            _seal=_SEAL,
            _token=_SEAL.mint_token(
                venue_snapshot=None,
                cleared_at=cleared_at,
                exemption=reason,
                venue="",
                brokers=(),
            ),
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
    book: str | None = None,
) -> BootReconcileResult:
    """The diff itself — single-sourced so the single-broker and router paths cannot
    drift apart in what they call drift.

    Both sides mean the same thing by "open order" (qs-e1nu.8): every non-terminal order
    the holder knows about. ``TradeDB.open_orders`` always did; ``PaperBroker`` reported
    ``OPEN`` only until this ticket, which made every unacked LIMIT order look like local
    state the venue had lost. ``book`` narrows the LOCAL side to this book's rows plus the
    unattributed ones (see :meth:`TradeDB.open_orders`) so two books sharing one sqlite
    file stop reporting each other as drift.
    """
    local_account = trade_db.load_account()
    local_positions = local_account[1] if local_account is not None else []
    local_orders = trade_db.open_orders(book=book)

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
    book: str | None = None,
) -> BootReconcileResult:
    """Snapshot ONE venue (positions + open orders) and diff against local ``trade_db``.

    Pure query + diff, no side effects, no orders sent. Kept as the single-venue primitive
    for callers that hold a bare ``BaseBroker``; the boot gate itself takes a router (see
    :func:`reconcile_boot_router`), because per-broker reconciliation of a multi-venue
    router would report every OTHER venue's local orders as missing.
    """
    positions, orders = _snapshot([broker])
    return _diff(positions, orders, trade_db, qty_tol=qty_tol, book=book)


def reconcile_boot_router(
    router: BrokerRouter,
    trade_db: TradeDB,
    *,
    qty_tol: float = _QTY_TOL,
    book: str | None = None,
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
    return _diff(positions, orders, trade_db, qty_tol=qty_tol, book=book)


def require_aligned_boot(
    router: BrokerRouter,
    trade_db: TradeDB,
    *,
    allow_drift: bool = False,
    qty_tol: float = _QTY_TOL,
    book: str | None = None,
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

    ``book`` (qs-e1nu.8) is the caller's book name, narrowing the local side to that
    book's in-flight orders plus the unattributed ones — see :meth:`TradeDB.open_orders`
    for why NULL rows stay IN.
    """
    result = reconcile_boot_router(router, trade_db, qty_tol=qty_tol, book=book)
    if result.aligned:
        logger.info("boot-reconcile: venue and local state aligned — first tick allowed")
        return _clear(result, router)

    if allow_drift:
        logger.warning(
            "boot-reconcile: DRIFT DETECTED but allow_drift=True — proceeding on operator "
            "override ({})",
            result.drift.summary(),
        )
        return _clear(result, router)

    logger.error(
        "boot-reconcile: DRIFT DETECTED — HALT, refusing first tick ({}). Resolve the "
        "drift (cancel/adopt orphan orders, reconcile positions) or pass allow_drift=True.",
        result.drift.summary(),
    )
    raise BootReconcileHaltError(
        f"boot reconcile found drift, refusing to trade: {result.drift.summary()}"
    )


def router_fingerprint(router: BrokerRouter) -> str:
    """Human-readable name for the venue set behind ``router`` (logs / ``repr``).

    Not the security boundary — two distinct ``PaperBroker``s produce the same string.
    The machine-checkable binding is object identity, held by the mint token.
    """
    return " | ".join(f"{type(b).__name__}:{b.name}" for b in router.brokers) or "<no venue>"


def _clear(result: BootReconcileResult, router: BrokerRouter) -> BootClearance:
    """The single mint site of a REAL (non-exempt) clearance."""
    cleared_at = datetime.now(tz=UTC)
    venue = router_fingerprint(router)
    return BootClearance(
        venue_snapshot=result,
        cleared_at=cleared_at,
        exemption="",
        venue=venue,
        _seal=_SEAL,
        _token=_SEAL.mint_token(
            venue_snapshot=result,
            cleared_at=cleared_at,
            exemption="",
            venue=venue,
            brokers=tuple(router.brokers),
        ),
    )


def require_reconciled(
    clearance: BootClearance,
    router: BrokerRouter,
    *,
    now: datetime | None = None,
    max_age: timedelta = DEFAULT_CLEARANCE_MAX_AGE,
) -> BootReconcileResult:
    """The reader: assert this clearance really cleared THIS router, recently (qs-e1nu.8).

    Returns the venue snapshot it was minted from, so a caller that needs the venue's
    positions/orders gets them from the same object it just validated rather than taking
    a second, unvalidated look.

    Four refusals, all :class:`BootClearanceError`, all of them failure modes that
    ``assert clearance.reconciled`` — the natural spelling this ticket was warned about —
    would have waved through:

    1. **rewritten** — the fields no longer match what the token was minted with. Caught
       in ``__post_init__`` too, but a frozen ``slots=True`` dataclass still yields to
       ``object.__setattr__`` after construction, and only a read-time check sees that.
    2. **exempt** — :meth:`BootClearance.for_simulated_venue` is valid for an in-process
       paper venue and never for a real one.
    3. **wrong venue** — minted against a different router. "We reconciled" is not
       transferable between venues, and nothing in the qs-e1nu.1 shape recorded which one.
    4. **stale** — older than ``max_age`` (see :data:`DEFAULT_CLEARANCE_MAX_AGE`). A
       reconcile describes the venue at a moment; hours later it is a memory, not a check.
    """
    if not clearance._authentic():
        raise BootClearanceError(
            "boot clearance was rewritten after minting — refusing to trade on it"
        )
    if clearance.venue_snapshot is None:
        raise BootClearanceError(
            f"boot clearance is the simulated-venue exemption ({clearance.exemption!r}), not a "
            f"reconcile — a real venue needs require_aligned_boot()"
        )
    if not clearance._clears(router):
        raise BootClearanceError(
            f"boot clearance was minted for venue {clearance.venue!r}, not for "
            f"{router_fingerprint(router)!r} — a reconcile does not transfer between venues"
        )
    age = (now or datetime.now(tz=UTC)) - clearance.cleared_at
    if age > max_age:
        raise BootClearanceError(
            f"boot clearance is stale: cleared {age} ago (max {max_age}) — re-run "
            f"require_aligned_boot() before this venue's next first order"
        )
    return clearance.venue_snapshot
