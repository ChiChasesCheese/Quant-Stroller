"""TCA fill loop — decision / arrival / fill three prices → cost_profiles backfill.

Hermetic: synthetic fills only, no network. Spec for qs-lop.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from quant.broker.paper import PaperBroker
from quant.core.cost_model import cost_profile
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.tca import (
    FillTCA,
    aggregate_fills_to_profiles,
    write_cost_profiles,
)
from quant.papertrack import BookSpec, Schedule, run_track

AAPL = Symbol.parse("us.stock.AAPL")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _engine(*, slippage_bps: float = 2.0) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=slippage_bps)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.50, max_gross_exposure=2.0),
        min_trade_notional=0.0,
        clearance=_CLEARANCE,
    )
    return engine, broker


class TestFillTCAMath:
    def test_buy_side_shortfall_is_adverse_rise(self) -> None:
        f = FillTCA(
            market="us.stock",
            symbol="us.stock.AAPL",
            side=OrderSide.BUY,
            qty=10.0,
            decision_price=100.0,
            arrival_price=100.1,
            fill_price=100.3,
            scenario="central",
        )
        # delay = (100.1-100)/100 * 1e4 = 10 bps; trading = (100.3-100.1)/100.1 * 1e4 ≈ 19.98
        assert f.delay_bps == pytest.approx(10.0)
        assert f.trading_bps == pytest.approx(0.2 / 100.1 * 1e4, rel=1e-6)
        assert f.is_bps == pytest.approx(30.0)

    def test_sell_side_shortfall_is_adverse_fall(self) -> None:
        f = FillTCA(
            market="us.stock",
            symbol="us.stock.AAPL",
            side=OrderSide.SELL,
            qty=10.0,
            decision_price=100.0,
            arrival_price=99.9,
            fill_price=99.7,
            scenario="central",
        )
        assert f.delay_bps == pytest.approx(10.0)
        assert f.is_bps == pytest.approx(30.0)


class TestLiveEngineThreePrices:
    def test_submitted_fill_carries_decision_arrival_fill(self) -> None:
        engine, _broker = _engine(slippage_bps=10.0)  # 10 bps slip
        res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, scenario="central")

        assert len(res.submitted) == 1
        o = res.submitted[0]
        assert o.decision_price == pytest.approx(100.0)
        assert o.arrival_price == pytest.approx(100.0)
        assert o.avg_fill_price == pytest.approx(100.1)  # buy: mark + 10bps

        assert len(res.fills) == 1
        fill = res.fills[0]
        assert fill.decision_price == pytest.approx(100.0)
        assert fill.arrival_price == pytest.approx(100.0)
        assert fill.fill_price == pytest.approx(100.1)
        assert fill.market == "us.stock"
        assert fill.scenario == "central"
        assert fill.trading_bps == pytest.approx(10.0, abs=1e-6)


class TestAggregateBackfill:
    def test_favorable_price_improvement_never_writes_negative_cost(self) -> None:
        fills = [
            FillTCA(
                market="us.stock",
                symbol="us.stock.AAPL",
                side=OrderSide.BUY,
                qty=10.0,
                decision_price=100.0,
                arrival_price=100.0,
                fill_price=99.9,
                scenario="central",
            )
        ]

        central = aggregate_fills_to_profiles(fills)[("us.stock", "central")]
        assert central.spread_bps == 0.0
        assert central.impact_bps == 0.0

    def test_aggregate_by_market_scenario_writes_csv(self, tmp_path: Path) -> None:
        fills = [
            FillTCA(
                market="us.stock",
                symbol="us.stock.AAPL",
                side=OrderSide.BUY,
                qty=10.0,
                decision_price=100.0,
                arrival_price=100.0,
                fill_price=100.05,  # 5 bps trading
                scenario="central",
                ts=datetime(2026, 7, 19, tzinfo=UTC),
            ),
            FillTCA(
                market="us.stock",
                symbol="us.stock.MSFT",
                side=OrderSide.BUY,
                qty=5.0,
                decision_price=200.0,
                arrival_price=200.0,
                fill_price=200.10,  # 5 bps
                scenario="central",
                ts=datetime(2026, 7, 19, tzinfo=UTC),
            ),
            FillTCA(
                market="us.stock",
                symbol="us.stock.AAPL",
                side=OrderSide.BUY,
                qty=100.0,
                decision_price=100.0,
                arrival_price=100.02,  # 2 bps delay
                fill_price=100.22,  # +20 bps trading from arrival → large clip
                scenario="conservative",
                ts=datetime(2026, 7, 19, tzinfo=UTC),
            ),
        ]
        # Seed a minimal artifact so fee rows exist to preserve.
        seed = tmp_path / "cost_profiles.csv"
        seed.write_text(
            "market,scenario,fee_bps,spread_bps,impact_bps,measured_on,source\n"
            "us.stock,aggressive,0.0,0.5,0.1,2026-01-01,prior\n"
            "us.stock,central,0.2,2.0,0.6,2026-01-01,prior\n"
            "us.stock,conservative,0.2,8.0,1.5,2026-01-01,prior\n",
            encoding="utf-8",
        )
        measured = aggregate_fills_to_profiles(fills, fee_from=seed)
        assert ("us.stock", "central") in measured
        assert ("us.stock", "conservative") in measured
        central = measured[("us.stock", "central")]
        assert central.fee_bps == pytest.approx(0.2)  # preserved from artifact
        assert central.spread_bps == pytest.approx(5.0, abs=0.01)
        assert central.impact_bps == pytest.approx(0.0, abs=0.01)  # no delay

        cons = measured[("us.stock", "conservative")]
        assert cons.spread_bps == pytest.approx(20.0, abs=0.05)  # trading from arrival
        assert cons.impact_bps == pytest.approx(2.0, abs=0.05)  # delay as timing/impact

        out = tmp_path / "out.csv"
        write_cost_profiles(out, measured, base=seed)
        p = cost_profile("us.stock", artifact=out)
        assert p.central.spread_bps == pytest.approx(5.0, abs=0.01)
        assert p.conservative.impact_bps == pytest.approx(2.0, abs=0.05)
        assert "realized TCA" in p.source


class TestPaperTrackCollectsFills:
    def test_run_track_exposes_three_price_fills(self, tmp_path: Path) -> None:
        import numpy as np
        import pandas as pd

        idx = pd.bdate_range("2024-01-02", periods=40, tz="UTC")
        t = np.arange(40, dtype=float)
        panel = {
            "close": pd.DataFrame(
                {
                    "AAA": 100.0 * np.cumprod(np.full_like(t, 1.002)),
                    "BBB": 50.0 * np.cumprod(np.full_like(t, 1.001)),
                },
                index=idx,
            )
        }

        def weights(_panel, _asof, _field):  # type: ignore[no-untyped-def]
            return {"AAA": 0.5, "BBB": 0.4}

        spec = BookSpec(
            name="tca_blend",
            market="us.stock",
            universe=("AAA", "BBB"),
            target_weights=weights,
            schedule=Schedule.monthly(),
            initial_cash=1_000_000.0,
            max_position_pct=0.60,
            max_gross_exposure=1.0,
            slippage_bps=5.0,
            min_trade_notional=0.0,
            expected_fee_bps=0.0,
            cost_scenario="central",
        )
        res = run_track(spec, panel=panel, out_root=tmp_path)
        assert len(res.fills) > 0
        f0 = res.fills[0]
        assert f0.decision_price > 0
        assert f0.arrival_price > 0
        assert f0.fill_price > 0
        assert f0.scenario == "central"
        assert f0.market == "us.stock"
        # With instantaneous paper fill, arrival == decision; fill = arrival ± slip.
        assert f0.decision_price == pytest.approx(f0.arrival_price)
        assert f0.trading_bps == pytest.approx(5.0, abs=1e-3)
