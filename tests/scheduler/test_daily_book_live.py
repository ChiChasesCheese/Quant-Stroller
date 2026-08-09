"""Hermetic: daily Prefect book path == papertrack LiveEngine for same weights.

AC (qs-1yp.14): daily_flow takes BookSpec / target weights through LiveEngine.tick;
SMA demo is non-prod; positions must match papertrack wiring for identical inputs.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.papertrack import BookSpec, Schedule
from quant.scheduler.flows.daily import (
    book_engine,
    daily_flow,
    rebalance_book,
    resolve_book_targets,
)

_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _fixed_blend(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    return {"AAA": 0.50, "BBB": 0.40}


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="daily_vs_papertrack",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_fixed_blend,
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


def _papertrack_engine(spec: BookSpec) -> tuple[LiveEngine, PaperBroker]:
    """Mirror papertrack.track._replay engine wiring (the hermetic twin)."""
    broker = PaperBroker(initial_cash=spec.initial_cash, slippage_bps=spec.slippage_bps)
    router = BrokerRouter([broker])
    risk = RiskManager(
        max_position_pct=spec.max_position_pct, max_gross_exposure=spec.max_gross_exposure
    )
    engine = LiveEngine(
        router, risk, min_trade_notional=spec.min_trade_notional, clearance=_CLEARANCE
    )
    return engine, broker


def test_book_engine_matches_papertrack_knobs() -> None:
    spec = _spec()
    engine, broker, router = book_engine(spec)
    assert engine.min_trade_notional == spec.min_trade_notional
    assert broker.account().cash == spec.initial_cash
    assert router.account().equity == spec.initial_cash


def test_book_engine_rejects_non_paper_venue_mode() -> None:
    """book_engine drives the injected-marks paper sim; a non-paper venue_mode
    must hard-reject (real venue needs the live feed path, qs-lve.10)."""
    from quant.execution.broker_factory import LiveBrokerConfigError

    with pytest.raises(LiveBrokerConfigError):
        book_engine(_spec(), mode="live")


def test_rebalance_book_matches_papertrack_same_weights() -> None:
    """Same BookSpec + marks + weights → identical positions vs papertrack twin."""
    spec = _spec()
    aaa = Symbol.parse("us.stock.AAA")
    bbb = Symbol.parse("us.stock.BBB")
    marks = {aaa: 100.0, bbb: 50.0}
    weights = {aaa: 0.50, bbb: 0.40}
    now = datetime(2024, 6, 3, 16, 0, tzinfo=UTC)

    daily_res, daily_broker = rebalance_book(spec, marks=marks, target_weights=weights, now=now)

    pt_engine, pt_broker = _papertrack_engine(spec)
    # scenario/fee_bps must match rebalance_book's wiring for true parity (qs-6b3):
    # rebalance_book now threads spec.cost_scenario/expected_fee_bps into tick().
    pt_res = pt_engine.tick(
        marks, weights, now=now, scenario=spec.cost_scenario, fee_bps=spec.expected_fee_bps
    )

    assert len(daily_res.submitted) == len(pt_res.submitted) == 2
    daily_pos = {str(p.symbol): p.qty for p in daily_broker.positions()}
    pt_pos = {str(p.symbol): p.qty for p in pt_broker.positions()}
    assert daily_pos == pt_pos
    assert daily_pos[str(aaa)] == pytest.approx(500.0)  # 0.50 * 100k / 100
    assert daily_pos[str(bbb)] == pytest.approx(800.0)  # 0.40 * 100k / 50
    assert daily_broker.account().equity == pytest.approx(pt_broker.account().equity)


def test_resolve_book_targets_uses_spec_callback() -> None:
    idx = pd.bdate_range("2024-01-02", periods=3, tz="UTC")
    panel = {
        "close": pd.DataFrame(
            {"AAA": [100.0, 101.0, 102.0], "BBB": [50.0, 51.0, 52.0]},
            index=idx,
        )
    }
    spec = _spec()
    out = resolve_book_targets(spec, panel, idx[-1], field="close")
    assert out is not None
    assert {str(s): w for s, w in out.items()} == {
        "us.stock.AAA": 0.50,
        "us.stock.BBB": 0.40,
    }


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_book_path_ticks_live_engine() -> None:
    """daily_flow(book=...) production path: LiveEngine.tick, not SMA signals."""
    spec = _spec()
    aaa = Symbol.parse("us.stock.AAA")
    bbb = Symbol.parse("us.stock.BBB")
    marks = {"us.stock.AAA": 100.0, "us.stock.BBB": 50.0}
    weights = {"AAA": 0.50, "BBB": 0.40}

    out = daily_flow(
        book=spec,
        marks=marks,
        target_weights=weights,
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
    )
    book_routines = [r for r in out if r.name == "book-rebalance"]
    assert len(book_routines) == 1
    assert book_routines[0].ok is True
    assert book_routines[0].n_output == 2  # two submits
    assert "signals" not in {r.name for r in out}  # SMA path not taken
    # injected marks/weights — no ingest needed; positions recorded in routine data
    pos = book_routines[0].data["positions"]
    assert pos[str(aaa)] == pytest.approx(500.0)
    assert pos[str(bbb)] == pytest.approx(800.0)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_sma_demo_path_is_explicit_non_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    """SMA path only when sma_demo=True; still hermetic with mocked store/ingest."""
    from unittest.mock import MagicMock, patch

    bars = pd.DataFrame(
        {
            "ts": pd.date_range("2024-01-01", periods=80, freq="D", tz="UTC"),
            "open": np.linspace(60, 100, 80),
            "high": np.linspace(61, 101, 80),
            "low": np.linspace(59, 99, 80),
            "close": np.linspace(60, 100, 80),
            "volume": 1e6,
        }
    )
    store = MagicMock()
    store.read_bars.return_value = bars
    with (
        patch("quant.scheduler.flows.daily.ingest"),
        patch("quant.scheduler.flows.daily.DuckDBStore", return_value=store),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            run_patrol=False,
            sma_demo=True,
        )
    assert "signals" in {r.name for r in out}
    assert "book-rebalance" not in {r.name for r in out}


def test_rebalance_book_with_manager_blocks_entry_on_drawdown() -> None:
    """qs-jl1: rebalance_book must accept the SAME ProtectionManager protocol
    place_paper_orders (the retiring SMA demo) already had — the production book
    path must not be LESS safe than the demo it replaces."""
    from datetime import timedelta

    from quant.execution.protections import MaxDrawdownStop, ProtectionManager

    spec = _spec(max_gross_exposure=1.0)
    aaa = Symbol.parse("us.stock.AAA")
    marks = {aaa: 100.0}
    mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )

    # Open while equity is flat (no breach).
    eq_ok = pd.Series(
        [spec.initial_cash, spec.initial_cash],
        index=pd.to_datetime(["2020-01-01", "2020-01-02"], utc=True),
    )
    res1, broker = rebalance_book(
        spec,
        marks=marks,
        target_weights={aaa: 0.10},
        now=datetime(2020, 1, 2, tzinfo=UTC),
        manager=mgr,
        equity_curve=eq_ok,
    )
    assert len(res1.submitted) == 1
    assert broker.positions()

    # Breach drawdown -> entry increase blocked; exit still submits.
    eq_dd = pd.Series(
        [spec.initial_cash, spec.initial_cash * 1.1, spec.initial_cash * 0.9],
        index=pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"], utc=True),
    )
    res2, _ = rebalance_book(
        spec,
        marks=marks,
        target_weights={aaa: 0.50},  # would increase
        now=datetime(2020, 1, 3, tzinfo=UTC),
        broker=broker,
        manager=mgr,
        equity_curve=eq_dd,
    )
    assert res2.submitted == []
    assert str(aaa) in res2.locked

    res3, _ = rebalance_book(
        spec,
        marks=marks,
        target_weights={aaa: 0.0},  # full exit still allowed
        now=datetime(2020, 1, 3, tzinfo=UTC),
        broker=broker,
        manager=mgr,
        equity_curve=eq_dd,
    )
    assert len(res3.submitted) == 1
    assert res3.submitted[0].side.value == "sell"
    assert broker.positions() == []


def test_daily_flow_book_path_injects_flow_protection_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """qs-jl1 AC: the production book path (daily_flow(book=...)) must inject
    the same flow_protection_manager() default the (now non-prod) SMA demo path
    already gets — parity in the safe direction, not just "protection exists
    somewhere in the call chain"."""
    import quant.scheduler.flows.daily as daily_mod

    spec = _spec()
    aaa = Symbol.parse("us.stock.AAA")
    bbb = Symbol.parse("us.stock.BBB")
    marks = {"us.stock.AAA": 100.0, "us.stock.BBB": 50.0}
    weights = {"AAA": 0.50, "BBB": 0.40}

    calls: list[object] = []
    real_manager = daily_mod.flow_protection_manager()

    def _spy() -> object:
        calls.append(real_manager)
        return real_manager

    monkeypatch.setattr(daily_mod, "flow_protection_manager", _spy)

    out = daily_flow(
        book=spec,
        marks=marks,
        target_weights=weights,
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
    )
    assert len(calls) == 1  # the book path built (and used) the production manager
    book_routines = [r for r in out if r.name == "book-rebalance"]
    assert len(book_routines) == 1
    assert book_routines[0].ok is True
    # unaffected by the (fresh, single-point) manager: identical to the pre-qs-jl1
    # positions, since MaxDrawdownStop has no history on a first tick.
    pos = book_routines[0].data["positions"]
    assert pos[str(aaa)] == pytest.approx(500.0)
    assert pos[str(bbb)] == pytest.approx(800.0)


