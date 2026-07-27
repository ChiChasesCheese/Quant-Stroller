"""Durable fill log (qs-ddil) — the contracts a scheduled cost patrol leans on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from quant.broker.alpaca import AlpacaBroker
from quant.broker.ccxt_broker import CCXTBroker
from quant.broker.paper import PaperBroker
from quant.broker.paper_options import PaperOptionsBroker
from quant.core.types import OrderSide
from quant.execution.fill_log import (
    append_fills,
    broker_source,
    load_fills,
    measurable_fills,
)
from quant.execution.tca import FillTCA


def _fill(*, ts: datetime | None = None) -> FillTCA:
    return FillTCA(
        market="us.stock",
        symbol="us.stock.AAA",
        side=OrderSide.BUY,
        qty=10.0,
        decision_price=100.0,
        arrival_price=100.1,
        fill_price=100.2,
        ts=ts,
    )


def test_broker_source_labels_every_real_broker_distinctly() -> None:
    """Provenance must follow the broker CLASS, not a call-site literal.

    Hard-coding ``source="paper"`` in the book path would keep claiming "paper" the day that
    path is pointed at a real venue — and since the patrol drops paper fills, a mislabeled
    live venue's fills would be silently disqualified: the patrol would look healthy while
    measuring nothing."""
    assert broker_source(PaperBroker()) == "paper"
    assert broker_source(PaperOptionsBroker.__new__(PaperOptionsBroker)) == "paper"
    assert broker_source(AlpacaBroker.__new__(AlpacaBroker)) == "alpaca"
    assert broker_source(CCXTBroker.__new__(CCXTBroker)) == "ccxt"


def test_only_venue_sourced_fills_are_measurable() -> None:
    path_fills = [_fill(), _fill()]
    assert [r.measurable for r in _round_trip(path_fills, "paper")] == [False, False]
    assert [r.measurable for r in _round_trip(path_fills, "alpaca")] == [True, True]


def _round_trip(fills: list[FillTCA], source: str) -> list:
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "fills.jsonl"
        append_fills(log, fills, source=source)
        return load_fills(log)


def test_a_torn_final_line_costs_one_fill_not_the_history(tmp_path: Path) -> None:
    """Append-only + one line per fill means a crash mid-write is survivable. A reader that
    threw on the partial line would take the whole cost history down with it."""
    log = tmp_path / "fills.jsonl"
    append_fills(log, [_fill(ts=datetime(2026, 7, 1, tzinfo=UTC))], source="alpaca")
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"source": "alpaca", "market": "us.st')  # process died here

    records = load_fills(log)

    assert len(records) == 1
    assert records[0].fill.fill_price == 100.2


def test_undated_fills_survive_the_lookback_filter(tmp_path: Path) -> None:
    """An undated fill is a logging bug to fix, not a stale one to drop — silently shrinking
    the sample would make the cost estimate quietly less trustworthy than it reports."""
    log = tmp_path / "fills.jsonl"
    now = datetime.now(UTC)
    append_fills(log, [_fill(ts=None), _fill(ts=now - timedelta(days=500))], source="alpaca")

    kept = load_fills(log, since=now - timedelta(days=30))

    assert len(kept) == 1
    assert kept[0].fill.ts is None


def test_measurable_fills_returns_plain_fill_tca(tmp_path: Path) -> None:
    """The patrol's input type is FillTCA, unchanged — provenance is the log's concern, so
    #480's evaluate_cost_drift and #554's attribute_drift both keep reading one record type."""
    log = tmp_path / "fills.jsonl"
    original = _fill(ts=datetime(2026, 7, 1, tzinfo=UTC))
    append_fills(log, [original], source="alpaca")

    assert measurable_fills(load_fills(log)) == [original]
