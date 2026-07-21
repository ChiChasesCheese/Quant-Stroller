"""TradeDB — sqlite journal for orders/fills (freqtrade ``persistence`` analog).

This is **not** a second OMS. Orders still flow exclusively through
``LiveEngine.tick`` → ``BrokerRouter`` → ``BaseBroker``. TradeDB only
persists what already executed, so a crash can be audited / replayed
idempotently (primary key = broker ``order.id``).

Experiment ledger stays separate: ledger = research verdicts; TradeDB = fills.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType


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
    created_at TEXT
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
"""


class TradeDB:
    """Append-ish sqlite store; ``record`` is idempotent on ``order.id``."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as conn, conn:
            conn.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        # Callers wrap with ``closing(...)`` — sqlite3's ``with conn`` only
        # commits/rolls back; it never closes, which would leak handles in a
        # long-running heartbeat loop.
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, order: Order) -> None:
        """Persist an order; if FILLED with a price, also upsert a fill row.

        Skips orders that never received a broker ``id`` (still pending / rejected
        before venue ack) — nothing durable to journal yet.
        """
        if not order.id:
            return
        created = order.created_at.isoformat() if order.created_at is not None else None
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                INSERT INTO orders (
                    order_id, client_id, symbol, side, type, qty,
                    status, filled_qty, avg_fill_price, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    status=excluded.status,
                    filled_qty=excluded.filled_qty,
                    avg_fill_price=excluded.avg_fill_price,
                    created_at=excluded.created_at
                """,
                (
                    order.id,
                    order.client_id,
                    str(order.symbol),
                    order.side.value,
                    order.type.value,
                    order.qty,
                    order.status.value,
                    order.filled_qty,
                    order.avg_fill_price,
                    created,
                ),
            )
            if (
                order.status == OrderStatus.FILLED
                and order.avg_fill_price is not None
                and order.filled_qty > 0
            ):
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
                        order.filled_qty,
                        order.avg_fill_price,
                        created,
                    ),
                )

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
