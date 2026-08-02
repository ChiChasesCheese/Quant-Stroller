"""Durable append-only log of realized fills — the data source a cost patrol can actually eat.

:class:`~quant.execution.tca.FillTCA` records the three TCA prices, but only in memory:
``TickResult.fills`` and ``TrackResult.fills`` die with the process. That is why
``run_cost_drift_patrol`` (qs-2cm8/#480) shipped with no schedule — a Prefect run is a fresh
interpreter, and one book-day of fills is nowhere near enough to re-estimate a cost tier.
This module is the missing persistence, in the same shape the desk already uses for decay
alerts: one JSON line per fill under ``research/ops/``.

**One record, several consumers.** ``evaluate_cost_drift`` reads ``trading_bps``/``delay_bps``;
`#554`'s ``attribute_drift`` reads ``qty`` plus the price each bps is quoted against, grouped by
timestamp. So the line stores every :class:`FillTCA` field verbatim — including ``ts`` — and
:func:`load_fills` reconstructs an equal dataclass. Nothing is re-derived on write, because a
log that stores ``delay_bps`` instead of the two prices behind it would let two consumers
compute different numbers from the same fill without either one noticing.

``source`` is the one field that is NOT part of ``FillTCA``: which broker produced the fill.
It exists because a fill's cost only means something if a venue set the price. On the paper
path ``LiveEngine`` stamps ``decision_price = mark`` and :class:`~quant.broker.paper.PaperBroker`
stamps ``arrival_price = mark`` (paper is instantaneous) and fills at ``mark * (1 ± slippage)``
— so ``delay_bps`` is a structural zero and ``trading_bps`` is arithmetically the configured
``slippage_bps``. Aggregating those into a "measured" cost profile and diffing it against the
committed tier compares two numbers the desk chose, and would report DRIFT the day someone
tunes ``slippage_bps``. :data:`SYNTHETIC_SOURCES` names the brokers this applies to and
:func:`measurable_fills` drops them, so a patrol cannot mistake a simulation parameter for a
measurement. Keeping the paper lines in the log is deliberate: they are a real execution
record (`#554`'s live-vs-paper attribution wants them), just not a price discovery.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, final

from quant.core.types import OrderSide
from quant.execution.tca import FillTCA

#: Default desk location, alongside ``routine_alerts.jsonl`` / ``decay_alerts.jsonl``.
DEFAULT_FILL_LOG_PATH = Path("research/ops/fills.jsonl")
#: Overrides that location. Resolved per CALL, not at import, so the suite can redirect it —
#: same reason ``$QUANT_LEDGER`` exists (ADR-0009): a test that appends to the desk's real
#: cost sample is writing fake data into a production measurement.
FILL_LOG_ENV = "QUANT_FILL_LOG"

#: Brokers whose fill price is a configured parameter rather than an observed venue print.
#: Their fills are logged (they are a true execution record) but never fed to a cost patrol.
SYNTHETIC_SOURCES: frozenset[str] = frozenset({"paper", "paperbroker", "dry_run"})


@final
@dataclass(frozen=True, slots=True)
class LoggedFill:
    """One persisted fill: the TCA record plus WHICH broker produced it."""

    fill: FillTCA
    source: str

    @property
    def measurable(self) -> bool:
        """True when a venue — not a slippage knob — set this fill's price."""
        return self.source.lower() not in SYNTHETIC_SOURCES


def default_fill_log_path() -> Path:
    """Where fills go when a caller does not name a path (``$QUANT_FILL_LOG`` else the desk)."""
    env = os.environ.get(FILL_LOG_ENV)
    return Path(env).expanduser() if env else DEFAULT_FILL_LOG_PATH


def broker_source(broker: object) -> str:
    """Provenance label for a broker instance.

    Derived from the class rather than hard-coded at the call site on purpose: when the book
    path is pointed at a real venue, the label follows automatically instead of continuing to
    claim "paper" and quietly disqualifying genuine measurements.
    """
    name = type(broker).__name__.lower()
    return "paper" if name.startswith("paper") else name.removesuffix("broker")


def _encode(fill: FillTCA, source: str) -> dict[str, Any]:
    return {
        "source": source,
        "market": fill.market,
        "symbol": fill.symbol,
        "side": fill.side.value,
        "qty": fill.qty,
        "decision_price": fill.decision_price,
        "arrival_price": fill.arrival_price,
        "fill_price": fill.fill_price,
        "scenario": fill.scenario,
        "ts": fill.ts.isoformat() if fill.ts is not None else None,
    }


def _decode(row: dict[str, Any]) -> LoggedFill:
    """Read one persisted fill back.

    ``arrival_price`` is ``float | None`` all the way down -- ``FillTCA`` declares it, the engine
    deliberately preserves ``None`` when a venue does not stamp arrival (``engine.py``: "Do NOT
    fall back to decision_price"), and four ``FillTCA`` properties handle the missing case. Only
    this decoder used to assume a float, which made the round trip asymmetric: encoding a live
    fill succeeded and reading it back raised ``TypeError`` -- a class ``load_fills``'s guard does
    not catch. Since the log is append-only with no repair path and ``daily_flow`` reads it
    unconditionally, one live fill killed every later run, permanently (qs-eqnr).

    Widening the guard instead would have been the wrong repair: it drops the fill silently, and a
    live fill with no arrival is still a fill -- losing it understates the count and biases the TCA
    sample. The guard exists so a torn last line does not take the history with it, not so a
    decoder bug can pretend the record was never written.
    """
    ts = row.get("ts")
    arrival = row.get("arrival_price")
    return LoggedFill(
        fill=FillTCA(
            market=str(row["market"]),
            symbol=str(row["symbol"]),
            side=OrderSide(row["side"]),
            qty=float(row["qty"]),
            decision_price=float(row["decision_price"]),
            arrival_price=float(arrival) if arrival is not None else None,
            fill_price=float(row["fill_price"]),
            scenario=str(row.get("scenario", "central")),
            ts=datetime.fromisoformat(ts) if ts else None,
        ),
        source=str(row.get("source", "unknown")),
    )


def append_fills(path: str | Path, fills: Iterable[FillTCA], *, source: str) -> int:
    """Append fills to the log; returns how many lines were written.

    Append-only and one line per fill, so concurrent book paths never need a lock and a
    truncated final line (a crash mid-write) costs exactly one fill instead of the file.
    """
    rows = [_encode(f, source) for f in fills]
    if not rows:
        return 0
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    return len(rows)


def load_fills(path: str | Path, *, since: datetime | None = None) -> list[LoggedFill]:
    """Read the log back. ``since`` keeps only fills stamped at or after that instant.

    A fill with no ``ts`` is kept regardless of ``since``: dropping it would silently shrink
    the sample, and an undated fill is a logging bug to fix, not a stale one to discard.
    """
    target = Path(path)
    if not target.exists():
        return []
    out: list[LoggedFill] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = _decode(json.loads(line))
        except (json.JSONDecodeError, KeyError, ValueError):
            continue  # a torn last line must not take the whole history with it
        if since is not None and rec.fill.ts is not None and rec.fill.ts < since:
            continue
        out.append(rec)
    return out


def measurable_fills(records: Sequence[LoggedFill]) -> list[FillTCA]:
    """The subset a cost patrol may treat as a measurement (see :data:`SYNTHETIC_SOURCES`)."""
    return [r.fill for r in records if r.measurable]