def test_daily_flow_book_path_persists_broker_across_calls(tmp_path: Path) -> None:
    """qs-1kr: daily_flow(book=..., trade_db_path=...) must actually run day-over-day
    — a scheduled Prefect call is a FRESH process each time, so without persistence
    every "day" silently restarts at cash=... with zero prior holdings.

    Proof by a price move between "days": day1 opens 500 shares @ 100 (cash 100k,
    weight 0.5). Day2 keeps the SAME 0.5 target but the mark doubles to 200 — if
    the broker is a genuine continuation, equity is now 150k (50k cash + 100k
    position) and the target shrinks to 375 shares -> a SELL of 125. A
    fresh-broker-per-call bug would instead see cash=100k again and BUY toward
    250 shares -> opposite side, different size. The SELL is the only outcome
    consistent with real persistence.
    """
    db_path = tmp_path / "book_trades.db"
    spec = _spec(expected_fee_bps=0.0, slippage_bps=0.0)
    aaa = Symbol.parse("us.stock.AAA")

    day1 = daily_flow(
        book=spec,
        marks={"us.stock.AAA": 100.0, "us.stock.BBB": 50.0},
        target_weights={"AAA": 0.5, "BBB": 0.0},
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        trade_db_path=db_path,
    )
    day1_pos = next(r for r in day1 if r.name == "book-rebalance").data["positions"]
    assert day1_pos[str(aaa)] == pytest.approx(500.0)

    day2 = daily_flow(
        book=spec,
        marks={"us.stock.AAA": 200.0, "us.stock.BBB": 50.0},
        target_weights={"AAA": 0.5, "BBB": 0.0},
        cash=100_000.0,  # ignored — a snapshot exists, so this must NOT reset state
        run_patrol=False,
        now=datetime(2024, 6, 4, 16, 0, tzinfo=UTC),
        trade_db_path=db_path,
    )
    day2_routine = next(r for r in day2 if r.name == "book-rebalance")
    day2_pos = day2_routine.data["positions"]
    assert day2_pos[str(aaa)] == pytest.approx(375.0)
    assert day2_routine.data["equity"] == pytest.approx(150_000.0)

    from quant.execution.trade_db import TradeDB

    db = TradeDB(db_path)
    saved = db.load_account()
    assert saved is not None
    cash, positions = saved
    assert cash == pytest.approx(day2_routine.data["equity"] - 375.0 * 200.0)
    assert {str(p.symbol): p.qty for p in positions}[str(aaa)] == pytest.approx(375.0)
    # every submitted order across both days landed in the ledger (audit trail)
    assert len(db.orders()) >= 2
    # qs-offm: every one of those orders is attributed to THIS book, not just
    # distinguishable-by-which-sqlite-file-you-pointed-at.
    for order in db.orders():
        assert order.id is not None
        assert db.book_of(order.id) == spec.name


