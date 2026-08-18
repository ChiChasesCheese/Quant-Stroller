"""TradeDB — sqlite persistence for orders/fills (freqtrade persistence analog).

Not a second OMS: records what already passed LiveEngine → BrokerRouter.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _filled(order_id: str = "ord-1") -> Order:
    return Order(
        id=order_id,
        client_id="live-us.stock.AAPL",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=OrderStatus.FILLED,
        filled_qty=10.0,
        avg_fill_price=100.0,
    )


def test_record_order_and_fill_roundtrip(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    order = _filled()
    db.record(order)

    orders = db.orders()
    fills = db.fills()
    assert len(orders) == 1
    assert orders[0].id == "ord-1"
    assert orders[0].status == OrderStatus.FILLED
    assert len(fills) == 1
    assert fills[0].order_id == "ord-1"
    assert fills[0].qty == 10.0
    assert fills[0].price == 100.0
    assert fills[0].symbol == str(AAPL)


def test_record_is_idempotent_on_order_id(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    order = _filled()
    db.record(order)
    db.record(order)  # replay
    assert len(db.orders()) == 1
    assert len(db.fills()) == 1


# ---- qs-p6sx: the orders journal is monotonic too (not just order_lifecycle) --------


def _msg(status: OrderStatus, *, filled: float, price: float | None, oid: str = "ord-1") -> Order:
    """One venue message about order ``oid`` — ``record``'s idempotency key."""
    return Order(
        id=oid,
        client_id="live-us.stock.AAPL",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=status,
        filled_qty=filled,
        avg_fill_price=price,
    )


def test_record_first_terminal_wins_over_a_later_terminal(tmp_path: Path) -> None:
    """The record_submit rule (test_first_terminal_wins_over_later_terminal) now holds
    on the journal production actually writes to."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_msg(OrderStatus.FILLED, filled=10.0, price=100.0))
    db.record(_msg(OrderStatus.CANCELED, filled=0.0, price=None))  # spurious late cancel

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED


def test_record_freezes_the_fill_price_once_terminal(tmp_path: Path) -> None:
    """A re-delivered terminal carrying a DIFFERENT price does not overwrite an executed
    one. Same call already made for status ("first terminal wins") and for
    record_submit's updated_at: after a terminal, the row is done. A venue re-pricing a
    fill is a correction, and a correction that silently overwrites an executed price is
    what a journal must not do."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_msg(OrderStatus.FILLED, filled=10.0, price=100.0))
    db.record(_msg(OrderStatus.FILLED, filled=10.0, price=101.0))

    (persisted,) = db.orders()
    assert persisted.avg_fill_price == 100.0


def test_record_still_takes_the_price_of_a_forward_message(tmp_path: Path) -> None:
    """The other side of the same rule: PARTIAL -> FILLED must adopt the final average,
    or "freeze the price" degrades into "never learn the fill price"."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_msg(OrderStatus.PARTIAL, filled=5.0, price=100.0))
    db.record(_msg(OrderStatus.FILLED, filled=10.0, price=101.0))

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0
    assert persisted.avg_fill_price == 101.0


def test_record_does_not_write_a_fill_for_an_order_it_ruled_canceled(tmp_path: Path) -> None:
    """The fills row follows the MERGED status, not the message's own.

    The now-retired resident position keeper (PositionKeeper.sync_from_trade_db,
    qs-lve.14, retired qs-6yyk.16) used to rebuild the whole book from fills() on
    crash recovery, so a fill row contradicting its own orders row would have
    resurrected a position for an order this journal says was canceled — this is
    the journal's own invariant, kept regardless of who reads fills() next."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_msg(OrderStatus.CANCELED, filled=0.0, price=None))
    db.record(_msg(OrderStatus.FILLED, filled=10.0, price=100.0))  # late, loses to CANCELED

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.CANCELED
    assert db.fills() == []


