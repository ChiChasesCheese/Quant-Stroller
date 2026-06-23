"""Long-short multi-asset target-weight backtester.

PortfolioEngine is long-only (vectorbt's ``size_type='targetpercent'`` doesn't
play nicely with negative target percentages when ``cash_sharing=True``). For
long-short strategies (FX TSMOM, pair trades, market-neutral baskets) we want
a transparent, vectorised equity computation without leaning on vbt's portfolio
construction.

Mechanics
---------
At each bar t the strategy declares a target weight vector ``w_t`` (signed,
shape ``[n_assets]``). The engine treats weights as "decided at close of
t-1, filled at close of t", enforced by a single ``shift(1)``. We then
compute portfolio return at t as

    r_port[t] = Σ_i w_exec[t,i] · r_asset[t,i]

where ``r_asset[t,i]`` is the asset's per-bar simple return. Costs are charged
on weight *changes* (turnover):

    turnover[t] = Σ_i |w_exec[t,i] - w_exec[t-1,i]|
    cost[t]     = (fees_bps / 10_000) · turnover[t]

Equity compounds geometrically:

    equity[t] = equity[t-1] · (1 + r_port[t] - cost[t])

This is the **exact** accounting a fund-of-funds risk team applies on monthly
P&L: gross returns minus realized turnover-times-cost. No path-dependent
margin model, no cash account, no slippage simulation beyond the bps charge.
Appropriate for daily FX with deep tier-1 liquidity; would understate cost
for a small-cap equity strategy.

Assumptions / known limitations
-------------------------------
- No financing leg. A real long-short FX book accrues / pays interest on the
  funded leg (carry). For TSMOM that's usually a tailwind (long higher-vol
  currencies tend to be higher-yielding), so omitting it is *conservative*
  for the strategy. Documented in the research note.
- No margin model. ``max_gross_leverage`` is enforced upstream by the
  strategy, not by the engine.
- Cash is always at 100% — there's no separate cash buffer accruing
  risk-free yield. For a 10y backtest with 5% T-bills, this understates
  reported return by up to ~50% cumulatively for a strategy that's flat
  half the time. Documented; for a like-for-like comparison with the
  procyclical strategies in this repo (which also assume 0% cash yield),
  this is consistent.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics


@dataclass
class LongShortBacktestResult(BacktestResult):
    """Augmented result with long-short diagnostics."""

    weights: pd.DataFrame | None = None
    turnover: pd.Series | None = None
    gross_exposure: pd.Series | None = None
    net_exposure: pd.Series | None = None
    asset_contrib: pd.Series | None = None


class LongShortEngine:
    """Vectorised long-short equity simulator.

    Args:
        init_cash: starting equity in quote currency.
        fees_bps: per-side fee in basis points (charged on each abs change of
            target weight). 2 bps is roughly tier-1 FX taker; 5 bps is a
            cautious US equity print; 10 bps is crypto.
        periods_per_year: annualisation base. 252 trading days for FX /
            equities; 365 for crypto.
    """

    def __init__(
        self,
        init_cash: float = 100_000.0,
        fees_bps: float = 2.0,
        periods_per_year: int = 252,
    ) -> None:
        if init_cash <= 0:
            raise ValueError(f"init_cash must be > 0, got {init_cash}")
        if fees_bps < 0:
            raise ValueError(f"fees_bps must be >= 0, got {fees_bps}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.init_cash = float(init_cash)
        self.fees = fees_bps / 10_000.0
        self.periods_per_year = int(periods_per_year)

    def run(
        self,
        close: pd.DataFrame,
        weights: pd.DataFrame,
    ) -> LongShortBacktestResult:
        """Backtest a signed target-weight matrix against a close-price panel.

        Args:
            close: (ts x asset) DataFrame of close prices. NaN means the asset
                was not trading at that timestamp — the engine ffills for
                return computation but the strategy is expected to have
                already gated those bars to zero weight.
            weights: same shape as ``close``, signed. Each row's
                ``abs().sum()`` should be ≤ the strategy's declared gross
                cap; the engine does NOT re-cap (it would be silent
                clipping) — verify upstream.

        Returns:
            LongShortBacktestResult with equity curve, metrics, realised
            weights (= ``weights.shift(1)``), turnover, gross / net
            exposure, per-asset P&L contribution.
        """
        if not close.index.equals(weights.index):
            raise ValueError("close and weights must share the same index")
        if not close.columns.equals(weights.columns):
            raise ValueError("close and weights must have matching columns")

        # ---- Asset returns. Simple pct_change is correct for a single-bar
        # holding return; we ffill close to avoid spurious NaN-from-gap
        # generating NaN P&L, but zero-out the return on the *first* bar
        # after a gap (where pct_change would compute against a stale price).
        close_filled = close.ffill()
        ret = close_filled.pct_change().fillna(0.0)

        # ---- Causal execution lag: weight decided at close of t-1 is
        # filled at close of t. This is the standard one-bar shift
        # convention used by PortfolioEngine, BTEngine, VBTEngine.
        w_exec = weights.shift(1).fillna(0.0)

        # ---- Portfolio gross return per bar.
        port_ret = (w_exec * ret).sum(axis=1)

        # ---- Turnover and cost. Initial bar's turnover is the gross of
        # the first non-zero weight (we have to put on the trade).
        w_diff = w_exec.diff()
        # On bar 0, diff is NaN; the "previous" weight is implicitly 0.
        w_diff.iloc[0] = w_exec.iloc[0]
        turnover = w_diff.abs().sum(axis=1)
        cost = self.fees * turnover

        net_ret = port_ret - cost
        equity = self.init_cash * (1.0 + net_ret).cumprod()

        metrics = compute_metrics(equity, periods_per_year=self.periods_per_year)

        gross_exposure = w_exec.abs().sum(axis=1)
        net_exposure = w_exec.sum(axis=1)
        contrib = (w_exec * ret).sum(axis=0)

        return LongShortBacktestResult(
            equity=equity,
            returns=net_ret,
            total_return=metrics.total_return,
            cagr=metrics.cagr,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            weights=w_exec,
            turnover=turnover,
            gross_exposure=gross_exposure,
            net_exposure=net_exposure,
            asset_contrib=contrib.sort_values(ascending=False),
        )


def walk_forward_sharpe(
    close: pd.DataFrame,
    strategy_factory: Callable[[], Any],
    *,
    n_splits: int = 5,
    fees_bps: float = 2.0,
    periods_per_year: int = 252,
    init_train_frac: float = 0.4,
) -> pd.DataFrame:
    """Expanding-window walk-forward Sharpe per fold.

    Pure OOS: train fold is unused (the strategy has no fittable parameters
    in TSMOM — defaults are literature-fixed — so the "train" window is just
    a warm-up for rolling stats). Each test fold's Sharpe is computed on its
    realised equity. Returns a frame of [fold, start, end, sharpe, max_dd,
    cagr, n_bars].

    Splits the index into ``n_splits`` test folds AFTER an initial
    ``init_train_frac`` warm-up. Fold k uses [0 : warm_up + k·test_len] as
    history available, but the equity / metrics are computed only on the
    k-th test window [warm_up + (k-1)·test_len : warm_up + k·test_len].
    """
    if n_splits < 1:
        raise ValueError(f"n_splits must be >= 1, got {n_splits}")
    if not 0.0 < init_train_frac < 1.0:
        raise ValueError(f"init_train_frac must be in (0,1), got {init_train_frac}")

    n = len(close)
    warm_up = int(n * init_train_frac)
    test_total = n - warm_up
    test_len = test_total // n_splits

    rows: list[dict[str, float | int | str]] = []
    for k in range(n_splits):
        test_start = warm_up + k * test_len
        test_end = warm_up + (k + 1) * test_len if k < n_splits - 1 else n

        strat = strategy_factory()
        # Compute weights on the FULL history-to-test-end (causal — uses
        # only past data per the shift discipline in strategy/tsmom.py).
        close_slice = close.iloc[:test_end]
        weights = strat.target_weights(close_slice)

        # Backtest only the test window. Initial portfolio value resets.
        engine = LongShortEngine(
            init_cash=100_000.0,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
        )
        sub_close = close_slice.iloc[test_start:test_end]
        sub_weights = weights.iloc[test_start:test_end]
        res = engine.run(sub_close, sub_weights)

        rows.append(
            {
                "fold": k + 1,
                "start": str(sub_close.index[0].date()),
                "end": str(sub_close.index[-1].date()),
                "n_bars": len(sub_close),
                "sharpe": res.sharpe,
                "max_dd": res.max_drawdown,
                "cagr": res.cagr,
                "total_return": res.total_return,
            }
        )

    return pd.DataFrame(rows)