def test_persisted_book_path_halts_and_sends_nothing_when_the_venue_disagrees(
    tmp_path: Path,
) -> None:
    """qs-e1nu.1: the boot gate is IN the persisted book path, and it fails closed.

    Day 1 trades normally. Then something the book never issued is journaled as still
    in-flight — exactly the crash-recovery shape ``TradeDB.open_orders`` exists to
    surface. Day 2 must therefore find local state the venue does not confirm, HALT,
    and submit nothing. It reports rather than raises so ``publish_routine_alerts``
    still fires: a HALT nobody is told about is worse than the drift.
    """
    from quant.core.types import Order, OrderSide, OrderStatus, OrderType
    from quant.execution.trade_db import TradeDB

    db_path = tmp_path / "halt_trades.db"
    spec = _spec(expected_fee_bps=0.0, slippage_bps=0.0)
    aaa = Symbol.parse("us.stock.AAA")

    day1 = daily_flow(
        book=spec,
        marks={"us.stock.AAA": 100.0, "us.stock.BBB": 50.0},
        target_weights={"AAA": 0.5, "BBB": 0.0},
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        trade_db_path=db_path,
    )
    assert next(r for r in day1 if r.name == "book-rebalance").ok is True
    orders_before = len(TradeDB(db_path).orders())

    # a local in-flight order the (fresh) venue knows nothing about
    TradeDB(db_path).record_submit(
        Order(
            client_id="ghost-1",
            symbol=aaa,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=10.0,
            limit_price=100.0,
            status=OrderStatus.OPEN,
        )
    )

    day2 = daily_flow(
        book=spec,
        marks={"us.stock.AAA": 200.0, "us.stock.BBB": 50.0},
        target_weights={"AAA": 0.5, "BBB": 0.0},
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, 4, 16, 0, tzinfo=UTC),
        trade_db_path=db_path,
    )
    halted = next(r for r in day2 if r.name == "book-rebalance")
    assert halted.ok is False
    assert halted.n_output == 0
    assert "boot reconcile HALT" in halted.detail
    assert "missing_venue_orders=1" in halted.detail
    # the safety property, checked at the ledger rather than taken on trust
    assert len(TradeDB(db_path).orders()) == orders_before


