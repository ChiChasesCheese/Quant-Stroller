"""Multi-asset portfolio backtester.

Single-asset engines (VBTEngine, BTEngine) can't express cross-sectional or
basket strategies. This engine accepts a *wide* close panel (ts × asset) and
a target-weights panel of the same shape, and runs a single cash-shared
portfolio.

Design rationale
----------------

- **Target-weight interface, not discrete orders.** A strategy declares how
  much of each asset it wants at each bar (fractional; 0 = flat, 1 = 100%
  of equity). The engine computes the delta vs current positions and sends
  rebalance orders. This is the natural language for long-only basket
  strategies and trivially supports smooth re-weighting.

- **Causal execution.** Weights at bar t are interpreted as "decided by close
  of t-1, filled at close of t". We enforce this with a ``shift(1)`` inside
  the engine — strategies never have to remember. If your feature uses
  ``close[t]`` to compute the weight for ``w[t]``, the shift means you'd
  actually be trading it at ``t+1``, which is correct.

- **Cash sharing.** All assets draw from one pool of capital. If target
  weights sum to 1.0, the portfolio is fully invested; to 0.5, half in cash;
  to > 1.0 requires leverage (we don't use that here, but vectorbt supports
  it).

- **Transaction costs.** ``fees_bps`` is round-trip-esque: applied on each
  trade (each buy and each sell independently). Crypto taker fees on OKX
  are ~10 bps, add ~2-5 bps slippage for conservative modeling → 12-15 bps.

- **Rebalancing cost.** Weights that change every bar generate high turnover.
  Strategies encode their rebalance cadence by ffill-ing weights (see
  ``CSMomentum.holding_period``). The engine doesn't apply any turnover
  threshold — cheap to add if desired.

- **Benchmarking.** Use ``buy_and_hold_equity(close, weights)`` for static
  baselines.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics


@dataclass
class PortfolioBacktestResult(BacktestResult):
    """Augmented result with multi-asset diagnostics."""

    weights: pd.DataFrame | None = None  # realized weights (ts x asset)
    turnover: pd.Series | None = None  # daily L1 turnover (L1 change of weights)
    asset_contrib: pd.Series | None = None  # approx per-asset PnL contribution


class PortfolioEngine:
    """Cash-shared multi-asset target-weight backtester.

    Args:
        init_cash: Starting equity in quote currency (USDT).
        fees_bps: Per-trade fee in basis points (applied each buy and sell
            separately). For OKX taker+slippage, 12-15 is realistic.
        periods_per_year: Annualization base. Crypto = 365 (24/7).
    """

    def __init__(
        self,
        init_cash: float = 10_000.0,
        fees_bps: float = 12.0,
        periods_per_year: int = 365,
    ) -> None:
        self.init_cash = float(init_cash)
        self.fees = fees_bps / 10_000.0
        self.periods_per_year = int(periods_per_year)

    def run(
        self,
        close: pd.DataFrame,
        weights: pd.DataFrame,
    ) -> PortfolioBacktestResult:
        """Backtest a target-weight matrix on a close panel.

        Args:
            close: (ts x asset) DataFrame of close prices. NaN means the asset
                was not trading at that timestamp — the engine ffills to keep
                the portfolio consistent, but does not generate a trade on an
                NaN cell.
            weights: same shape as ``close``, each row should sum to ≤ 1.0.
                NaNs treated as 0 weight.

        Returns:
            PortfolioBacktestResult including equity curve, metrics, realized
            weights, turnover and per-asset contribution.
        """
        import vectorbt as vbt

        if not close.index.equals(weights.index):
            raise ValueError("close and weights must share the same index")
        if not close.columns.equals(weights.columns):
            raise ValueError("close and weights must have matching columns")

        # -------- Causal execution guard --------
        # Weights at bar t only reflect info through t-1. Strategies compute
        # w[t] from close[:t+1] (their "decision at end of t"), then we shift
        # by 1 so it executes at t+1. This prevents look-ahead bias at the
        # cost of one bar of lag — realistic.
        weights_exec = weights.shift(1).fillna(0.0)

        # Fill NaN close only forward (asset listed but data gap) — never
        # backfill (would require future knowledge).
        close_filled = close.ffill()

        # Target-weights API. With cash_sharing=True and group_by=True,
        # vectorbt treats the columns as a single portfolio sharing one cash
        # balance. call_seq='auto' orders sells before buys so we don't have
        # phantom negative cash during rebalances.
        pf = vbt.Portfolio.from_orders(
            close=close_filled,
            size=weights_exec,
            size_type="targetpercent",
            init_cash=self.init_cash,
            fees=self.fees,
            freq="1D",
            cash_sharing=True,
            group_by=True,
            call_seq="auto",
        )

        equity = pf.value()
        # When group_by=True, .value() returns a Series indexed by ts.
        if isinstance(equity, pd.DataFrame):
            equity = equity.sum(axis=1)

        metrics = compute_metrics(equity, periods_per_year=self.periods_per_year)

        # Realized weights: position value / total equity at each bar.
        try:
            asset_val = pf.asset_value(group_by=False)
        except Exception:
            asset_val = None
        realized_w = (
            asset_val.div(equity, axis=0).fillna(0.0) if asset_val is not None else None
        )

        # Daily L1 turnover of target weights (rough; realized turnover is
        # slightly less because vectorbt won't trade below min_size).
        turnover = (weights_exec.diff().abs().sum(axis=1)).fillna(0.0)

        # Per-asset contribution: sum of (realized position change × next-bar
        # return) — a rough attribution. Useful for "which coin made me money".
        rets = close_filled.pct_change().fillna(0.0)
        contrib = (weights_exec * rets).sum(axis=0)

        res = PortfolioBacktestResult(
            equity=equity,
            returns=equity.pct_change().fillna(0.0),
            total_return=metrics.total_return,
            cagr=metrics.cagr,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            weights=realized_w,
            turnover=turnover,
            asset_contrib=contrib.sort_values(ascending=False),
        )
        return res


def buy_and_hold_equity(
    close: pd.DataFrame,
    weights: dict[str, float] | pd.Series,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Equity curve for a static-weight buy-and-hold benchmark (no rebalancing).

    Standard reference: equal-weight top-N = 1/N per coin from day 1, let it
    drift. Does NOT re-center weights — winners naturally dominate over time,
    which is exactly how a passive ETF-like basket behaves.
    """
    if isinstance(weights, dict):
        weights = pd.Series(weights)
    weights = weights.reindex(close.columns).fillna(0.0)
    close_f = close.ffill()
    # Buy at first non-NaN per asset, weighted by ``weights``.
    first_prices = close_f.apply(lambda s: s.dropna().iloc[0] if s.notna().any() else np.nan)
    shares = (init_cash * weights) / first_prices
    equity = (close_f * shares).sum(axis=1)
    # Before an asset started trading, its contribution is 0 (not cash-pending);
    # the cash that would've been allocated stays as USDT.
    traded_mask = ~close.isna()
    unused_weight = ((~traded_mask).astype(float) * weights).sum(axis=1)
    equity = equity + init_cash * unused_weight
    return equity
