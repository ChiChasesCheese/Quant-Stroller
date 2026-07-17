import numpy as np
import pandas as pd
import pytest

from quant.backtest.metrics import compute_metrics
from quant.strategy.sma_crossover import SmaCrossover


def _trendy_bars(n: int = 250) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    noise = rng.normal(0, 0.01, n).cumsum()
    close = 100 * (1 + 0.001 * np.arange(n) + noise)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1_000.0,
        }
    )


def test_sma_crossover_produces_signals() -> None:
    strat = SmaCrossover(fast=5, slow=20)
    sig = strat.signals(_trendy_bars())
    assert sig.long_entries.any()
    assert sig.long_exits.any()


def test_sma_runs_under_nautilus_engine() -> None:
    pytest.importorskip("nautilus_trader")
    from quant.backtest.nautilus_engine import NautilusEngine

    bars = _trendy_bars()
    strat = SmaCrossover(fast=5, slow=20)
    result = NautilusEngine(starting_balance=100_000).run(
        bars, strat, symbol="us.stock.TEST", periods_per_year=252
    )
    assert len(result.equity) == len(bars)
    assert "sharpe" in result.summary()


def test_compute_metrics_on_flat_curve() -> None:
    equity = pd.Series([100_000] * 10, index=pd.date_range("2024-01-01", periods=10, freq="D"))
    r = compute_metrics(equity)
    assert r.sharpe == 0.0
    assert r.max_drawdown == 0.0