def test_daily_flow_book_path_persists_equity_curve_for_protections(tmp_path: Path) -> None:
    """qs-84th book-drill finding: qs-1kr's TradeDB persisted (cash, positions) but
    NOT the equity curve, so every fresh ``daily_flow(book=..., trade_db_path=...)``
    call only ever handed ``rebalance_book`` a single-point equity series — real
    enough to prove ProtectionManager sits on the call chain (qs-jl1), but not
    enough for ``MaxDrawdownStop`` to ever see cross-day drawdown: it was wired in
    but functionally inert for the one path that is supposed to run day after day.

    Day1 opens a 90%-weight position. Day2's mark crashes 100 -> 70 (a real
    equity drawdown well past a 5% threshold, at this exposure); day3 (a
    brand-new ``daily_flow`` call — no explicit ``equity_curve=`` from the
    caller) tries to INCREASE exposure further and must be blocked purely from
    what TradeDB persisted, proving the curve — not just the lock list —
    survives the process boundary."""
    import quant.scheduler.flows.daily as daily_mod
    from quant.execution.protections import MaxDrawdownStop, ProtectionManager

    db_path = tmp_path / "book_trades.db"
    spec = _spec(
        expected_fee_bps=0.0, slippage_bps=0.0, max_gross_exposure=1.0, max_position_pct=0.95
    )
    aaa = Symbol.parse("us.stock.AAA")

    tiny_drawdown_mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )

    orig = daily_mod.flow_protection_manager
    daily_mod.flow_protection_manager = lambda: tiny_drawdown_mgr  # type: ignore[assignment]
    try:
        day1 = daily_flow(
            book=spec,
            marks={"us.stock.AAA": 100.0, "us.stock.BBB": 50.0},
            target_weights={"AAA": 0.90, "BBB": 0.0},
            cash=100_000.0,
            run_patrol=False,
            now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r1 = next(r for r in day1 if r.name == "book-rebalance")
        assert r1.data["submitted"] == 1  # no history yet -> opens clean
        assert r1.data["positions"][str(aaa)] == pytest.approx(900.0)  # 0.90*100k/100
        assert r1.data["equity"] == pytest.approx(100_000.0)

        # Day2: mark crashes 100 -> 70 at 90% exposure -> a real ~27% equity
        # drawdown from day1's 100k peak. Same target weight, so this tick is
        # never itself locked (causal: sees only history BEFORE this tick) —
        # but its post-tick equity point is exactly what day3 must see.
        day2 = daily_flow(
            book=spec,
            marks={"us.stock.AAA": 70.0, "us.stock.BBB": 50.0},
            target_weights={"AAA": 0.90, "BBB": 0.0},
            cash=100_000.0,
            run_patrol=False,
            now=datetime(2024, 6, 4, 16, 0, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r2 = next(r for r in day2 if r.name == "book-rebalance")
        assert r2.data["equity"] < 100_000.0 * 0.95  # genuine breach vs day1's equity

        # Day3: fresh daily_flow call, no explicit equity_curve= from the caller —
        # try to INCREASE AAA further. Must be blocked purely from TradeDB-persisted
        # history — position must be exactly wherever day2 left it, unchanged.
        day3 = daily_flow(
            book=spec,
            marks={"us.stock.AAA": 70.0, "us.stock.BBB": 50.0},
            target_weights={"AAA": 0.95, "BBB": 0.0},
            cash=100_000.0,
            run_patrol=False,
            now=datetime(2024, 6, 5, 16, 0, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r3 = next(r for r in day3 if r.name == "book-rebalance")
        assert r3.data["submitted"] == 0
        assert r3.data["positions"][str(aaa)] == pytest.approx(r2.data["positions"][str(aaa)])
    finally:
        daily_mod.flow_protection_manager = orig  # type: ignore[assignment]

    from quant.execution.trade_db import TradeDB

    db = TradeDB(db_path)
    curve = db.load_equity_curve()
    assert len(curve) == 3  # one point per day, causal (loaded before, saved after each tick)


def test_symbols_without_book_or_sma_demo_is_retired_not_silently_reachable() -> None:
    """The SMA demo must be actually retired from the production entrypoint: passing
    ``symbols=`` alone (no ``book=``, no explicit ``sma_demo=True``) must raise, not
    silently fall back to demo trades — the exact misconfiguration risk this ticket
    exists to close off (a scheduled deployment forgetting ``book=`` must fail loud,
    not quietly place SMA-crossover paper orders).
    """
    with pytest.raises(ValueError, match="sma_demo=True"):
        daily_flow(["us.stock.AAPL"], cash=100_000.0, run_patrol=False)
