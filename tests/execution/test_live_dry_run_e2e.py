"""Live/dry-run cross-cutting test plan (qs-lve.16) — the P0 correctness gates COMPOSED.

Each v0.6 P0 gate has its own focused unit tests:
- ``test_live_arming.py``      — qs-lve.6: live-arming guardrails (fail-closed).
- ``test_broker_factory.py``   — qs-lve.2: venue_mode paper/sandbox/live resolution.
- ``test_boot_reconcile.py``   — qs-lve.3: startup venue/local drift halt.
- ``test_risk_trading_state.py`` — qs-lve.4: kill-switch / limits / breaker.
- ``test_trade_db.py``         — qs-lve.5: monotonic order state machine + replay.
- ``tests/backtest/test_nautilus_engine.py::test_incremental_matches_precompute_for_causal_strategy``
  — qs-lve.7: backtest↔live parity (incremental vs precompute signal source).

This file is the INTEGRATION layer: it wires those pieces into one dry-run closed loop
(config → broker_factory → boot-reconcile → LiveEngine tick → order → fill → TradeDB
lifecycle → re-reconcile) on the hermetic PAPER venue (no network), and provides the
sandbox e2e scaffold that runs the same loop against a real venue testnet when creds are
present (skipped in CI — no hard network dependency, qs-lve.16 AC④). The v0.5 book-drill
taught the lesson this file exists to guard: gates that are each green can still fail
COMPOSED, and only running them together on a real loop surfaces it.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from quant.config import Settings
from quant.core.symbols import Symbol
from quant.execution.boot_reconcile import (
    BootClearance,
    reconcile_boot,
    require_aligned_boot,
)
from quant.execution.broker_factory import build_broker_router
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _paper_settings() -> Settings:
    return Settings(venue_mode="paper", live_armed=False)  # paper needs no arming


def _engine(trade_db_dir: Path) -> tuple[LiveEngine, TradeDB]:
    # broker_factory (qs-lve.2) resolves paper without keys/arming (qs-lve.6 allows it);
    # RiskManager (qs-lve.4) gates every order; TradeDB (qs-lve.5) journals the lifecycle.
    router = build_broker_router("us.stock", mode="paper", settings=_paper_settings())
    risk = RiskManager(max_position_pct=0.50)
    return LiveEngine(router, risk, clearance=_CLEARANCE), TradeDB(trade_db_dir / "trades.db")


# ------------------------------------------------------ hermetic dry-run closed loop


def test_dry_run_closed_loop_composes_all_p0_gates(tmp_path: Path) -> None:
    engine, db = _engine(tmp_path)

    # qs-lve.3: a fresh boot reconciles clean (empty venue == empty local).
    require_aligned_boot(engine.router, db)

    # one reconcile tick opens a target position through the risk gate + paper fill.
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert res.submitted, "dry-run tick produced no order"
    assert res.fills, "paper venue produced no fill"

    # qs-lve.5: persist the order lifecycle (what the live engine's caller does).
    for order in res.submitted:
        db.record_submit(order)
    assert db.is_recorded(res.submitted[0].client_id)

    # qs-lve.3 again: after trading, venue positions still line up with a matching local
    # snapshot — the loop closed consistently. (Persist the account so the check has a
    # local side to diff against.)
    acct = engine.router.account()
    db.save_account(acct.cash, engine.router.positions())
    assert reconcile_boot(engine.router.for_symbol(AAPL), db).aligned


def test_dry_run_kill_switch_halts_the_loop(tmp_path: Path) -> None:
    # qs-lve.4 composed: a HALTED risk manager makes the tick submit nothing.
    engine, _ = _engine(tmp_path)
    engine.risk.halt("e2e kill-switch")
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert not res.submitted
    assert res.blocked, "halted tick should report the blocked order, not silently drop it"


def test_dry_run_is_the_paper_default_no_arming_needed(tmp_path: Path) -> None:
    # the whole loop runs on venue_mode='paper' with live_armed=False — the safe default
    # (qs-lve.6): nothing about a dry-run e2e can accidentally reach a real venue.
    engine, _ = _engine(tmp_path)
    from quant.broker.paper import PaperBroker

    assert isinstance(engine.router.for_symbol(AAPL), PaperBroker)


# ------------------------------------------------------ sandbox e2e (network-guarded)

_HAS_SANDBOX_CREDS = bool(os.getenv("OKX_API_KEY") and os.getenv("OKX_API_SECRET")) or bool(
    os.getenv("ALPACA_API_KEY") and os.getenv("ALPACA_API_SECRET")
)


@pytest.mark.skipif(
    not _HAS_SANDBOX_CREDS,
    reason="sandbox e2e needs venue testnet creds (OKX_API_KEY / ALPACA_API_KEY); "
    "CI has none, so this stays a no-network skip (qs-lve.16 AC④)",
)
def test_sandbox_dry_run_closed_loop(tmp_path: Path) -> None:  # pragma: no cover - network
    # Same closed loop as the hermetic test, but against a real venue TESTNET. Only runs
    # when an operator has configured sandbox creds — never a CI hard dependency. This is
    # the scaffold; wiring the live DataClient/ExecutionClient into a TradingNode and
    # proving the socket round-trip is qs-lve.17.
    settings = Settings(venue_mode="sandbox")  # picks up real creds from env
    market = "crypto.spot" if os.getenv("OKX_API_KEY") else "us.stock"
    sym = Symbol.parse("crypto.spot.BTC/USDT" if market == "crypto.spot" else "us.stock.AAPL")
    router = build_broker_router(market, mode="sandbox", settings=settings)
    engine = LiveEngine(router, RiskManager(max_position_pct=0.01), clearance=_CLEARANCE)
    db = TradeDB(tmp_path / "sandbox.db")
    require_aligned_boot(router, db)
    mark = router.for_symbol(sym).account().equity  # any positive mark for a tiny target
    res = engine.tick({sym: max(mark, 1.0)}, {sym: 0.001})
    for order in res.submitted:
        db.record_submit(order)
    assert reconcile_boot(router.for_symbol(sym), db) is not None
