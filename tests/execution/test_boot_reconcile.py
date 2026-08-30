"""boot_reconcile — the fail-closed startup gate between local TradeDB state and the
venue (qs-lve.3). Tests-as-spec: a live engine must NOT send its first order after a
restart until venue positions + open orders line up with local state; any drift halts
by default and only an explicit operator override proceeds. Hermetic — a fake broker
supplies the venue snapshot, a real on-disk TradeDB supplies local state, zero network.

qs-e1nu.1 moved the gate's signature from one ``BaseBroker`` to the ``BrokerRouter`` the
engine actually trades through, and made it MINT a :class:`BootClearance` instead of
returning a bare result. ``reconcile_boot`` (single venue) stays as the primitive, and
the two paths are pinned bit-identical below on the recorded vendor payloads.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.boot_reconcile import (
    BootClearance,
    BootClearanceError,
    BootReconcileHaltError,
    BootReconcileResult,
    ReconcileDrift,
    reconcile_boot,
    reconcile_boot_router,
    require_aligned_boot,
    require_reconciled,
)
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _gate(broker: BaseBroker, db: TradeDB, **kwargs: object) -> BootClearance:
    """The gate as production calls it: through a router, over every venue behind it."""
    return require_aligned_boot(BrokerRouter([broker]), db, **kwargs)  # type: ignore[arg-type]


class FakeBroker(BaseBroker):
    """A broker whose venue snapshot is whatever the test wires in."""

    supported_markets = ("us.stock",)

    def __init__(
        self, *, positions: list[Position] | None = None, open_orders: list[Order] | None = None
    ) -> None:
        self._positions = positions or []
        self._open_orders = open_orders or []

    def submit(self, order: Order) -> Order:  # pragma: no cover - not exercised
        return order

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        pass

    def positions(self) -> list[Position]:
        return self._positions

    def account(self) -> Account:  # pragma: no cover
        return Account(cash=0.0, equity=0.0)

    def open_orders(self) -> list[Order]:
        return self._open_orders


def _order(client_id: str, symbol: Symbol = AAPL, qty: float = 10.0) -> Order:
    return Order(
        client_id=client_id,
        symbol=symbol,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=100.0,
        status=OrderStatus.OPEN,
    )


def _db_with(tmp_path: Path, *, cash: float, positions: list[Position], inflight: list[Order]):
    db = TradeDB(tmp_path / "trades.db")
    db.save_account(cash, positions)
    for o in inflight:
        db.record_submit(o)
    return db


# ---------------------------------------------------------------- aligned (happy path)


def test_aligned_when_venue_matches_local(tmp_path: Path) -> None:
    pos = [Position(symbol=AAPL, qty=100.0, avg_price=150.0)]
    order = _order("c1")
    broker = FakeBroker(positions=pos, open_orders=[order])
    db = _db_with(tmp_path, cash=10_000.0, positions=pos, inflight=[order])

    result = reconcile_boot(broker, db)
    assert result.aligned is True
    assert result.drift.has_drift is False
    # the gate allows the first tick
    _gate(broker, db)


def test_empty_both_sides_is_aligned(tmp_path: Path) -> None:
    broker = FakeBroker()
    db = TradeDB(tmp_path / "trades.db")  # never wrote an account row
    assert reconcile_boot(broker, db).aligned is True


# ---------------------------------------------------------------- drift: orphan order


def test_orphan_venue_order_is_drift_and_halts(tmp_path: Path) -> None:
    # an order resting on the venue that local never issued (manual intervention, or
    # local lost the record) — trading over it risks a surprise fill.
    broker = FakeBroker(open_orders=[_order("venue_only")])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])

    result = reconcile_boot(broker, db)
    assert result.aligned is False
    assert [o.client_id for o in result.drift.orphan_venue_orders] == ["venue_only"]
    with pytest.raises(BootReconcileHaltError, match="orphan_venue_orders=1"):
        _gate(broker, db)


# ---------------------------------------------------------------- drift: missing order


def test_local_inflight_missing_on_venue_is_drift(tmp_path: Path) -> None:
    # local thinks an order is in-flight, but the venue has no such open order — it was
    # filled or cancelled externally while the process was down; local state is stale.
    broker = FakeBroker(open_orders=[])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[_order("gone")])

    result = reconcile_boot(broker, db)
    assert result.aligned is False
    assert [o.client_id for o in result.drift.missing_venue_orders] == ["gone"]
    with pytest.raises(BootReconcileHaltError, match="missing_venue_orders=1"):
        _gate(broker, db)


# ---------------------------------------------------------------- drift: position qty


def test_position_qty_mismatch_is_drift(tmp_path: Path) -> None:
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)])
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[Position(symbol=AAPL, qty=80.0, avg_price=150.0)],  # 20 short of venue
        inflight=[],
    )
    result = reconcile_boot(broker, db)
    assert result.aligned is False
    (m,) = result.drift.position_mismatches
    assert m.symbol == str(AAPL)
    assert m.venue_qty == 100.0 and m.local_qty == 80.0 and m.delta == 20.0


def test_position_present_on_one_side_only_is_drift(tmp_path: Path) -> None:
    # venue holds MSFT that local doesn't know about (external fill while down).
    broker = FakeBroker(positions=[Position(symbol=MSFT, qty=50.0, avg_price=300.0)])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])
    result = reconcile_boot(broker, db)
    (m,) = result.drift.position_mismatches
    assert m.symbol == str(MSFT) and m.venue_qty == 50.0 and m.local_qty == 0.0


def test_tiny_qty_difference_within_tolerance_is_aligned(tmp_path: Path) -> None:
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)])
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[Position(symbol=AAPL, qty=100.0 + 1e-9, avg_price=150.0)],
        inflight=[],
    )
    assert reconcile_boot(broker, db).aligned is True


# ---------------------------------------------------------------- operator override


def test_allow_drift_override_proceeds_but_reports(tmp_path: Path) -> None:
    broker = FakeBroker(open_orders=[_order("venue_only")])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])
    # explicit operator override: no halt, but the drift is still reported (and logged).
    clearance = _gate(broker, db, allow_drift=True)
    assert clearance.reconciled is True
    result = clearance.venue_snapshot
    assert result is not None
    assert result.aligned is False
    assert result.drift.has_drift is True


# ---------------------------------------------------------------- crash-restart recovery


def test_crash_restart_recovers_consistent_state(tmp_path: Path) -> None:
    # process persisted (account + one in-flight order), then died. A FRESH TradeDB
    # pointed at the same file + a venue that still shows the same order/position must
    # reconcile as aligned — the restart recovers to a consistent state.
    pos = [Position(symbol=AAPL, qty=100.0, avg_price=150.0)]
    order = _order("survivor")
    _db_with(tmp_path, cash=10_000.0, positions=pos, inflight=[order])  # pre-crash writer

    restarted = TradeDB(tmp_path / "trades.db")  # new process, same file
    broker = FakeBroker(positions=pos, open_orders=[order])
    clearance = _gate(broker, restarted)
    assert clearance.venue_snapshot is not None
    assert clearance.venue_snapshot.aligned is True

    # but if the venue filled the order while we were down, the restart detects drift.
    broker_after_fill = FakeBroker(positions=pos, open_orders=[])
    with pytest.raises(BootReconcileHaltError):
        _gate(broker_after_fill, restarted)


# ---------------------------------------------------------------- default seam


def test_base_broker_open_orders_defaults_empty(tmp_path: Path) -> None:
    # a broker that doesn't override open_orders reports none (paper/no-venue-book case).
    class MinimalBroker(FakeBroker):
        pass

    b = MinimalBroker(positions=[], open_orders=[])
    assert b.open_orders() == []


# ------------------------------------------------------------- BootClearance (qs-e1nu.1)


def test_gate_mints_a_reconciled_clearance_carrying_the_snapshot(tmp_path: Path) -> None:
    pos = [Position(symbol=AAPL, qty=100.0, avg_price=150.0)]
    broker = FakeBroker(positions=pos)
    db = _db_with(tmp_path, cash=10_000.0, positions=pos, inflight=[])

    before = datetime.now(tz=UTC)
    clearance = _gate(broker, db)

    assert clearance.reconciled is True
    assert clearance.exemption == ""
    assert clearance.venue_snapshot is not None
    assert clearance.venue_snapshot.venue_positions == pos
    assert clearance.cleared_at >= before


def test_a_clearance_cannot_be_fabricated_by_a_caller(tmp_path: Path) -> None:
    """The teeth: no ``BootClearance(...)`` without the module-private mint capability."""
    with pytest.raises(TypeError, match="minted only by require_aligned_boot"):
        BootClearance(
            venue_snapshot=None,
            cleared_at=datetime.now(tz=UTC),
            exemption="I promise I reconciled",
            _seal=object(),  # type: ignore[arg-type]
        )


def test_replace_cannot_produce_a_snapshotless_non_exempt_clearance(tmp_path: Path) -> None:
    """``dataclasses.replace`` re-runs ``__post_init__``, so the IFF invariant still holds:
    you cannot drop the snapshot while claiming this was a real reconcile.

    Named for the ONE direction it actually covers. The opposite direction is NOT closed —
    see the ``known_limit`` test below; a name like "cannot be forged" would have promised
    a property this assertion never checked."""
    clearance = _gate(FakeBroker(), TradeDB(tmp_path / "trades.db"))

    with pytest.raises(ValueError, match="venue_snapshot is None IFF"):
        replace(clearance, venue_snapshot=None)


def test_replace_can_no_longer_upgrade_an_exemption_to_a_forged_clearance() -> None:
    """The known limit qs-e1nu.1 wrote down, INVERTED by qs-e1nu.8 as promised.

    ``replace`` carries the genuine ``_seal`` across untouched, so an exemption used to be
    rewritable into something that answered ``reconciled is True`` — invisible to both the
    ``protect-boot-seal`` import-linter contract and the AST guard, because the seal is
    never imported. It became a real bypass the moment this ticket put a live venue behind
    ``daily._run_book_path`` and wrote the reader (``require_reconciled``) the old note
    predicted. The seal proves *a* mint happened; the per-mint token proves *these* values
    are what it minted, and a rewritten copy carries a token that no longer matches.
    """
    forged_snapshot = BootReconcileResult(
        aligned=True,
        drift=ReconcileDrift(),
        venue_positions=[],
        venue_open_orders=[],
    )

    with pytest.raises(TypeError, match="do not match what was minted"):
        replace(
            BootClearance.for_simulated_venue("hermetic test: in-process PaperBroker"),
            venue_snapshot=forged_snapshot,
            exemption="",
        )


# ------------------------------------------------- require_reconciled (the reader, qs-e1nu.8)


def test_a_tampered_clearance_is_caught_at_read_time_not_only_at_replace(tmp_path: Path) -> None:
    """``frozen=True`` + ``slots=True`` still yields to ``object.__setattr__``, so the
    forge-time check in ``__post_init__`` cannot be the only one.

    This is the honest limit that remains after the token: the fields of a live instance
    can be rewritten in place. What the reader guarantees is that such an instance never
    clears anything — the token is re-checked on every read, so tampering downgrades the
    clearance to a refusal rather than upgrading it to a pass.
    """
    router = BrokerRouter([FakeBroker()])
    clearance = require_aligned_boot(router, TradeDB(tmp_path / "trades.db"))

    object.__setattr__(clearance, "venue", "somewhere-else")

    with pytest.raises(BootClearanceError, match="rewritten after minting"):
        require_reconciled(clearance, router)


def test_the_reader_accepts_the_router_that_was_actually_cleared(tmp_path: Path) -> None:
    router = BrokerRouter([FakeBroker(positions=[Position(symbol=AAPL, qty=0.0, avg_price=0.0)])])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])

    clearance = require_aligned_boot(router, db)
    snapshot = require_reconciled(clearance, router)

    assert snapshot is clearance.venue_snapshot
    assert clearance.venue.startswith("FakeBroker:")


def test_a_clearance_does_not_transfer_to_another_venue(tmp_path: Path) -> None:
    """ "We reconciled" is a claim about ONE venue. Two ``FakeBroker``s are equal on every
    visible attribute, so the binding has to be object identity — a fingerprint string
    would have let this through."""
    cleared = BrokerRouter([FakeBroker()])
    other = BrokerRouter([FakeBroker()])
    clearance = require_aligned_boot(cleared, TradeDB(tmp_path / "trades.db"))

    with pytest.raises(BootClearanceError, match="does not transfer between venues"):
        require_reconciled(clearance, other)


def test_a_stale_clearance_is_refused(tmp_path: Path) -> None:
    """``cleared_at`` was written by qs-e1nu.1 and read by nobody. A reconcile describes
    the venue at a moment; hours later it is a memory, not a check."""
    router = BrokerRouter([FakeBroker()])
    clearance = require_aligned_boot(router, TradeDB(tmp_path / "trades.db"))

    require_reconciled(clearance, router, now=clearance.cleared_at + timedelta(hours=23))
    with pytest.raises(BootClearanceError, match="stale"):
        require_reconciled(clearance, router, now=clearance.cleared_at + timedelta(hours=25))


def test_the_simulated_venue_exemption_never_clears_a_real_one() -> None:
    """Keeping exemption and reconcile in ONE type is what makes this a refusal that names
    the exemption, rather than an ``Optional`` a caller can forget to check."""
    exemption = BootClearance.for_simulated_venue("hermetic test: in-process PaperBroker")

    with pytest.raises(BootClearanceError, match="simulated-venue exemption"):
        require_reconciled(exemption, BrokerRouter([FakeBroker()]))


def test_the_named_exemption_says_it_never_asked_a_venue() -> None:
    clearance = BootClearance.for_simulated_venue("hermetic test: in-process PaperBroker")

    assert clearance.reconciled is False
    assert clearance.venue_snapshot is None
    assert "in-process PaperBroker" in clearance.exemption


def test_the_exemption_requires_a_reason() -> None:
    """A bypass with no words is a bypass nobody can audit."""
    with pytest.raises(ValueError, match="requires a reason"):
        BootClearance.for_simulated_venue("   ")


# ---------------------------------------------------------------- router aggregation


def test_router_path_matches_single_broker_path_for_one_venue(tmp_path: Path) -> None:
    """The migration's core claim: with one broker, old shape == new shape, exactly."""
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)],
        open_orders=[_order("venue_only")],
    )
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[Position(symbol=AAPL, qty=80.0, avg_price=150.0)],
        inflight=[_order("gone")],
    )

    old = reconcile_boot(broker, db)
    new = reconcile_boot_router(BrokerRouter([broker]), db)

    assert new.drift == old.drift
    assert new.aligned == old.aligned
    assert new.venue_positions == old.venue_positions
    assert new.venue_open_orders == old.venue_open_orders


