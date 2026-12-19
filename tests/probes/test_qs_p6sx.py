"""The production write path can send a filled order back to unfilled (qs-p6sx).

When the ticket was filed (main @ e1677319) the repo had two order-persistence mechanisms, and
**only the one nobody uses** is monotonic:

* ``TradeDB.record_submit`` writes ``order_lifecycle`` by ``client_id`` with a rank guard --
  terminal states are frozen, ``filled_qty`` only grows, out-of-order messages are ignored. 19
  tests pin it. Production callers: **0**.
* ``TradeDB.record`` writes ``orders``/``fills`` by ``order_id``, and its
  ``ON CONFLICT(order_id) DO UPDATE SET status=excluded.status`` **overwrites unconditionally**.
  Production callers: ``scheduler/flows/daily.py:1044`` (book rebalance),
  ``execution/heartbeat.py:51`` (heartbeat loop), ``execution/router.py:205`` (kill sweep).

So the _Avoid_ entry of CONTEXT.md "order lifecycle" -- "let a late-arriving OPEN send FILLED
back to unfilled" -- holds verbatim on the only path that actually runs.

**State the scope precisely: this is a latent defect, not a production regression happening
now.** Today no production path calls ``record()`` twice for the same ``order_id`` -- daily and
heartbeat record the order newly created in that tick. For the defect to fire, it takes exactly
the paths this ledger **exists for**: crash replay, boot-reconcile reconciliation, and any
future polling loop that writes back venue status updates. So the criterion is "the ledger must
not be reversible", not "it has already been reversed" -- and this ledger is written precisely
so that it can be trusted after a crash. The consequence is also more than ugly bookkeeping:
``open_orders`` decides the in-flight set by status, and a filled order sent back to OPEN would
be treated by boot-reconcile as a live order still resting on the venue.

The probe does not touch a venue: it feeds two venue messages (FILLED first, then a late OPEN)
in order straight into the production write entry point and asks which one was persisted.

**Fixed**: the guard moved down into ``record()`` itself (``_monotonic_merge``, the same
function as in ``record_submit``), and the three call sites are untouched -- "an out-of-order
venue message must not roll persisted state backwards" is an invariant of this ledger, not a
courtesy each caller has to remember. The xfail has been removed, and the tests below are now
evergreen regression guards.
"""

from __future__ import annotations

from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")

#: The two messages describe the **same order** -- the venue id is ``record``'s idempotency key
#: and client_id is ``record_submit``'s. Both keys are fixed, so the two paths see the same
#: sequence.
_ORDER_ID = "ord-1"
_CLIENT_ID = "live-us.stock.AAPL-1"


def _venue_msg(status: OrderStatus, *, filled: float, price: float | None) -> Order:
    return Order(
        id=_ORDER_ID,
        client_id=_CLIENT_ID,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=status,
        filled_qty=filled,
        avg_fill_price=price,
    )


def _filled_msg() -> Order:
    return _venue_msg(OrderStatus.FILLED, filled=10.0, price=100.0)


def _late_open_msg() -> Order:
    """The ``open`` message of the same order, delivered **after** ``filled`` (reconnect
    replay / out of order)."""
    return _venue_msg(OrderStatus.OPEN, filled=0.0, price=None)


def test_a_late_open_does_not_un_fill_the_orders_journal(tmp_path: Path) -> None:
    """Core contract: no persistence path can roll an order's status backwards -- including the
    one production actually takes."""
    db = TradeDB(tmp_path / "trades.db")

    db.record(_filled_msg())
    db.record(_late_open_msg())

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0
    assert persisted.avg_fill_price == 100.0


def test_a_rejected_message_does_not_donate_its_price_either(tmp_path: Path) -> None:
    """Holding the status but accepting a stale price fools TCA more easily than the original
    defect.

    After a late ``PARTIAL 5@99`` is ruled backwards by the guard, its 99 must be dropped along
    with it -- otherwise what remains is a row that is internally consistent (filled/10) but has
    the wrong fill price, and a consistent row reads like a real execution.
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record(_filled_msg())
    db.record(_venue_msg(OrderStatus.PARTIAL, filled=5.0, price=99.0))

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0
    assert persisted.avg_fill_price == 100.0  # not 99.0


def test_the_lifecycle_journal_refuses_the_same_sequence_positive_control(tmp_path: Path) -> None:
    """Positive control one: this sequence **really is** a regression, and the monotonic guard
    **really does** recognize it.

    The same two messages through ``record_submit`` -- the guard is there, FILLED holds. Without
    this, the red above might only be because the sequence I built is not a regression at all
    (the lesson of qs-ge8a).
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record_submit(_filled_msg())
    db.record_submit(_late_open_msg())

    assert db.status_of(_CLIENT_ID) == OrderStatus.FILLED


def test_record_still_advances_a_forward_transition_positive_control(tmp_path: Path) -> None:
    """Positive control two, pinning **the other side**: the guard is not "stop updating status".

    A gate that freezes every update would turn the one above green just the same, and would
    leave the ``orders`` table stuck on the first message forever. A forward advance must still
    be persisted as usual.
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record(_venue_msg(OrderStatus.OPEN, filled=0.0, price=None))
    db.record(_filled_msg())

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0


def test_the_live_heartbeat_journals_through_record_positive_control(tmp_path: Path) -> None:
    """Positive control three, pinning the **location**: the rows in the ``orders`` table are
    exactly what ``record`` writes on the production path.

    Without this, the claim above might be accusing a method nobody calls. Here the real
    ``LiveHeartbeat.run_once`` runs (PaperBroker, offline), and the row it persists is the very
    row overwritten by that ``ON CONFLICT``.
    """
    from quant.broker.paper import PaperBroker
    from quant.execution.boot_reconcile import BootClearance
    from quant.execution.engine import LiveEngine
    from quant.execution.heartbeat import LiveHeartbeat
    from quant.execution.risk import RiskManager
    from quant.execution.router import BrokerRouter

    db = TradeDB(tmp_path / "trades.db")
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("hermetic probe: in-process PaperBroker"),
    )

    result = LiveHeartbeat(engine, db).run_once({AAPL: 100.0}, {AAPL: 0.10})

    (submitted,) = result.submitted
    assert [o.id for o in db.orders()] == [submitted.id]
