"""Backtrader-based backtesting engine. Event-driven, useful for debugging
strategies before moving to live execution."""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.base import Strategy


class _SignalBridge:
    pass


class BTEngine:
    """Adapter that drives a Strategy through Backtrader using precomputed signals.

    Note: we keep Backtrader dumb — we feed pre-computed entry/exit signals as
    an extra data column, so strategies remain engine-agnostic.
    """

    def __init__(
        self,
        init_cash: float = 100_000.0,
        commission_bps: float = 2.0,
        slippage_perc: float = 0.0,
    ) -> None:
        self.init_cash = init_cash
        self.commission = commission_bps / 10_000
        # Percentage slippage applied to every fill (backtrader set_slippage_perc) —
        # the event-driven fidelity cross-check for the vectorized intraday path.
        self.slippage_perc = slippage_perc

    def run(
        self, bars: pd.DataFrame, strategy: Strategy, periods_per_year: int = 252
    ) -> BacktestResult:
        import backtrader as bt

        sig = strategy.signals(bars)
        df = bars.copy().set_index("ts")
        df["entry"] = sig.long_entries.astype(int).values
        df["exit"] = sig.long_exits.astype(int).values

        class SignalFeed(bt.feeds.PandasData):  # type: ignore[misc]  # backtrader untyped
            lines = ("entry", "exit")
            params = (("entry", -1), ("exit", -1))

        class _Strat(bt.Strategy):  # type: ignore[misc]  # backtrader untyped
            def __init__(self) -> None:
                self.order: bt.Order | None = None
                self.equity: list[tuple[pd.Timestamp, float]] = []

            def next(self) -> None:
                ts = self.datas[0].datetime.datetime(0)
                self.equity.append((pd.Timestamp(ts, tz="UTC"), float(self.broker.getvalue())))
                if self.position.size == 0 and int(self.data.entry[0]) == 1:
                    self.buy()
                elif self.position.size > 0 and int(self.data.exit[0]) == 1:
                    self.close()

        cerebro = bt.Cerebro(stdstats=False)
        cerebro.adddata(SignalFeed(dataname=df))
        cerebro.addstrategy(_Strat)
        cerebro.broker.set_cash(self.init_cash)
        cerebro.broker.setcommission(commission=self.commission)
        if self.slippage_perc:
            cerebro.broker.set_slippage_perc(perc=self.slippage_perc)
        result = cerebro.run()
        strat = result[0]

        if not strat.equity:
            return BacktestResult(equity=pd.Series(dtype=float), returns=pd.Series(dtype=float))
        ts_list, vals = zip(*strat.equity, strict=False)
        equity = pd.Series(vals, index=pd.DatetimeIndex(ts_list), name="equity")
        return compute_metrics(equity, periods_per_year=periods_per_year)