def test_record_submit_also_refuses_a_stale_price(tmp_path: Path) -> None:
    """qs-p6sx: both journals share _monotonic_merge, so neither can be talked into a
    stale price while the other refuses — one message, one answer."""
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("c1", OrderStatus.FILLED, filled=10.0, price=100.0))
    db.record_submit(_lc("c1", OrderStatus.PARTIAL, filled=5.0, price=99.0))

    with sqlite3.connect(db.path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT status, avg_fill_price FROM order_lifecycle WHERE client_id = ?", ("c1",)
        ).fetchone()
    assert row["status"] == OrderStatus.FILLED.value
    assert row["avg_fill_price"] == 100.0


def test_skips_unfilled_without_broker_id(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    pending = Order(
        client_id="x",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=1.0,
        status=OrderStatus.PENDING,
    )
    db.record(pending)
    assert db.orders() == []
    assert db.fills() == []


def test_account_snapshot_roundtrip(tmp_path: Path) -> None:
    """qs-1kr: save_account/load_account carry cash + positions across a fresh
    TradeDB instance — the persistence a scheduled daily_flow(book=) call needs
    since each Prefect invocation otherwise starts a brand-new in-memory broker."""
    db = TradeDB(tmp_path / "trades.db")
    positions = [
        Position(symbol=AAPL, qty=100.0, avg_price=150.0, market_price=155.0),
        Position(symbol=MSFT, qty=-50.0, avg_price=300.0, market_price=None),
    ]
    db.save_account(87_500.0, positions)

    # A fresh TradeDB instance pointed at the same file sees the same snapshot
    # (this is exactly what a NEW Prefect flow-run process does each day).
    reloaded = TradeDB(tmp_path / "trades.db")
    got = reloaded.load_account()
    assert got is not None
    cash, pos = got
    assert cash == 87_500.0
    assert len(pos) == 2
    by_symbol = {str(p.symbol): p for p in pos}
    assert by_symbol[str(AAPL)].qty == 100.0
    assert by_symbol[str(AAPL)].avg_price == 150.0
    assert by_symbol[str(AAPL)].market_price == 155.0
    assert by_symbol[str(MSFT)].qty == -50.0
    assert by_symbol[str(MSFT)].market_price is None


def test_account_snapshot_never_saved_returns_none(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    assert db.load_account() is None


def test_account_snapshot_save_is_idempotent_overwrite(tmp_path: Path) -> None:
    """Each save fully replaces the prior snapshot (single row) — no accumulation,
    no need to replay every historical fill to reconstruct current state."""
    db = TradeDB(tmp_path / "trades.db")
    db.save_account(100_000.0, [Position(symbol=AAPL, qty=10.0, avg_price=100.0)])
    db.save_account(99_000.0, [Position(symbol=AAPL, qty=20.0, avg_price=105.0)])

    cash, pos = db.load_account()  # type: ignore[misc]
    assert cash == 99_000.0
    assert len(pos) == 1
    assert pos[0].qty == 20.0


# --- qs-lve.5: order-lifecycle journal (client_id keyed) + idempotent recovery ---


def _submitted(
    client_id: str = "live-AAPL-1",
    order_id: str | None = None,
    status: OrderStatus = OrderStatus.SUBMITTED,
) -> Order:
    return Order(
        id=order_id,
        client_id=client_id,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=status,
    )


def test_record_submit_is_known_and_recovers_open_order(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted())  # pre-ack: no venue order_id yet
    assert db.is_recorded("live-AAPL-1")
    assert not db.is_recorded("never-sent")

    # crash → a fresh TradeDB on the same file (what a restarted process sees)
    reopened = TradeDB(tmp_path / "t.db")
    opens = reopened.open_orders()
    assert len(opens) == 1
    assert opens[0].client_id == "live-AAPL-1"
    assert opens[0].status == OrderStatus.SUBMITTED
    # still known after restart → a replay must NOT double-submit
    assert reopened.is_recorded("live-AAPL-1")


def test_record_submit_idempotent_on_client_id(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted())
    db.record_submit(_submitted())  # replay
    assert len(db.open_orders()) == 1


def test_lifecycle_update_to_terminal_leaves_open_set(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted())
    assert len(db.open_orders()) == 1
    # same client_id transitions to FILLED (venue id now known) → no longer open
    db.record_submit(_submitted(order_id="ord-9", status=OrderStatus.FILLED))
    assert db.open_orders() == []
    # but still known (idempotency holds across the whole lifecycle)
    assert db.is_recorded("live-AAPL-1")


def test_open_orders_keeps_venue_id_across_a_later_null_update(tmp_path: Path) -> None:
    # once the venue order_id is known it must not be lost by a later update
    # that happens to carry no id (COALESCE, not overwrite-with-null).
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted(order_id="ord-2", status=OrderStatus.OPEN))
    db.record_submit(_submitted(order_id=None, status=OrderStatus.PARTIAL))
    got = db.open_orders()[0]
    assert got.id == "ord-2"
    assert got.status == OrderStatus.PARTIAL


def test_record_submit_does_not_disturb_orders_and_fills(tmp_path: Path) -> None:
    # the lifecycle journal is separate from record()'s fills/orders tables.
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted())
    assert db.orders() == []
    assert db.fills() == []


