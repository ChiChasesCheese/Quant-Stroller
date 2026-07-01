"""Conformance test for the single-symbol Strategy seam.

Every concrete ``Strategy`` is driven through the contract its ABC promises:
``signals(bars)`` returns a ``Signal`` whose entry/exit series are boolean, aligned to the
bars index, free of NaN — and causal (truncation-invariant: deleting bars after t leaves the
signal up to t unchanged). Adding a strategy to ``STRATEGIES`` covers it automatically.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.grid import GridStrategy
from quant.strategy.sma_crossover import SmaCrossover


def _bars(n: int = 320) -> pd.DataFrame:
    # canonical bars contract: a ``ts`` COLUMN (not index) + OHLCV, default RangeIndex —
    # exactly what a DataSource returns; strategies normalize their signal to this index.
    rng = np.random.default_rng(1)
    ts = pd.date_range("2021-01-01", periods=n, freq="B", tz="UTC")
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, size=n)))
    high = close * (1 + rng.uniform(0, 0.01, n))
    low = close * (1 - rng.uniform(0, 0.01, n))
    return pd.DataFrame(
        {"ts": ts, "open": close, "high": high, "low": low, "close": close, "volume": 1e6}
    )


def _strategies() -> list[tuple[str, Strategy]]:
    return [
        ("sma_crossover", SmaCrossover()),
        ("bb_reversion", BBReversion()),
        ("grid", GridStrategy(lower=80.0, upper=140.0)),
    ]


IDS = [name for name, _ in _strategies()]


def _series(sig: Signal) -> list[pd.Series]:
    out = [sig.long_entries, sig.long_exits]
    out += [s for s in (sig.short_entries, sig.short_exits) if s is not None]
    return out


@pytest.mark.parametrize("strat", [s for _, s in _strategies()], ids=IDS)
def test_signals_honor_the_contract(strat: Strategy) -> None:
    bars = _bars()
    sig = strat.signals(bars)
    assert isinstance(sig, Signal)
    for s in _series(sig):
        assert s.index.equals(bars.index), "signal must align to bars"
        assert not s.isna().any(), "no NaN in an entry/exit series"
        assert s.dropna().isin([True, False]).all(), "entries/exits are boolean"


@pytest.mark.parametrize("strat", [s for _, s in _strategies()], ids=IDS)
def test_signals_are_causal(strat: Strategy) -> None:
    bars = _bars()
    k = len(bars) - 30
    full = strat.signals(bars)
    trunc = strat.signals(bars.iloc[:k])
    for fs, ts in zip(_series(full), _series(trunc), strict=True):
        pd.testing.assert_series_equal(
            fs.iloc[:k], ts, check_names=False, obj="look-ahead detected"
        )