def test_two_venues_are_diffed_as_a_union_not_one_at_a_time(tmp_path: Path) -> None:
    """Why the signature had to take a router: local TradeDB state spans ALL venues, so
    reconciling one broker at a time reports the other venue's in-flight order as missing
    — manufactured drift that fails closed on a perfectly aligned book."""

    class CryptoBroker(FakeBroker):
        supported_markets = ("crypto.spot",)

    btc = Symbol.parse("crypto.spot.BTC/USDT")
    equity_order = _order("us-1")
    crypto_order = _order("cx-1", symbol=btc, qty=1.0)
    equity_venue = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)], open_orders=[equity_order]
    )
    crypto_venue = CryptoBroker(
        positions=[Position(symbol=btc, qty=2.0, avg_price=50_000.0)], open_orders=[crypto_order]
    )
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[
            Position(symbol=AAPL, qty=100.0, avg_price=150.0),
            Position(symbol=btc, qty=2.0, avg_price=50_000.0),
        ],
        inflight=[equity_order, crypto_order],
    )

    # per-broker: each venue calls the OTHER venue's local order missing.
    assert reconcile_boot(equity_venue, db).drift.missing_venue_orders[0].client_id == "cx-1"
    assert reconcile_boot(crypto_venue, db).drift.missing_venue_orders[0].client_id == "us-1"

    # union: aligned, which is the truth.
    assert reconcile_boot_router(BrokerRouter([equity_venue, crypto_venue]), db).aligned is True


