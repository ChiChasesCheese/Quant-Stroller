"""TradeDB — sqlite journal for orders/fills (freqtrade ``persistence`` analog).

This is **not** a second OMS. Orders still flow exclusively through
``LiveEngine.tick`` → ``BrokerRouter`` → ``BaseBroker``. TradeDB only
persists what already executed, so a crash can be audited / replayed
idempotently (primary key = broker ``order.id``).

Experiment ledger stays separate: ledger = research verdicts; TradeDB = fills.

``save_account``/``load_account`` (qs-1kr) additionally persist a single
(cash, positions) account snapshot — the book-level ledger a scheduled
``daily_flow(book=...)`` call needs so a fresh ``PaperBroker`` each Prefect
invocation does not lose yesterday's holdings. One row, upsert-only: each save
fully replaces the prior snapshot with the CURRENT true post-tick state, so it
is idempotent by construction (not by fill-level replay/dedup) and independent
of how the cost model evolves (qs-6b3's fees are already netted into ``cash``).

``save_equity_point``/``load_equity_curve`` (qs-84th) persist the book's
realized equity, one row per tick timestamp. qs-1kr's account snapshot alone
gives every fresh ``daily_flow(book=..., trade_db_path=...)`` call a
single-point equity series (today's number, no history), so
``MaxDrawdownStop``'s ``lookback`` window can never see real cross-day
drawdown — ProtectionManager was wired into the call chain (qs-jl1) but
functionally inert for the persisted book path. This closes that gap: the
caller loads the curve before a tick (causal — excludes this tick's own
outcome) and appends the post-tick point after, mirroring how
``papertrack.track._replay`` builds its in-process equity history.

``book`` column on ``orders``/``order_lifecycle`` (qs-offm, closing qs-p8js Q4):
before this, "book attribution" was purely the external convention of which
sqlite *file* a caller pointed ``trade_db_path`` at — nothing inside the DB
recorded it, so two books accidentally sharing a path were indistinguishable
at the schema level. ``record``/``record_submit`` now take an optional
``book=`` that lands in a plain nullable TEXT column: nullable because a
pre-migration row (or a caller that genuinely doesn't know its book —
``LiveHeartbeat``'s generic tick loop, e.g.) has no attribution, and NULL is
the honest representation of that, not an empty-string lie. Existing DB files
predate the column, so ``__init__`` runs a one-time ``ALTER TABLE ... ADD
COLUMN`` migration (see ``_ensure_book_column``) — cheap on sqlite and
non-destructive, versus a read-time compatibility branch that would have to
special-case every query site instead of once at open time.

Linking a persisted ``Order``/fill back to the *decision* that produced it
(``quant.experiment.decision_sequence.DecisionSequence``, qs-x8s7's replay/
compare tool) is explicitly NOT done here — qs-x8s7 is a research-side pure
function over historical panels, not an execution-side persistence concern,
and coupling them would make TradeDB depend on research replay determinism.
Left as a follow-up ticket if ever needed, not silently bundled into ``book``.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType, Position


@dataclass(frozen=True)
class FillRecord:
    """One fill row projected from a FILLED order."""

    fill_id: str
    order_id: str
    symbol: str
    side: str
    qty: float
    price: float
    created_at: str | None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    type TEXT NOT NULL,
    qty REAL NOT NULL,
    status TEXT NOT NULL,
    filled_qty REAL NOT NULL,
    avg_fill_price REAL,
    created_at TEXT,
    book TEXT
);
CREATE TABLE IF NOT EXISTS fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    price REAL NOT NULL,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS account_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    cash REAL NOT NULL,
    positions_json TEXT NOT NULL,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS equity_curve (
    ts TEXT PRIMARY KEY,
    equity REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS order_lifecycle (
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
    updated_at TEXT,
    book TEXT
);
"""

# Tables/columns added after the original schema — a DB file created before qs-offm
# has ``CREATE TABLE IF NOT EXISTS`` no-op past it, so the column never appears without
# an explicit migration. (order_id, client_id) pairs each column with the table whose
# PRAGMA table_info() must be checked.
_BOOK_COLUMN_TABLES: tuple[str, ...] = ("orders", "order_lifecycle")

# Terminal order states — an order in one of these is no longer in-flight, so it
# drops out of ``open_orders`` (recovery / reconciliation only cares about live ones).
_TERMINAL_STATUS: tuple[str, ...] = (
    OrderStatus.FILLED.value,
    OrderStatus.CANCELED.value,
    OrderStatus.REJECTED.value,
    OrderStatus.EXPIRED.value,
)

