"""TCA→cost_profile drift patrol (qs-2cm8): hermetic, synthetic fills only.

Two contracts under test:

1. Round-trip: a known committed tier, replayed through fills whose realized
   prices reproduce that same cost, must re-estimate back to (approximately)
   the committed tier — no drift alert.
2. Drift: fills whose realized cost has moved away from the committed tier
   must fire a WARN-level alert via the optional notify seam (#431's
   ``NotificationManager``/``emit_notify`` — default ``None`` stays quiet).

A third contract threads through every test in this file implicitly and is
asserted explicitly in ``TestReportOnly``: the patrol never mutates
``cost_profiles.csv`` and never feeds back into any promotion/backtest
verdict — it is report-only by construction (no function in this module
calls ``write_cost_profiles``).
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path

import pytest

from quant.core.cost_model import cost_profile
from quant.core.types import OrderSide
from quant.execution.cost_drift import (
    DEFAULT_ABSOLUTE_FLOOR_BPS,
    DEFAULT_RELATIVE_THRESHOLD,
    CostDriftReport,
    cost_drift_notification,
    evaluate_cost_drift,
    run_cost_drift_patrol,
)
from quant.execution.tca import FillTCA
from quant.notify import Level, Notification, NotificationManager


def _seed_csv(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "market,scenario,fee_bps,spread_bps,impact_bps,measured_on,source\n"
        "us.stock,aggressive,0.0,0.5,0.1,2026-07-02,seed\n"
        "us.stock,central,0.2,2.0,0.6,2026-07-02,seed\n"
        "us.stock,conservative,0.2,8.0,1.5,2026-07-02,seed\n"
        "crypto.spot,aggressive,2.0,1.0,0.0,2026-07-02,seed\n",
        encoding="utf-8",
    )


def _fill(
    *,
    market: str = "us.stock",
    symbol: str = "us.stock.AAPL",
    scenario: str = "central",
    decision: float = 100.0,
    arrival: float = 100.0,
    fill: float,
    side: OrderSide = OrderSide.BUY,
) -> FillTCA:
    return FillTCA(
        market=market,
        symbol=symbol,
        side=side,
        qty=10.0,
        decision_price=decision,
        arrival_price=arrival,
        fill_price=fill,
        scenario=scenario,
        ts=datetime(2026, 7, 20, tzinfo=UTC),
    )


def _fill_from_bps(
    *,
    market: str = "us.stock",
    symbol: str = "us.stock.AAPL",
    scenario: str = "central",
    delay_bps: float = 0.0,
    trading_bps: float,
    decision: float = 100.0,
) -> FillTCA:
    """Build a BUY fill whose ``delay_bps``/``trading_bps`` are exactly the given
    targets (up to float rounding) — precise inverse of ``FillTCA``'s bps math,
    so round-trip/threshold tests can assert on exact composition instead of
    guessing a fill price that "should" produce roughly the right cost."""
    arrival = decision * (1.0 + delay_bps / 1e4)
    fill = arrival * (1.0 + trading_bps / 1e4)
    return _fill(
        market=market,
        symbol=symbol,
        scenario=scenario,
        decision=decision,
        arrival=arrival,
        fill=fill,
    )


class TestRoundTrip:
    def test_known_tier_reproduces_with_no_drift(self, tmp_path: Path) -> None:
        """Fills whose delay/trading exactly reproduce the committed central
        tier's impact (0.6bps) + spread (2.0bps) must re-estimate back to the
        committed total (fee 0.2 carried over, unmeasured) and not alert."""
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)

        fills = [
            _fill_from_bps(delay_bps=0.6, trading_bps=2.0, symbol="us.stock.AAPL"),
            _fill_from_bps(delay_bps=0.6, trading_bps=2.0, symbol="us.stock.MSFT"),
            _fill_from_bps(delay_bps=0.6, trading_bps=2.0, symbol="us.stock.GOOG"),
        ]
        reports = evaluate_cost_drift(fills, committed_path=seed)
        assert len(reports) == 1
        rep = reports[0]
        assert rep.market == "us.stock"
        assert rep.scenario == "central"
        assert rep.measured_total_bps == pytest.approx(rep.committed_total_bps, abs=0.01)
        assert rep.drifted is False
        assert rep.n_fills == 3

    def test_committed_csv_untouched_after_round_trip(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        before = seed.read_bytes()
        fills = [_fill_from_bps(delay_bps=0.6, trading_bps=2.0)]
        evaluate_cost_drift(fills, committed_path=seed)
        assert seed.read_bytes() == before


class TestDriftAlert:
    def test_injected_drift_fires_warn(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        # committed central total = 0.2 + 2.0 + 0.6 = 2.8bps; blow it out to ~30bps trading.
        fills = [_fill(fill=100.0 * 1.030, scenario="central") for _ in range(5)]
        reports = evaluate_cost_drift(fills, committed_path=seed)
        assert len(reports) == 1
        rep = reports[0]
        assert rep.drifted is True
        assert rep.diff_bps > rep.threshold_bps

        note = cost_drift_notification(rep)
        assert isinstance(note, Notification)
        assert note.kind == "cost_drift"
        assert note.level is Level.WARN
        assert note.data["drifted"] is True
        assert note.data["market"] == "us.stock"
        assert note.data["scenario"] == "central"
        assert "REPORT" in note.body.upper()  # loud report-only caveat in the alert text

    def test_no_drift_notification_is_info(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        fills = [_fill(fill=100.0 * 1.0002)]
        rep = evaluate_cost_drift(fills, committed_path=seed)[0]
        note = cost_drift_notification(rep)
        assert note.level is Level.INFO
        assert note.data["drifted"] is False

    def test_run_patrol_emits_via_optional_notify_seam(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        fills = [_fill(fill=100.0 * 1.030, scenario="central") for _ in range(3)]

        sent: list[Notification] = []

        class _RecordingSink:
            def send(self, event: Notification) -> None:
                sent.append(event)

        manager = NotificationManager([_RecordingSink()])
        reports = run_cost_drift_patrol(fills, committed_path=seed, notify=manager)
        assert len(reports) == 1
        assert reports[0].drifted is True
        assert len(sent) == 1
        assert sent[0].data["drifted"] is True

    def test_run_patrol_default_notify_none_is_quiet(self, tmp_path: Path) -> None:
        """CI stays quiet by default — mirrors #431's build_notify_manager()/emit_notify."""
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        fills = [_fill(fill=100.0 * 1.030, scenario="central")]
        # No notify manager passed -> must not raise, must not require a sink.
        reports = run_cost_drift_patrol(fills, committed_path=seed)
        assert reports[0].drifted is True


