"""Source-swap equivalence: a different data VENDOR must not change the strategy report.

The strategy-level companion to ``health.cross_source_reconcile``: Yahoo bars (the
frozen golden fixture) and EODHD bars (recorded /api/eod payloads) for the same symbol
and window are run through the same strategy pipeline, and the reports must agree.
Both vendors quote a split-adjusted, non-dividend-adjusted close, so this is an
apples-to-apples contract — measured 2026-07-06 the two are bit-identical on
SPY/AAPL 2024-25 (return corr 1.0, report Δ ~1e-8), and the tolerances below leave
room only for float noise, not for a real divergence.

If this test reds after swapping/upgrading a source: the vendors disagree about
history (adjustment policy drift, missing sessions) — investigate with
``cross_source_reconcile`` BEFORE trusting either; do not widen the tolerance.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from quant.backtest.engine import VectorEngine
from quant.core.symbols import Symbol
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.storage.csv_store import CsvBarStore
from quant.strategy.adapter import strategy_signal_fn
from quant.strategy.sma_crossover import SmaCrossover

FIXTURES = Path(__file__).parent / "fixtures"
WINDOW = (pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-12-31", tz="UTC"))


def _yahoo_bars(code: str) -> pd.DataFrame:
    df = CsvBarStore(root=FIXTURES / "golden_store").read_bars(
        Symbol.parse(f"us.stock.{code}"), "1d"
    )
    return df[(df["ts"] >= WINDOW[0]) & (df["ts"] <= WINDOW[1])].reset_index(drop=True)


def _eodhd_bars(code: str) -> pd.DataFrame:
    rows = json.loads((FIXTURES / "eodhd" / f"{code}.US.json").read_text())
    resp = Mock()
    resp.status_code = 200
    resp.json.return_value = rows
    with patch("quant.data.sources.eodhd_eod_src.requests.get", return_value=resp):
        return EODHDEODSource(api_key="tok").fetch_bars(
            Symbol.parse(f"us.stock.{code}"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2025, 12, 31, tzinfo=UTC),
        )


@pytest.mark.parametrize("code", ["SPY", "AAPL"])
def test_vendors_agree_on_calendar_and_returns(code: str) -> None:
    y = _yahoo_bars(code).set_index("ts")["close"]
    e = _eodhd_bars(code).set_index("ts")["close"]
    assert list(y.index) == list(e.index), "vendors disagree on the trading calendar"
    dret = (y.pct_change() - e.pct_change()).abs().dropna()
    assert dret.max() < 10e-4, f"daily returns diverge up to {dret.max():.2e}"


@pytest.mark.parametrize("code", ["SPY", "AAPL"])
def test_strategy_report_is_vendor_invariant(code: str) -> None:
    totals = []
    for bars in (_yahoo_bars(code), _eodhd_bars(code)):
        close = pd.DataFrame({code: bars.set_index("ts")["close"]})
        fn = strategy_signal_fn(SmaCrossover(20, 50), bars, code=code)
        port, _w, _r = VectorEngine().oos_returns(
            fn, {"close": close}, n_folds=5, embargo=5, fee=0.001
        )
        totals.append(float((1.0 + port).prod() - 1.0))
    assert totals[0] == pytest.approx(totals[1], abs=1e-4), (
        f"source swap moved the report: yahoo={totals[0]:.6f} eodhd={totals[1]:.6f}"
    )
