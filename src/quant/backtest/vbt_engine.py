"""VectorBT-based backtesting engine. Fast, vectorized — ideal for param sweeps."""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.base import Strategy


class VBTEngine:
    """Run a Strategy on a bars DataFrame using vectorbt. Long-only for now."""

    def __init__(self, init_cash: float = 100_000.0, fees_bps: float = 2.0) -> None:
        self.init_cash = init_cash
        self.fees = fees_bps / 10_000

    def run(
        self, bars: pd.DataFrame, strategy: Strategy, periods_per_year: int = 252
    ) -> BacktestResult:
        import vectorbt as vbt

        price = bars.set_index("ts")["close"].astype(float)
        sig = strategy.signals(bars)
        entries = sig.long_entries.copy()
        exits = sig.long_exits.copy()
        entries.index = price.index
        exits.index = price.index

        pf = vbt.Portfolio.from_signals(
            close=price,
            entries=entries,
            exits=exits,
            init_cash=self.init_cash,
            fees=self.fees,
            freq="1D",
        )
        equity = pf.value()
        res = compute_metrics(equity, periods_per_year=periods_per_year)
        try:
            res.trades = pf.trades.records_readable
        except Exception:  # pragma: no cover — vbt version differences
            res.trades = None
        return res
