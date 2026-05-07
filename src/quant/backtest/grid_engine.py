"""Backtest engine for GridStrategy. Uses vectorbt's target-amount order API
so the multi-tier position adjustments of a grid are respected (unlike the
boolean-signal VBTEngine, which can only flip flat↔long)."""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.grid import GridStrategy


class GridEngine:
    def __init__(self, init_cash: float = 10_000.0, fees_bps: float = 10.0) -> None:
        self.init_cash = float(init_cash)
        self.fees = fees_bps / 10_000.0

    def run(
        self, bars: pd.DataFrame, strategy: GridStrategy, periods_per_year: int = 365
    ) -> BacktestResult:
        import vectorbt as vbt

        price = bars.set_index("ts")["close"].astype(float)
        target = strategy.target_shares(bars, cash=self.init_cash)
        target.index = price.index

        pf = vbt.Portfolio.from_orders(
            close=price,
            size=target,
            size_type="targetamount",
            init_cash=self.init_cash,
            fees=self.fees,
            freq="1D",
        )
        equity = pf.value()
        res = compute_metrics(equity, periods_per_year=periods_per_year)
        try:
            res.trades = pf.trades.records_readable
        except Exception:  # pragma: no cover
            res.trades = None
        return res