# Monotonic order-lifecycle rank (qs-lve.5). A durable state machine must not let an
# out-of-order or duplicate venue message REGRESS an order — e.g. a delayed "OPEN"
# arriving after "FILLED" must not un-fill it. Persisted status only ever advances to a
# higher rank; terminal states (rank 4) freeze. Rank ties among terminals keep whichever
# terminal landed first (FILLED never becomes CANCELED and vice-versa).
_STATE_RANK: dict[str, int] = {
    OrderStatus.PENDING.value: 0,
    OrderStatus.SUBMITTED.value: 1,
    OrderStatus.OPEN.value: 2,
    OrderStatus.PARTIAL.value: 3,
    OrderStatus.FILLED.value: 4,
    OrderStatus.CANCELED.value: 4,
    OrderStatus.REJECTED.value: 4,
    OrderStatus.EXPIRED.value: 4,
}


def _monotonic_merge(prior: sqlite3.Row | None, order: Order) -> tuple[str, float, float | None]:
    """What a venue message is allowed to write over an existing journal row.

    Returns ``(status, filled_qty, avg_fill_price)``. Shared by :meth:`TradeDB.record`
    (``orders``, keyed on the venue ``order_id``) and :meth:`TradeDB.record_submit`
    (``order_lifecycle``, keyed on our ``client_id``) so the two journals cannot answer
    the same out-of-order message two different ways — which is exactly what qs-p6sx
    was: the guard existed, but only on the journal no production caller wrote to.
    ``prior`` must expose ``status`` and ``filled_qty``; both call sites' SELECTs do.

    Three rules, and the third is the one that is easy to miss:

    * status only ADVANCES by :data:`_STATE_RANK`, and terminal (rank 4) freezes —
      whichever terminal landed first wins;
    * ``filled_qty`` only GROWS;
    * ``avg_fill_price`` is taken ONLY from a message the row is still open to. A
      message whose status the guard overrode contributes no price, and once the row is
      terminal NO message does. ``None`` means "this message says nothing about price"
      and the caller's ``COALESCE`` keeps what is stored.

    Without that third rule the guard produces something *worse* than the bug it fixes:
    ``FILLED 10@100`` followed by a late ``PARTIAL 5@99`` would leave a row that is
    internally coherent (still filled, still 10) but priced off a stale message — and a
    coherent-looking row reads as a real execution to TCA, where the old incoherent one
    at least announced itself. Freezing price on terminal (rather than only on a
    rank-rejected message) is the same call already made for status and for
    ``record_submit``'s ``updated_at``: after a terminal, this row is done. A venue that
    genuinely re-prices a fill is a correction, and a correction that silently overwrites
    an executed price is exactly what a journal must not do.
    """
    if prior is None:
        return order.status.value, order.filled_qty, order.avg_fill_price
    old_status = str(prior["status"])
    old_rank = _STATE_RANK.get(old_status, 0)
    filled = max(order.filled_qty, float(prior["filled_qty"]))
    if old_rank >= 4:
        return old_status, filled, None  # terminal: first one wins, price frozen too
    if _STATE_RANK.get(order.status.value, 0) < old_rank:
        return old_status, filled, None  # backward (out-of-order) message: ignored whole
    return order.status.value, filled, order.avg_fill_price


