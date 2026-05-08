"""Pair-trading (long-short) backtester.

The default ``PortfolioEngine`` assumes long-only weights summing to ≤ 1.
A pairs-trading strategy violates that by design — its weights are
*signed*, and the gross exposure (L1 norm) can exceed 1 even though the
net (L0) is near zero. This engine accumulates per-asset PnL directly
from signed weights and per-bar simple returns, with proper round-trip
fees on every weight change.

Why a separate engine and not a flag on PortfolioEngine?
--------------------------------------------------------
The two engines have meaningfully different cost models:

  - Long-only basket: a buy is a buy. The fee is on traded notional and
    we don't pay borrowing on the long leg.
  - Pairs (long-short): each side pays its own transaction fee, AND the
    short side accrues borrow over time. We don't model borrow here
    (negligible vs equity-pair turnover at sub-bps daily) but do charge
    fees on both sides on every rebalance.

Keeping the two engines separate makes the cost contract explicit and
avoids the "this flag silently changes your fees" footgun.

Math
----
At bar t, the strategy computes target weights ``w[t] = (w_A, w_B)``.
We execute at the close of bar t (after a one-bar shift from when the
weights were decided — that shift is *inside the strategy*, since the
strategy is supposed to use only ``close[≤ t-1]`` to compute ``w[t]``).

  - PnL[t] = sum_i  w_i[t-1] * r_i[t]    where r_i[t] = close_i[t] / close_i[t-1] - 1
  - Cost[t] = fees_bps * 1e-4 * sum_i  | w_i[t] - w_i[t-1] |
  - Net[t]  = PnL[t] - Cost[t]
  - Equity[t] = init_cash * cumprod(1 + Net[t])

This is identical to the standard target-weight equity model except:
  1. We do not constrain ``sum_i w_i`` (signed weights are fine).
  2. Costs are charged on *each leg's* turnover (L1 of the diff), so
     a "stay long-spread" carries no cost but a "flip to short-spread"
     pays four times the per-leg fee (close A long, open A short, close
     B short, open B long).

Annualization
-------------
US equities trade ~252 days/year. Forex trades ~260. Crypto trades 365.
The default is 252; override per call. The Sharpe / Sortino / Calmar
routines in ``compute_metrics`` accept the same argument.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics


@dataclass
class PairBacktestResult(BacktestResult):
    """Pair-backtest result with the long/short legs and turnover series."""

    weights: pd.DataFrame | None = None  # signed weights actually executed
    turnover: pd.Series | None = None  # per-bar L1 turnover
    gross_exposure: pd.Series | None = None  # per-bar L1 of weights


class PairBacktestEngine:
    """Cash-shared long-short backtester for 2-asset pair strategies.

    Args:
        init_cash: Starting equity in quote currency.
        fees_bps: Per-trade fee in basis points, applied to each leg's
            turnover separately (so a full long-spread → short-spread
            flip costs ``2 * gross_exposure_change * fees_bps``).
        periods_per_year: Annualization base. US equities = 252,
            crypto = 365, forex ≈ 260.
    """

    def __init__(
        self,
        init_cash: float = 100_000.0,
        fees_bps: float = 5.0,
        periods_per_year: int = 252,
    ) -> None:
        if init_cash <= 0:
            raise ValueError(f"init_cash must be > 0, got {init_cash}")
        if fees_bps < 0:
            raise ValueError(f"fees_bps must be >= 0, got {fees_bps}")
        self.init_cash = float(init_cash)
        self.fees = fees_bps / 10_000.0
        self.periods_per_year = int(periods_per_year)

    def run(
        self,
        close: pd.DataFrame,
        weights: pd.DataFrame,
    ) -> PairBacktestResult:
        if close.shape != weights.shape:
            raise ValueError(f"close shape {close.shape} != weights shape {weights.shape}")
        if not (close.index == weights.index).all():
            raise ValueError("close and weights must share the same index")
        if not (close.columns == weights.columns).all():
            raise ValueError("close and weights must have matching columns")

        # The strategy's target_weights output is *already* causally shifted
        # (rolling stats use shift(1) inside ``_compute_z``). We do not shift
        # again here — that would be a double-shift and waste a bar.
        w = weights.fillna(0.0).to_numpy(dtype=float)
        # Forward-fill close gaps but never backfill (no future peeking).
        c = close.ffill().to_numpy(dtype=float)
        n = len(close)

        if n < 2:
            empty_eq = pd.Series(self.init_cash, index=close.index, dtype=float)
            return PairBacktestResult(
                equity=empty_eq,
                returns=pd.Series(0.0, index=close.index, dtype=float),
                weights=weights,
                turnover=pd.Series(0.0, index=close.index, dtype=float),
                gross_exposure=pd.Series(0.0, index=close.index, dtype=float),
            )

        # Per-bar simple returns. r[0] = 0, r[t] = c[t] / c[t-1] - 1.
        rets = np.zeros_like(c)
        with np.errstate(divide="ignore", invalid="ignore"):
            rets[1:] = c[1:] / c[:-1] - 1.0
        rets = np.nan_to_num(rets, nan=0.0, posinf=0.0, neginf=0.0)

        # PnL contribution: w[t-1] dotted with r[t] across legs.
        # Using w[:-1] vs r[1:] avoids look-ahead at t=0.
        pnl = np.zeros(n)
        pnl[1:] = (w[:-1] * rets[1:]).sum(axis=1)

        # Turnover: |w[t] - w[t-1]| summed across legs. At t=0 we incur the
        # cost of opening the initial position from cash (|w[0]|).
        turnover = np.zeros(n)
        turnover[0] = np.abs(w[0]).sum()
        turnover[1:] = np.abs(w[1:] - w[:-1]).sum(axis=1)

        cost = self.fees * turnover
        net = pnl - cost
        equity = self.init_cash * np.cumprod(1.0 + net)

        eq_s = pd.Series(equity, index=close.index, name="equity")
        ret_s = pd.Series(net, index=close.index, name="returns")
        m = compute_metrics(eq_s, periods_per_year=self.periods_per_year)
        gross = pd.Series(np.abs(w).sum(axis=1), index=close.index, name="gross")

        return PairBacktestResult(
            equity=eq_s,
            returns=ret_s,
            total_return=m.total_return,
            cagr=m.cagr,
            sharpe=m.sharpe,
            sortino=m.sortino,
            max_drawdown=m.max_drawdown,
            calmar=m.calmar,
            weights=weights,
            turnover=pd.Series(turnover, index=close.index, name="turnover"),
            gross_exposure=gross,
        )
