"""NautilusEngine — event-driven fidelity backtest via NautilusTrader.

Guarded by importorskip so the core suite stays green without the [nautilus] extra.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("nautilus_trader")

from quant.backtest.nautilus_engine import NautilusEngine  # noqa: E402
from quant.strategy.base import Signal, Strategy  # noqa: E402


class _BuyHold(Strategy):
    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        entries = pd.Series(False, index=bars.index)
        entries.iloc[1] = True  # enter on the 2nd bar, never exit
        exits = pd.Series(False, index=bars.index)
        return Signal(long_entries=entries, long_exits=exits)


def _rising_bars(n: int = 30) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="1min", tz="UTC")
    px = np.linspace(40000.0, 44000.0, n)
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + 5, "low": px - 5, "close": px, "volume": 10.0}
    )


def test_runs_and_reflects_the_trade() -> None:
    res = NautilusEngine().run(_rising_bars(), _BuyHold(), periods_per_year=252)
    assert len(res.equity) > 0
    # bought near 40k and held into 44k -> equity must rise
    assert res.equity.iloc[-1] > res.equity.iloc[0]


def test_slippage_reduces_equity() -> None:
    bars = _rising_bars()
    clean = NautilusEngine(prob_slippage=0.0).run(bars, _BuyHold(), periods_per_year=252)
    slipped = NautilusEngine(prob_slippage=1.0, random_seed=7).run(
        bars, _BuyHold(), periods_per_year=252
    )
    # adverse slippage on the entry fill -> final equity no higher than the clean run
    assert slipped.equity.iloc[-1] <= clean.equity.iloc[-1]