class TradeDB:
    """Append-ish sqlite store; ``record`` is idempotent on ``order.id``."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as conn, conn:
            conn.executescript(_SCHEMA)
            self._ensure_book_column(conn)

    def _ensure_book_column(self, conn: sqlite3.Connection) -> None:
        """Additive migration for DB files created before qs-offm's ``book`` column.

        ``CREATE TABLE IF NOT EXISTS`` (above) is a no-op on a table that already
        exists, so a pre-existing file never picks up a schema change that way — an
        explicit ``ALTER TABLE ... ADD COLUMN`` is required. Chosen over a read-time
        compatibility branch (e.g. every SELECT falling back when the column is
        missing): sqlite's ADD COLUMN is O(1) metadata-only (no table rewrite) for a
        nullable column with no default, so paying the migration cost once at open
        time is strictly simpler than re-deriving "is this an old DB?" on every query.
        Existing rows get ``book = NULL`` — an honest "attribution unknown", not a
        fabricated default.
        """
        for table in _BOOK_COLUMN_TABLES:
            cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if "book" not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN book TEXT")

    def _conn(self) -> sqlite3.Connection:
        # Callers wrap with ``closing(...)`` — sqlite3's ``with conn`` only
        # commits/rolls back; it never closes, which would leak handles in a
        # long-running heartbeat loop.
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, order: Order, *, book: str | None = None) -> None:
        """Persist an order; if FILLED with a price, also upsert a fill row.

        Skips orders that never received a broker ``id`` (still pending / rejected
        before venue ack) — nothing durable to journal yet.

        ``book`` (qs-offm) is the caller-supplied book name (e.g. ``BookSpec.name``,
        or ``"kill"`` for a ``BrokerRouter.flatten_all`` sweep) — ``None`` (default)
        leaves it unattributed rather than guessing. On a replay of an already-known
        ``order_id`` the column keeps whichever book was recorded first
        (``COALESCE``): a later status-only update that doesn't pass ``book=`` must
        not blank out attribution a prior call already established.

        MONOTONIC (qs-p6sx): the same :func:`_monotonic_merge` guard
        :meth:`record_submit` applies to ``order_lifecycle`` — status only advances,
        ``filled_qty`` only grows, terminal freezes, and a message the guard overrode
        contributes no ``avg_fill_price``. It lives HERE rather than at the three
        production call sites (``daily``/``heartbeat``/``router``) because "an
        out-of-order venue message cannot regress a persisted order" is an invariant of
        the journal, not a courtesy each caller has to remember; before this, the guard
        existed one table over and every production writer bypassed it. ``created_at``
        becomes ``COALESCE`` for the same reason: a late status-only message carrying
        none must not blank out the creation time an earlier one established.

        The ``fills`` row follows the MERGED status, not the message's own: after a
        terminal CANCELED, a late FILLED is not the order's outcome, and writing its
        fill anyway would leave ``fills`` contradicting ``orders`` — which is not an
        aesthetic problem: the now-retired resident position keeper
        (``PositionKeeper.sync_from_trade_db``, qs-lve.14, retired qs-6yyk.16 — SoT is
        now broker ledger + Nautilus ``Position``, ADR-0010) used to rebuild the whole
        book from ``fills()`` on crash recovery and would have resurrected a position
        for an order this journal says was canceled. Kept as the journal's OWN
        invariant regardless of who reads ``fills()`` next.
        """
        if not order.id:
            return
        created = order.created_at.isoformat() if order.created_at is not None else None
        with closing(self._conn()) as conn, conn:
            prior = conn.execute(
                "SELECT status, filled_qty FROM orders WHERE order_id = ?", (order.id,)
            ).fetchone()
            status, filled, price = _monotonic_merge(prior, order)
            conn.execute(
                """
                INSERT INTO orders (
                    order_id, client_id, symbol, side, type, qty,
                    status, filled_qty, avg_fill_price, created_at, book
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    status=excluded.status,
                    filled_qty=excluded.filled_qty,
                    avg_fill_price=COALESCE(excluded.avg_fill_price, orders.avg_fill_price),
                    created_at=COALESCE(excluded.created_at, orders.created_at),
                    book=COALESCE(orders.book, excluded.book)
                """,
                (
                    order.id,
                    order.client_id,
                    str(order.symbol),
                    order.side.value,
                    order.type.value,
                    order.qty,
                    status,
                    filled,
                    price,
                    created,
                    book,
                ),
            )
            if status == OrderStatus.FILLED.value and price is not None and filled > 0:
                conn.execute(
                    """
                    INSERT INTO fills (
                        fill_id, order_id, symbol, side, qty, price, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(fill_id) DO NOTHING
                    """,
                    (
                        order.id,
                        order.id,
                        str(order.symbol),
                        order.side.value,
                        filled,
                        price,
                        created,
                    ),
                )

    def record_submit(
        self, order: Order, *, book: str | None = None, updated_at: datetime | None = None
    ) -> None:
        """Journal an order by its ``client_id`` (our idempotency key) for crash recovery.

        Unlike :meth:`record` (keyed on the *venue* ``order.id`` and skipping pre-ack
        orders), this captures an order from the moment we SUBMIT it — before any venue
        ack — so a crash mid-flight is recoverable: :meth:`open_orders` lists the still
        in-flight orders to reconcile against the venue, and :meth:`is_recorded` lets a
        replay skip anything already sent (never double-submit). Call it on submit and on
        each subsequent status update.

        MONOTONIC state machine (qs-lve.5, price added qs-p6sx): :func:`_monotonic_merge`
        — the same function :meth:`record` uses, so the two journals cannot answer one
        out-of-order message two different ways. The persisted status only ever ADVANCES
        and ``filled_qty`` only ever grows, so an out-of-order or duplicate venue message
        cannot regress an order — a delayed ``OPEN`` after ``FILLED`` does not un-fill it,
        a re-delivered ``PARTIAL`` does not shrink the fill, and neither contributes its
        ``avg_fill_price``. Terminal states (FILLED/CANCELED/REJECTED/EXPIRED) freeze:
        whichever terminal landed first wins, and ``updated_at`` stops moving with it. A
        later update carrying no venue id keeps the id already known.

        ``book`` (qs-offm): same attribution/COALESCE semantics as :meth:`record` —
        ``None`` leaves it unattributed, and a later call that omits it never blanks
        out a book already recorded on this ``client_id``."""
        created = order.created_at.isoformat() if order.created_at is not None else None
        ts = (updated_at or datetime.now(tz=UTC)).isoformat()
        with closing(self._conn()) as conn, conn:
            prior = conn.execute(
                "SELECT status, filled_qty, avg_fill_price, updated_at "
                "FROM order_lifecycle WHERE client_id = ?",
                (order.client_id,),
            ).fetchone()
            new_status, new_filled, new_price = _monotonic_merge(prior, order)
            if prior is not None and _STATE_RANK.get(str(prior["status"]), 0) >= 4:
                ts = str(prior["updated_at"])  # done — don't bump on spurious late msgs
            conn.execute(
                """
                INSERT INTO order_lifecycle (
                    client_id, order_id, symbol, side, type, qty,
                    status, filled_qty, avg_fill_price, limit_price, created_at, updated_at, book
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(client_id) DO UPDATE SET
                    order_id=COALESCE(excluded.order_id, order_lifecycle.order_id),
                    status=excluded.status,
                    filled_qty=excluded.filled_qty,
                    avg_fill_price=COALESCE(excluded.avg_fill_price, order_lifecycle.avg_fill_price),
                    limit_price=COALESCE(excluded.limit_price, order_lifecycle.limit_price),
                    updated_at=excluded.updated_at,
                    book=COALESCE(order_lifecycle.book, excluded.book)
                """,
                (
                    order.client_id,
                    order.id,
                    str(order.symbol),
                    order.side.value,
                    order.type.value,
                    order.qty,
                    new_status,
                    new_filled,
                    new_price,
                    order.limit_price,
                    created,
                    ts,
                    book,
                ),
            )

    def is_recorded(self, client_id: str) -> bool:
        """Whether ``client_id`` was ever submitted (crash-replay dedup key)."""
        with closing(self._conn()) as conn:
            row = conn.execute(
                "SELECT 1 FROM order_lifecycle WHERE client_id = ?", (client_id,)
            ).fetchone()
        return row is not None

    def status_of(self, client_id: str) -> OrderStatus | None:
        """The persisted lifecycle status of ``client_id`` (``None`` if never recorded).
        Reflects the monotonic guard — never a regressed/stale status."""
        with closing(self._conn()) as conn:
            row = conn.execute(
                "SELECT status FROM order_lifecycle WHERE client_id = ?", (client_id,)
            ).fetchone()
        return None if row is None else OrderStatus(row["status"])

    def book_of(self, order_id: str) -> str | None:
        """The ``book`` recorded against ``order_id`` in :meth:`record`'s ``orders``
        table — ``None`` both when the order was never journaled AND when it was
        journaled without attribution (qs-offm); the two aren't distinguished here
        because :attr:`Order` doesn't carry a book field, so callers that need to
        tell them apart already have ``order_id in {o.id for o in db.orders()}``."""
        with closing(self._conn()) as conn:
            row = conn.execute("SELECT book FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        return None if row is None else row["book"]

    def open_orders(self, *, book: str | None = None) -> list[Order]:
        """In-flight (non-terminal) orders from the lifecycle journal — the set a
        restart must reconcile against the venue before submitting anything new.

        ``book`` (qs-e1nu.8) narrows to one book's orders **plus every unattributed
        (NULL) row**, and that second half is the whole design. qs-offm added the column
        precisely because two books sharing a ``trade_db_path`` were indistinguishable at
        the schema level, and its ruling was that NULL is the honest representation of "no
        attribution" (a pre-migration row, or a generic driver like ``LiveHeartbeat`` that
        does not know its book) rather than an empty-string lie. A plain ``book = ?``
        filter would therefore hide exactly the rows most likely to be a genuine orphan —
        turning a reconcile gate that exists to be paranoid into one that quietly narrows
        its own input. Filtering IN is safe (another book's in-flight order is not this
        book's drift); filtering OUT an unowned row is not.

        ``None`` (default) returns everything non-terminal, unchanged.
        """
        placeholders = ", ".join("?" for _ in _TERMINAL_STATUS)
        where = f"status NOT IN ({placeholders})"
        params: tuple[object, ...] = _TERMINAL_STATUS
        if book is not None:
            where += " AND (book IS NULL OR book = ?)"
            params = (*params, book)
        with closing(self._conn()) as conn:
            rows = conn.execute(
                f"SELECT * FROM order_lifecycle WHERE {where} ORDER BY created_at, client_id",
                params,
            ).fetchall()
        return [
            Order(
                id=r["order_id"],
                client_id=r["client_id"],
                symbol=Symbol.parse(r["symbol"]),
                side=OrderSide(r["side"]),
                type=OrderType(r["type"]),
                qty=float(r["qty"]),
                status=OrderStatus(r["status"]),
                filled_qty=float(r["filled_qty"]),
                avg_fill_price=(
                    None if r["avg_fill_price"] is None else float(r["avg_fill_price"])
                ),
                limit_price=(None if r["limit_price"] is None else float(r["limit_price"])),
            )
            for r in rows
        ]

    def orders(self) -> list[Order]:
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT * FROM orders ORDER BY created_at, order_id").fetchall()
        out: list[Order] = []
        for r in rows:
            out.append(
                Order(
                    id=r["order_id"],
                    client_id=r["client_id"],
                    symbol=Symbol.parse(r["symbol"]),
                    side=OrderSide(r["side"]),
                    type=OrderType(r["type"]),
                    qty=float(r["qty"]),
                    status=OrderStatus(r["status"]),
                    filled_qty=float(r["filled_qty"]),
                    avg_fill_price=(
                        None if r["avg_fill_price"] is None else float(r["avg_fill_price"])
                    ),
                )
            )
        return out

    def fills(self) -> list[FillRecord]:
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT * FROM fills ORDER BY created_at, fill_id").fetchall()
        return [
            FillRecord(
                fill_id=r["fill_id"],
                order_id=r["order_id"],
                symbol=r["symbol"],
                side=r["side"],
                qty=float(r["qty"]),
                price=float(r["price"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def save_account(
        self, cash: float, positions: list[Position], *, updated_at: datetime | None = None
    ) -> None:
        """Persist the CURRENT (cash, positions) snapshot — single row, upsert.

        Overwrites the prior snapshot wholesale (idempotent by construction: the
        same true state saved twice is a no-op, and a crash mid-day at worst loses
        that day's progress, never corrupts an earlier day's)."""
        payload = json.dumps(
            [
                {
                    "symbol": str(p.symbol),
                    "qty": p.qty,
                    "avg_price": p.avg_price,
                    "market_price": p.market_price,
                }
                for p in positions
            ]
        )
        ts = (updated_at or datetime.now(tz=UTC)).isoformat()
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                INSERT INTO account_state (id, cash, positions_json, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    cash=excluded.cash,
                    positions_json=excluded.positions_json,
                    updated_at=excluded.updated_at
                """,
                (cash, payload, ts),
            )

    def load_account(self) -> tuple[float, list[Position]] | None:
        """The last-saved ``(cash, positions)`` snapshot, or ``None`` if never saved
        (first-ever tick for this book — the caller falls back to a fresh broker)."""
        with closing(self._conn()) as conn:
            row = conn.execute(
                "SELECT cash, positions_json FROM account_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        positions = [
            Position(
                symbol=Symbol.parse(p["symbol"]),
                qty=float(p["qty"]),
                avg_price=float(p["avg_price"]),
                market_price=(None if p.get("market_price") is None else float(p["market_price"])),
            )
            for p in json.loads(row["positions_json"])
        ]
        return float(row["cash"]), positions

    def save_equity_point(self, ts: datetime, equity: float) -> None:
        """Append (or overwrite) one point of the book's realized equity curve.

        Keyed by ISO timestamp; a same-timestamp re-save overwrites (idempotent),
        matching ``save_account``'s semantics for the current point."""
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                INSERT INTO equity_curve (ts, equity) VALUES (?, ?)
                ON CONFLICT(ts) DO UPDATE SET equity=excluded.equity
                """,
                (ts.isoformat(), equity),
            )

    def load_equity_curve(self) -> pd.Series:
        """The full persisted equity history, sorted, as a ``pd.Series`` (empty —
        not ``None`` — if never saved, so callers can feed it straight into
        :class:`~quant.execution.protections.ProtectionContext` without a branch)."""
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT ts, equity FROM equity_curve ORDER BY ts").fetchall()
        if not rows:
            return pd.Series(dtype=float, name="equity")
        idx = pd.to_datetime([r["ts"] for r in rows], utc=True)
        return pd.Series([float(r["equity"]) for r in rows], index=idx, name="equity")
