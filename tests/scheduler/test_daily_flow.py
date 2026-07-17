"""Smoke + unit coverage for the daily Prefect orchestration flow.

The flow (ingest -> signals -> paper orders) is glue over already-tested pieces, so the
value here is that the wiring runs end to end and the order/risk step behaves. Network
(``ingest``) and the DuckDB store are mocked; the PaperBroker is real (in-memory).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.scheduler.flows.daily import daily_flow, generate_signals, place_paper_orders


def _bars(n: int = 80, last_close: float = 100.0) -> pd.DataFrame:
    ts = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = np.linspace(last_close * 0.6, last_close, n)
    return pd.DataFrame(
        {
            "ts": ts,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1e6,
        }
    )


def _patch_store(bars: pd.DataFrame):  # type: ignore[no-untyped-def]
    store = MagicMock()
    store.read_bars.return_value = bars
    return patch("quant.scheduler.flows.daily.DuckDBStore", return_value=store)


# Prefect 2.20 emits Pydantic-v1 deprecation warnings from its own internals during a flow run
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_runs_end_to_end() -> None:
    with (
        patch("quant.scheduler.flows.daily.ingest") as ing,
        _patch_store(_bars()),
    ):
        daily_flow(["us.stock.AAPL", "us.stock.MSFT"], cash=100_000.0)
    assert ing.called  # the fetch task ran the (mocked) ingest


def test_generate_signals_returns_int_action_per_symbol() -> None:
    syms = [Symbol.parse("us.stock.AAPL")]
    with _patch_store(_bars()):
        out = generate_signals.fn(syms)
    assert set(out) == {"us.stock.AAPL"}
    assert out["us.stock.AAPL"] in (-1, 0, 1)


def test_place_paper_orders_submits_a_buy() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 1}, broker, notional=10_000.0)
    acct = broker.account()
    assert acct.cash < 100_000.0  # a buy consumed cash
    assert len(acct.positions) == 1


def test_place_paper_orders_respects_risk_ceiling() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    # 50k notional on 100k equity = 50% > the 20% RiskManager ceiling -> blocked, no fill
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 1}, broker, notional=50_000.0)
    acct = broker.account()
    assert acct.cash == 100_000.0
    assert acct.positions == []
