"""Backtester for market-neutral pair trades.

Why a dedicated engine
----------------------
The existing single-asset (``VBTEngine``, ``BTEngine``) and long-only
multi-asset (``PortfolioEngine``) backtesters cannot represent a pair
trade. A pair trade is structurally:

  - Two simultaneous legs, one long and one short.
  - Sized by a *hedge ratio* ``β`` so that net market exposure ≈ 0.
  - Capital usage is gross-notional based, not weight-sum based.

We model the simplest, cleanest accounting:

  - At a single trade, the strategy commits ``notional`` dollars per
    side of leg A (and ``β · notional`` dollars per side of leg B,
    short or long depending on direction). Cash collateral is assumed
    sufficient; in practice this is the portfolio-margin convention
    used by every prop pair trader.
  - Daily P&L while a position is on:
        pnl_t = sign · notional · (d log P_A - β · d log P_B)
    For small daily returns this matches the dollar P&L of the dual-leg
    position to first order; we use log-difference because the strategy
    itself defines the spread in log space, which is consistent.
  - Fees: paid on each entry and each exit, computed on the gross
    traded notional ``notional · (1 + |β|)`` per round-trip leg.
    ``fees_bps`` is the one-sided ("on each fill") rate in basis points,
    matching the convention used by ``VBTEngine`` and ``PortfolioEngine``.

This is a deliberately simple PnL model: it does not include borrow
fees, slippage beyond the fee proxy, or financing on the unused
collateral. Those are second-order on daily bars for liquid US-equity
ETFs (Avellaneda-Lee 2010 and Engelberg-Reed-Ringgenberg 2018 both
estimate them at well under 1 bp/day for SPY/QQQ-class names). The
research note (``research/pairs_trading.md``) discloses this honestly.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.pairs_trading import PairsSignal


@dataclass
class PairsBacktestResult(BacktestResult):
    """``BacktestResult`` plus pair-specific diagnostics."""

    position: pd.Series | None = None  # realized executed position (-1/0/+1)
    spread: pd.Series | None = None
    zscore: pd.Series | None = None
    hedge_ratio: pd.Series | None = None
    n_round_trips: int = 0


class PairsEngine:
    """Run a ``PairsTradingZScore`` strategy on a 2-leg close panel.

    Args:
        init_cash: starting equity in USD. Daily PnL is added to this
            balance; the strategy can survive negative balances in
            principle (this is a leverage-free synthetic accounting) but
            we report MaxDD on the realized equity curve.
        notional: gross long-leg dollar size for each open pair trade.
            Defaults to ``init_cash``, i.e. one trade at a time takes up
            the full account. Cap shorter to mute drawdowns.
        fees_bps: one-sided per-fill fee in bp, applied to each entry and
            exit on the *total* gross notional ``notional · (1 + |β|)``.
            Equity-ETF benchmark: 5 bp.
        periods_per_year: annualization base. 252 for equities, 252 for
            FX (we use trading-day calendars), 365 for crypto.
    """

    def __init__(
        self,
        init_cash: float = 100_000.0,
        notional: float | None = None,
        fees_bps: float = 5.0,
        periods_per_year: int = 252,
    ) -> None:
        if init_cash <= 0:
            raise ValueError(f"init_cash must be > 0, got {init_cash}")
        if fees_bps < 0:
            raise ValueError(f"fees_bps must be >= 0, got {fees_bps}")
        if notional is not None and notional <= 0:
            raise ValueError(f"notional must be > 0, got {notional}")
        self.init_cash = float(init_cash)
        self.notional = float(notional) if notional is not None else float(init_cash)
        self.fees = fees_bps / 10_000.0
        self.periods_per_year = int(periods_per_year)

    def run(self, close: pd.DataFrame, signal: PairsSignal) -> PairsBacktestResult:
        """Backtest a precomputed signal on a 2-leg close panel.

        Args:
            close: DataFrame with exactly two columns (A, B) and a sorted
                DatetimeIndex.
            signal: the output of ``PairsTradingZScore.signals(close)``.

        Returns:
            ``PairsBacktestResult`` containing the equity curve and metrics.
        """
        if close.shape[1] != 2:
            raise ValueError(f"PairsEngine requires 2 columns, got {close.shape[1]}")
        if not (
            len(close)
            == len(signal.position)
            == len(signal.hedge_ratio)
            == len(signal.zscore)
            == len(signal.spread)
        ):
            raise ValueError("close and signal series must share the same length")

        a = close.iloc[:, 0].astype(float)
        b = close.iloc[:, 1].astype(float)

        # Log-returns for each leg. d_log P_A[t] = log(P_A[t]) - log(P_A[t-1]).
        d_log_a = np.log(a / a.shift(1))
        d_log_b = np.log(b / b.shift(1))

        # Causal execution: the position decided at the *close* of bar t
        # earns the return from t to t+1. Equivalently, daily PnL at t is
        # driven by position_{t-1}.
        pos_exec = signal.position.shift(1).fillna(0.0).to_numpy()
        beta_exec = signal.hedge_ratio.shift(1).fillna(0.0).to_numpy()

        d_a = d_log_a.fillna(0.0).to_numpy()
        d_b = d_log_b.fillna(0.0).to_numpy()

        # Per-bar P&L from holding the (signed) spread.
        pnl_hold = pos_exec * self.notional * (d_a - beta_exec * d_b)

        # Fees: charged on each *change* in position. Each turn from 0 → ±1
        # or ±1 → 0 (or direction flip) trades the full pair, which is
        # ``notional · (1 + |β_exec|)`` of gross dollars round-trip per fill.
        # We charge one ``fees`` per fill (entry-and-exit are two fills).
        pos_diff = np.zeros_like(pos_exec)
        pos_diff[1:] = pos_exec[1:] - pos_exec[:-1]
        # On bar t, |dpos| ∈ {0, 1, 2}. A direction flip (d=2) costs two
        # round-trips: close the prior leg + open the new one.
        fee_bars = np.abs(pos_diff) * self.notional * (1.0 + np.abs(beta_exec)) * self.fees
        pnl_net = pnl_hold - fee_bars

        equity = pd.Series(self.init_cash + np.cumsum(pnl_net), index=close.index)

        metrics = compute_metrics(equity, periods_per_year=self.periods_per_year)

        # Count round-trips: number of times the position transitions to 0
        # from non-zero. A direction flip counts as one round-trip + one
        # new open (the close-of-flip counts here, the new open does not).
        prior = np.concatenate(([0.0], pos_exec[:-1]))
        round_trips = int(((pos_exec == 0.0) & (prior != 0.0)).sum())

        return PairsBacktestResult(
            equity=equity,
            returns=metrics.returns,
            total_return=metrics.total_return,
            cagr=metrics.cagr,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            position=pd.Series(pos_exec, index=close.index),
            spread=signal.spread,
            zscore=signal.zscore,
            hedge_ratio=signal.hedge_ratio,
            n_round_trips=round_trips,
        )