# ---- qs-lve.5: monotonic order state machine + idempotent crash replay ---------


def _lc(
    client_id: str,
    status: OrderStatus,
    *,
    filled: float = 0.0,
    oid: str | None = None,
    price: float | None = None,
):
    """A lifecycle order snapshot keyed by client_id."""
    return Order(
        id=oid,
        client_id=client_id,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=10.0,
        limit_price=100.0,
        status=status,
        filled_qty=filled,
        avg_fill_price=price,
    )


def test_status_advances_through_the_lifecycle(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    for st, fill in [
        (OrderStatus.SUBMITTED, 0.0),
        (OrderStatus.OPEN, 0.0),
        (OrderStatus.PARTIAL, 4.0),
        (OrderStatus.FILLED, 10.0),
    ]:
        db.record_submit(_lc("c1", st, filled=fill))
    assert db.status_of("c1") == OrderStatus.FILLED
    assert db.open_orders() == []  # terminal drops out of in-flight


def test_out_of_order_open_after_filled_does_not_regress(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("c1", OrderStatus.FILLED, filled=10.0))
    # a delayed OPEN message arrives late — must NOT un-fill the order
    db.record_submit(_lc("c1", OrderStatus.OPEN, filled=0.0))
    assert db.status_of("c1") == OrderStatus.FILLED  # not un-filled by the late OPEN


def test_filled_qty_is_monotonic(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("c1", OrderStatus.PARTIAL, filled=6.0))
    db.record_submit(_lc("c1", OrderStatus.PARTIAL, filled=3.0))  # re-delivered, smaller
    (o,) = [o for o in db.open_orders() if o.client_id == "c1"]
    assert o.filled_qty == 6.0  # never shrank


def test_first_terminal_wins_over_later_terminal(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("c1", OrderStatus.FILLED, filled=10.0))
    db.record_submit(_lc("c1", OrderStatus.CANCELED))  # spurious late cancel
    assert db.status_of("c1") == OrderStatus.FILLED


def test_rejected_and_canceled_are_terminal(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("rej", OrderStatus.SUBMITTED))
    db.record_submit(_lc("rej", OrderStatus.REJECTED))
    db.record_submit(_lc("can", OrderStatus.OPEN))
    db.record_submit(_lc("can", OrderStatus.CANCELED))
    assert db.status_of("rej") == OrderStatus.REJECTED
    assert db.status_of("can") == OrderStatus.CANCELED
    assert db.open_orders() == []  # both terminal


def test_expired_is_terminal_and_distinct_from_canceled(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("exp", OrderStatus.OPEN))
    db.record_submit(_lc("exp", OrderStatus.EXPIRED))
    assert db.status_of("exp") == OrderStatus.EXPIRED
    assert db.open_orders() == []  # terminal, drops out of the in-flight set
    # a later spurious CANCELED must not overwrite the terminal EXPIRED record
    db.record_submit(_lc("exp", OrderStatus.CANCELED))
    assert db.status_of("exp") == OrderStatus.EXPIRED


def test_open_orders_lists_only_in_flight(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_lc("open1", OrderStatus.OPEN))
    db.record_submit(_lc("part1", OrderStatus.PARTIAL, filled=2.0))
    db.record_submit(_lc("done1", OrderStatus.FILLED, filled=10.0))
    inflight = {o.client_id for o in db.open_orders()}
    assert inflight == {"open1", "part1"}


def test_idempotent_replay_never_double_records(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    o = _lc("c1", OrderStatus.SUBMITTED)
    db.record_submit(o)
    # a crash-replay re-submits the SAME client_id — is_recorded dedups, one row only
    assert db.is_recorded("c1") is True
    db.record_submit(o)
    assert len([x for x in db.open_orders() if x.client_id == "c1"]) == 1


def test_crash_restart_recovers_in_flight_state(tmp_path: Path) -> None:
    # process journaled an in-flight order then died.
    TradeDB(tmp_path / "t.db").record_submit(_lc("c1", OrderStatus.OPEN, oid="venue-9"))
    # a fresh process (new TradeDB, same file) recovers the in-flight order to reconcile,
    # and knows not to re-submit it (is_recorded).
    restarted = TradeDB(tmp_path / "t.db")
    (recovered,) = restarted.open_orders()
    assert recovered.client_id == "c1" and recovered.status == OrderStatus.OPEN
    assert recovered.id == "venue-9"
    assert restarted.is_recorded("c1") is True


# ---- qs-offm: book attribution column (orders + order_lifecycle) ---------------


def test_fresh_db_has_book_column_on_both_tables(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    with sqlite3.connect(db.path) as conn:
        orders_cols = {r[1] for r in conn.execute("PRAGMA table_info(orders)")}
        lifecycle_cols = {r[1] for r in conn.execute("PRAGMA table_info(order_lifecycle)")}
    assert "book" in orders_cols
    assert "book" in lifecycle_cols


def test_record_persists_book_and_book_of_reads_it_back(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record(_filled(), book="us_diversified")
    assert db.book_of("ord-1") == "us_diversified"


def test_record_without_book_leaves_it_unattributed(tmp_path: Path) -> None:
    """A caller that genuinely doesn't know its book (e.g. the generic
    LiveHeartbeat loop) must not get a fabricated default -- None is honest."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_filled())
    assert db.book_of("ord-1") is None


def test_book_of_unknown_order_id_is_none(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    assert db.book_of("never-recorded") is None


def test_record_replay_without_book_does_not_blank_out_prior_attribution(
    tmp_path: Path,
) -> None:
    """A later status-only update (replay, or a caller that only has the order,
    not the book) must not erase attribution a prior call already established."""
    db = TradeDB(tmp_path / "t.db")
    db.record(_filled(), book="us_diversified")
    db.record(_filled())  # replay carrying no book
    assert db.book_of("ord-1") == "us_diversified"


def test_record_lifecycle_persists_book(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted(), book="us_diversified")
    with sqlite3.connect(db.path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT book FROM order_lifecycle WHERE client_id = ?", ("live-AAPL-1",)
        ).fetchone()
    assert row["book"] == "us_diversified"


def test_record_lifecycle_replay_without_book_keeps_prior_attribution(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "t.db")
    db.record_submit(_submitted(), book="us_diversified")
    db.record_submit(_submitted(order_id="ord-9", status=OrderStatus.FILLED))  # no book
    with sqlite3.connect(db.path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT book FROM order_lifecycle WHERE client_id = ?", ("live-AAPL-1",)
        ).fetchone()
    assert row["book"] == "us_diversified"


def test_book_column_migration_from_pre_book_schema(tmp_path: Path) -> None:
    """A DB file created before qs-offm has no ``book`` column at all -- opening it
    with the current TradeDB must migrate in place (ALTER TABLE ADD COLUMN), not
    crash, and pre-existing rows come back with book=None (honest: unknown)."""
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE orders (
                order_id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                type TEXT NOT NULL,
                qty REAL NOT NULL,
                status TEXT NOT NULL,
                filled_qty REAL NOT NULL,
                avg_fill_price REAL,
                created_at TEXT
            );
            CREATE TABLE order_lifecycle (
                client_id TEXT PRIMARY KEY,
                order_id TEXT,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                type TEXT NOT NULL,
                qty REAL NOT NULL,
                status TEXT NOT NULL,
                filled_qty REAL NOT NULL,
                avg_fill_price REAL,
                limit_price REAL,
                created_at TEXT,
                updated_at TEXT
            );
            """
        )
        conn.execute(
            "INSERT INTO orders (order_id, client_id, symbol, side, type, qty, status, "
            "filled_qty, avg_fill_price, created_at) VALUES "
            "('legacy-1', 'live-us.stock.AAPL', 'us.stock.AAPL', 'buy', 'market', 10.0, "
            "'filled', 10.0, 100.0, NULL)"
        )
        conn.commit()

    db = TradeDB(path)  # must not raise -- migrates in place
    assert db.book_of("legacy-1") is None  # pre-existing row: honest "unknown"
    orders = db.orders()
    assert len(orders) == 1
    assert orders[0].id == "legacy-1"  # old row still readable

    # and the migrated DB now accepts book-attributed writes going forward
    db.record(_filled(order_id="new-1"), book="us_diversified")
    assert db.book_of("new-1") == "us_diversified"


# --------------------------------------- open_orders book filter (qs-e1nu.8, on qs-offm)


def test_open_orders_book_filter_keeps_my_book_and_every_unattributed_row(
    tmp_path: Path,
) -> None:
    """qs-offm gave the schema a ``book`` column but no read-side filter, so two books
    pointed at one sqlite file read each other's in-flight orders as their own drift —
    a false boot-reconcile HALT every tick, for both of them.

    NULL rows stay IN, and that is the load-bearing half. qs-offm's ruling was that NULL
    is the honest representation of "no attribution" (a pre-migration row, or a generic
    driver like ``LiveHeartbeat`` that does not know its book). A plain ``book = ?``
    would hide exactly the rows most likely to be a genuine orphan — narrowing the input
    of a gate whose entire job is paranoia. Filtering another book's order IN is safe;
    filtering an unowned one OUT is not.
    """
    db = TradeDB(tmp_path / "shared.db")
    db.record_submit(_submitted("a1"), book="book_a")
    db.record_submit(_submitted("b1"), book="book_b")
    db.record_submit(_submitted("legacy"))  # no attribution

    assert {o.client_id for o in db.open_orders(book="book_b")} == {"b1", "legacy"}
    assert {o.client_id for o in db.open_orders(book="book_a")} == {"a1", "legacy"}
    assert {o.client_id for o in db.open_orders()} == {"a1", "b1", "legacy"}


def test_the_book_filter_still_drops_terminal_orders(tmp_path: Path) -> None:
    """The filter narrows by book; it must not widen by status."""
    db = TradeDB(tmp_path / "shared.db")
    db.record_submit(_submitted("live"), book="book_a")
    db.record_submit(_lc("done", OrderStatus.FILLED, filled=10.0, price=100.0), book="book_a")

    assert [o.client_id for o in db.open_orders(book="book_a")] == ["live"]