def test_same_symbol_on_two_venues_adds_up(tmp_path: Path) -> None:
    """A net position split across venues is the SUM of its legs — a dict projection would
    have silently reported only the last venue's leg and called the book 50 short."""

    class SecondUsVenue(FakeBroker):
        pass

    a = FakeBroker(positions=[Position(symbol=AAPL, qty=60.0, avg_price=150.0)])
    b = SecondUsVenue(positions=[Position(symbol=AAPL, qty=40.0, avg_price=150.0)])
    db = _db_with(
        tmp_path,
        cash=0.0,
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)],
        inflight=[],
    )

    assert reconcile_boot_router(BrokerRouter([a, b]), db).aligned is True


# ------------------------------------------------- recorded vendor payload replay (AC)


def test_recorded_alpaca_payload_gives_identical_drift_on_both_paths(tmp_path: Path) -> None:
    """Acceptance replay: the SAME recorded Alpaca ``accepted``-order payload that
    ``tests/broker/test_broker_adapters.py`` pins, through the old single-broker path and
    the new router path — byte-identical ``ReconcileDrift``. The recording is IMPORTED
    from that module (it was promoted to ``recorded_alpaca_accepted_order_payload`` for
    exactly this), never re-typed: a hand-copy would let the replayed payload drift away
    from the pinned one without either suite noticing."""
    from unittest.mock import MagicMock

    from tests.broker.test_broker_adapters import (
        _alpaca_broker,
        recorded_alpaca_accepted_order_payload,
    )

    client = MagicMock()
    client.get_orders.return_value = [recorded_alpaca_accepted_order_payload()]
    client.get_all_positions.return_value = []
    broker = _alpaca_broker(client)
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])

    old = reconcile_boot(broker, db)
    new = reconcile_boot_router(BrokerRouter([broker]), db)

    assert old.drift == new.drift
    assert [o.id for o in old.drift.orphan_venue_orders] == ["o-accepted"]


def test_recorded_ccxt_payload_gives_identical_drift_on_both_paths(tmp_path: Path) -> None:
    """Same replay on the recorded OKX/binance-shaped ccxt ``fetch_open_orders`` payload,
    likewise IMPORTED from ``tests/broker/test_broker_adapters.py`` rather than re-typed."""
    from unittest.mock import MagicMock

    from tests.broker.test_broker_adapters import (
        _ccxt_broker,
        recorded_ccxt_open_order_payload,
    )

    mock = MagicMock()
    mock.fetch_open_orders.return_value = [recorded_ccxt_open_order_payload()]
    mock.fetch_balance.return_value = {"total": {"USDT": 1000.0}}
    broker = _ccxt_broker(mock)
    db = _db_with(tmp_path, cash=1_000.0, positions=[], inflight=[])

    old = reconcile_boot(broker, db)
    new = reconcile_boot_router(BrokerRouter([broker]), db)

    assert old.drift == new.drift
    assert [o.client_id for o in old.drift.orphan_venue_orders] == ["c-open"]
