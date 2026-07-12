"""VectorbtEngine — skips entirely when the optional [vectorbt] extra is absent.

When vectorbt IS installed, these pin the engine *contract* (returns a BacktestResult
matching the bars length) and vectorbt's own behaviour (zero signal is flat; fees on
turnover reduce return). They deliberately do NOT assert byte-for-byte agreement with
VectorEngine — quantifying that divergence is the shadow-testing harness's job; here we
only prove the seam is honoured and the library behaves sanely.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("vectorbt")

from quant.backtest.metrics import BacktestResult
from quant.backtest.vectorbt_engine import VectorbtEngine


def _bars(n: int = 120, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    close = pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.01, n)), index=idx)
    return pd.DataFrame(
        {
            "open": close.shift(1).fillna(100.0),
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1e6,
        },
        index=idx,
    )


def test_returns_backtestresult_matching_bars_length() -> None:
    bars = _bars()
    sig = pd.Series(1.0, index=bars.index)
    res = VectorbtEngine(fee_bps=0.0).run(sig, bars)
    assert isinstance(res, BacktestResult)
    assert len(res.equity) == len(bars)
    assert float(res.equity.iloc[0]) > 0.0


def test_zero_signal_is_flat() -> None:
    bars = _bars(seed=1)
    sig = pd.Series(0.0, index=bars.index)
    res = VectorbtEngine().run(sig, bars)
    assert res.total_return == pytest.approx(0.0, abs=1e-9)


def test_fees_on_turnover_reduce_return() -> None:
    bars = _bars(seed=5)
    # alternate fully-in / flat every bar -> turnover on every bar
    flip = np.tile([1.0, 0.0], len(bars) // 2 + 1)[: len(bars)]
    sig = pd.Series(flip, index=bars.index)
    free = VectorbtEngine(fee_bps=0.0).run(sig, bars).total_return
    costly = VectorbtEngine(fee_bps=50.0).run(sig, bars).total_return
    assert costly < free
