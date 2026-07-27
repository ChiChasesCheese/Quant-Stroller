"""cost_drift patrol wired to the daily schedule (qs-ddil, follow-up to qs-2cm8/#480).

`#480` shipped ``evaluate_cost_drift`` / ``run_cost_drift_patrol`` report-only, with no
scheduling: ``daily_flow``'s book path builds ``TickResult.fills`` (three TCA prices) and then
**drops them on the floor**, so the patrol had no data source and nothing called it.

Two things have to be true for the wiring to be worth anything:

1. the fills must SURVIVE the process — a Prefect run is a fresh interpreter, and one day of
   one book is far too few fills to re-estimate a cost tier from;
2. the patrol must not treat a PaperBroker fill as a *measurement*. On the paper path the fill
   price is ``mark * (1 + slippage_bps/1e4)`` and the arrival mid IS the decision mark, so the
   "measured" cost is arithmetically the configured ``slippage_bps`` and a structural zero —
   comparing that to the committed tier compares two numbers we chose. ``test_paper_fill_cost_
   is_the_config_not_a_measurement`` pins that against the real broker.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from quant.core.cost_model import COST_PROFILE_ARTIFACT
from quant.core.types import OrderSide
from quant.execution.fill_log import append_fills, load_fills
from quant.execution.tca import FillTCA
from quant.papertrack import BookSpec, Schedule
from quant.scheduler.flows.daily import (
    RoutineResult,
    daily_flow,
    evaluate_cost_drift_routine,
)

# resolved from __file__, not cwd — the same artifact every gate reads, never a second copy
COMMITTED = COST_PROFILE_ARTIFACT


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="cost_drift_patrol",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=lambda panel, asof, field: {"AAA": 0.50, "BBB": 0.40},
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=2.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


def _run_book(fill_log: Path, **overrides: object) -> list:
    return daily_flow(
        book=_spec(**overrides),
        marks={"us.stock.AAA": 100.0, "us.stock.BBB": 50.0},
        target_weights={"AAA": 0.50, "BBB": 0.40},
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fill_log_path=fill_log,
    )


def _venue_fill(*, decision: float, arrival: float, fill: float, ts: datetime) -> FillTCA:
    return FillTCA(
        market="us.stock",
        symbol="us.stock.AAA",
        side=OrderSide.BUY,
        qty=100.0,
        decision_price=decision,
        arrival_price=arrival,
        fill_price=fill,
        scenario="central",
        ts=ts,
    )


def test_daily_flow_book_path_persists_three_price_fills(tmp_path: Path) -> None:
    """THE gap qs-ddil names: the production book path must stop dropping ``tick.fills``."""
    log = tmp_path / "fills.jsonl"
    out = _run_book(log)

    assert [r.name for r in out if r.name == "book-rebalance"] == ["book-rebalance"]
    records = load_fills(log)
    assert len(records) == 2, "book path submitted 2 orders but persisted no FillTCA"
    for rec in records:
        assert rec.fill.decision_price > 0
        assert rec.fill.arrival_price > 0
        assert rec.fill.fill_price > 0
        assert rec.fill.ts is not None


def test_persisted_fill_round_trips_without_losing_a_field(tmp_path: Path) -> None:
    """One record, two consumers (``evaluate_cost_drift`` and #554's ``attribute_drift``) —
    so the log must not quietly drop or re-derive a price. Anything lost here makes exactly
    one of them compute a different number from the same fill, silently."""
    log = tmp_path / "fills.jsonl"
    original = _venue_fill(
        decision=100.0, arrival=100.2, fill=100.35, ts=datetime(2024, 6, 3, 16, 0, tzinfo=UTC)
    )
    append_fills(log, [original], source="alpaca")

    (rec,) = load_fills(log)

    assert rec.fill == original  # frozen dataclass equality: every field, including ts
    assert rec.source == "alpaca"
    # the derived bps must survive too — they are what both consumers actually read
    assert rec.fill.delay_bps == pytest.approx(original.delay_bps)
    assert rec.fill.trading_bps == pytest.approx(original.trading_bps)


def test_paper_fill_cost_is_the_config_not_a_measurement(tmp_path: Path) -> None:
    """WHY the patrol must not consume paper fills — pinned against the real broker.

    ``LiveEngine`` stamps ``decision_price = mark`` and ``PaperBroker`` stamps
    ``arrival_price = mark`` (paper is instantaneous), so ``delay_bps`` is a structural zero;
    the fill is ``mark ± mark*slippage``, so ``trading_bps`` is exactly ``slippage_bps``.
    Feeding these to ``aggregate_fills_to_profiles`` yields ``impact = 0`` and
    ``spread = slippage_bps`` — the committed tier would be "validated" against the book's own
    config, and would appear to *drift* the moment someone tunes ``slippage_bps``."""
    log = tmp_path / "fills.jsonl"
    _run_book(log, slippage_bps=7.5)

    records = load_fills(log)
    assert records
    for rec in records:
        assert rec.source == "paper"
        assert rec.fill.delay_bps == pytest.approx(0.0)
        assert rec.fill.trading_bps == pytest.approx(7.5)


def test_paper_fills_are_not_laundered_into_a_cost_measurement(tmp_path: Path) -> None:
    log = tmp_path / "fills.jsonl"
    _run_book(log)

    # anchor the window on the book's own trade date so the fills are inside it — the point
    # under test is exclusion by SOURCE, not by staleness
    result = evaluate_cost_drift_routine(
        fill_log_path=log,
        committed_path=COMMITTED,
        now=datetime(2024, 6, 4, tzinfo=UTC),
    )

    assert result.name == "cost-drift"
    assert result.n_output == 0
    assert result.ok is False
    assert "paper" in result.detail
    assert result.data["n_synthetic"] == 2
    assert result.data["n_measurable"] == 0


def test_venue_fills_produce_a_drift_report(tmp_path: Path) -> None:
    """A real venue's fills DO carry a delay and a spread the desk did not choose."""
    log = tmp_path / "fills.jsonl"
    now = datetime.now(UTC)
    # committed us.stock central total = 0.2 fee + 2.0 spread + 0.6 impact = 2.8bps.
    # 40bps of trading cost is a tier-break by any threshold.
    append_fills(
        log,
        [
            _venue_fill(decision=100.0, arrival=100.1, fill=100.5, ts=now - timedelta(days=d))
            for d in range(5)
        ],
        source="alpaca",
    )

    result = evaluate_cost_drift_routine(fill_log_path=log, committed_path=COMMITTED)

    assert result.n_output == 1
    assert result.data["n_measurable"] == 5
    assert result.data["drifted"] == ["us.stock/central"]


def test_lookback_window_drops_stale_fills(tmp_path: Path) -> None:
    """A cost tier is a statement about *today's* market — a fill from last quarter must not
    keep a resolved drift alarm alive."""
    log = tmp_path / "fills.jsonl"
    now = datetime.now(UTC)
    append_fills(
        log,
        [_venue_fill(decision=100.0, arrival=100.1, fill=100.5, ts=now - timedelta(days=200))],
        source="alpaca",
    )

    result = evaluate_cost_drift_routine(
        fill_log_path=log, committed_path=COMMITTED, lookback_days=30
    )

    assert result.n_output == 0
    assert result.data["n_measurable"] == 0


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_cost_drift_runs_in_the_daily_patrol_block(tmp_path: Path) -> None:
    """The ticket's second half: the patrol is on the daily cron, not just importable.

    Mirrors ``run_promoted_decay``'s always-on shape — the channel runs every day so a desk
    reading the routine stream can tell "no drift" from "nobody looked"."""
    log = tmp_path / "fills.jsonl"
    now = datetime.now(UTC)
    append_fills(
        log,
        [_venue_fill(decision=100.0, arrival=100.1, fill=100.5, ts=now)],
        source="alpaca",
    )
    alerts = tmp_path / "cost_drift.jsonl"
    committed_before = COMMITTED.read_text(encoding="utf-8")
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", True, 1, "ok")

    with (
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
    ):
        out = daily_flow(
            book=_spec(),
            marks={"us.stock.AAA": 100.0, "us.stock.BBB": 50.0},
            target_weights={"AAA": 0.50, "BBB": 0.40},
            cash=100_000.0,
            run_patrol=True,
            alert_path=tmp_path / "routine_alerts.jsonl",
            now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
            fill_log_path=log,
            cost_drift_alert_path=alerts,
        )

    assert "cost-drift" in [r.name for r in out]
    lines = [json.loads(x) for x in alerts.read_text(encoding="utf-8").splitlines()]
    assert [x["kind"] for x in lines] == ["cost_drift"]
    # report-only stays report-only once scheduled — a cron job must never mutate a tier
    assert lines[0]["data"]["report_only"] is True
    assert COMMITTED.read_text(encoding="utf-8") == committed_before