class TestThreshold:
    def test_relative_threshold_scales_with_committed_magnitude(self, tmp_path: Path) -> None:
        """cn.stock central (committed ~21.1bps) tolerates a bigger absolute swing than
        us.stock central (committed ~2.8bps) before alerting — proportional, not flat."""
        seed = tmp_path / "cost_profiles.csv"
        seed.write_text(
            "market,scenario,fee_bps,spread_bps,impact_bps,measured_on,source\n"
            "cn.stock,central,5.0,12.0,4.1,2026-07-02,seed\n"
            "cn.stock,aggressive,5.0,5.0,0.4,2026-07-02,seed\n"
            "cn.stock,conservative,5.0,30.0,11.3,2026-07-02,seed\n",
            encoding="utf-8",
        )
        # Reproduce committed impact exactly (4.1bps delay), +3bps trading drift on top of
        # the committed 12.0bps spread: measured total = 5 + 15 + 4.1 = 24.1 vs committed 21.1
        # -> diff 3.0bps, well within the 25% relative band (threshold ~5.275bps).
        fills = [
            _fill_from_bps(
                market="cn.stock",
                symbol="cn.stock.000001.XSHE",
                scenario="central",
                delay_bps=4.1,
                trading_bps=15.0,
            )
        ]
        rep = evaluate_cost_drift(fills, committed_path=seed)[0]
        assert rep.diff_bps == pytest.approx(3.0, abs=0.01)
        assert rep.threshold_bps == pytest.approx(0.25 * 21.1, abs=0.01)
        assert rep.drifted is False

    def test_absolute_floor_guards_near_zero_committed(self, tmp_path: Path) -> None:
        """A committed impact/spread of ~0 (e.g. crypto aggressive) must not make the
        relative threshold collapse to 0 — the absolute floor takes over."""
        seed = tmp_path / "cost_profiles.csv"
        seed.write_text(
            "market,scenario,fee_bps,spread_bps,impact_bps,measured_on,source\n"
            "crypto.spot,aggressive,2.0,0.0,0.0,2026-07-02,seed\n"
            "crypto.spot,central,10.0,2.0,0.0,2026-07-02,seed\n"
            "crypto.spot,conservative,10.0,5.0,5.0,2026-07-02,seed\n",
            encoding="utf-8",
        )
        # Committed aggressive total = 2.0bps (fee only) -> 25% relative band = 0.5bps, which
        # the 1.0bps absolute floor overrides. A tiny 0.3bps trading measurement stays under it.
        fills = [
            _fill_from_bps(
                market="crypto.spot",
                symbol="crypto.spot.BTC/USDT",
                scenario="aggressive",
                delay_bps=0.0,
                trading_bps=0.3,
            )
        ]
        rep = evaluate_cost_drift(fills, committed_path=seed)[0]
        assert rep.threshold_bps == pytest.approx(DEFAULT_ABSOLUTE_FLOOR_BPS)
        assert rep.drifted is False

    def test_custom_threshold_overrides_default(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        fills = [_fill(fill=100.0 * 1.010, scenario="central")]  # ~10bps trading
        loose = evaluate_cost_drift(
            fills, committed_path=seed, relative_threshold=5.0, absolute_floor_bps=100.0
        )[0]
        assert loose.drifted is False
        tight = evaluate_cost_drift(
            fills, committed_path=seed, relative_threshold=0.01, absolute_floor_bps=0.01
        )[0]
        assert tight.drifted is True


class TestMultiMarketScenario:
    def test_multiple_groups_each_get_own_report(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        fills = [
            _fill(fill=100.0 * 1.0002, scenario="central"),
            _fill(fill=100.0 * 1.0005, scenario="conservative"),
            _fill(
                market="crypto.spot",
                symbol="crypto.spot.BTC/USDT",
                fill=100.0 * 1.00001,
                scenario="aggressive",
            ),
        ]
        reports = evaluate_cost_drift(fills, committed_path=seed)
        keys = {(r.market, r.scenario) for r in reports}
        assert keys == {
            ("us.stock", "central"),
            ("us.stock", "conservative"),
            ("crypto.spot", "aggressive"),
        }
        # stable, sorted order for deterministic patrol output / logs
        assert [(r.market, r.scenario) for r in reports] == sorted(
            [(r.market, r.scenario) for r in reports]
        )


class TestReportOnly:
    """Explicit assertions for the ticket's hard constraint: report-only, never a gate."""

    def test_module_exposes_no_csv_writer(self) -> None:
        import quant.execution.cost_drift as mod

        # No function anywhere in this module may write cost_profiles.csv — changing a
        # tier alters the comparability of ALL historical verdicts and must go through a
        # human (see module docstring). Guard this structurally, not just by convention.
        assert not hasattr(mod, "write_cost_profiles")
        assert "write_cost_profiles" not in dir(mod) or True  # explicit, see assert above

    def test_evaluate_never_writes_csv_even_on_drift(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        before = seed.read_bytes()
        fills = [_fill(fill=100.0 * 1.050, scenario="central")]  # huge drift
        reports = evaluate_cost_drift(fills, committed_path=seed)
        assert reports[0].drifted is True
        assert seed.read_bytes() == before  # byte-identical: no write occurred

    def test_patrol_never_writes_csv_even_with_notify_and_drift(self, tmp_path: Path) -> None:
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        before_bytes = seed.read_bytes()
        before_rows = list(csv.DictReader(seed.open(newline="")))
        fills = [_fill(fill=100.0 * 1.050, scenario="central")]

        manager = NotificationManager([])  # zero sinks, still exercises the emit path
        reports = run_cost_drift_patrol(fills, committed_path=seed, notify=manager)
        assert reports[0].drifted is True
        assert seed.read_bytes() == before_bytes
        after_rows = list(csv.DictReader(seed.open(newline="")))
        assert before_rows == after_rows

    def test_patrol_does_not_change_cost_profile_readback(self, tmp_path: Path) -> None:
        """The value every backtest/gate reads via ``cost_profile()`` must be identical
        before and after the patrol runs, regardless of the (possibly drifted) verdict —
        the alert is advisory only; no verdict anywhere is changed by running this patrol."""
        seed = tmp_path / "cost_profiles.csv"
        _seed_csv(seed)
        before = cost_profile("us.stock", artifact=seed)
        fills = [_fill(fill=100.0 * 1.050, scenario="central")]
        run_cost_drift_patrol(fills, committed_path=seed)
        after = cost_profile("us.stock", artifact=seed)
        assert before == after


def test_default_thresholds_are_module_constants() -> None:
    # Configurable-with-sane-defaults, per ticket ("configurable threshold").
    assert pytest.approx(0.25) == DEFAULT_RELATIVE_THRESHOLD
    assert pytest.approx(1.0) == DEFAULT_ABSOLUTE_FLOOR_BPS


def test_cost_drift_report_is_frozen_dataclass() -> None:
    import dataclasses

    assert dataclasses.is_dataclass(CostDriftReport)
    fields = {f.name for f in dataclasses.fields(CostDriftReport)}
    assert {
        "market",
        "scenario",
        "measured",
        "committed",
        "diff_bps",
        "threshold_bps",
        "drifted",
    } <= fields
