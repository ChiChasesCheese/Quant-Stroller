"""Trade-list stats and Monte Carlo over per-trade P&L.

``trades_from_weights`` lives in ``quant.portfolio.core`` (pure weight→trade
transform; portfolio construction needs it without importing backtest — qs-2ql).
``as trades_from_weights`` below is the explicit mypy re-export so
``from quant.backtest.trades import trades_from_weights`` keeps working for
existing callers. This module owns the report-side aggregations
(``trade_stats``, ``monte_carlo_trade_paths``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant.portfolio.core import trades_from_weights as trades_from_weights


def trade_stats(trades: pd.DataFrame) -> dict[str, float]:
    """Freqtrade-style trade-quality stats — a pure group-by over the trade list.

    Returns ``n_trades, win_rate, profit_factor, expectancy, avg_bars, best,
    worst``. Edge cases: no trades => every value 0.0 (``profit_factor`` 0.0, not
    inf); trades but no losing trade => ``profit_factor`` is ``+inf`` (gross win
    over zero gross loss is undefined; +inf is the sentinel).
    """
    n = len(trades)
    if n == 0:
        return {
            "n_trades": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "avg_bars": 0.0,
            "best": 0.0,
            "worst": 0.0,
        }
    pnl = trades["pnl"].astype(float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_win = float(wins.sum())
    gross_loss = float(-losses.sum())
    # no losing trade => gross_win / 0 is undefined; +inf is the sentinel
    profit_factor = gross_win / gross_loss if gross_loss > 0 else float("inf")
    return {
        "n_trades": float(n),
        "win_rate": float(len(wins) / n),
        "profit_factor": profit_factor,
        "expectancy": float(pnl.mean()),
        "avg_bars": float(trades["bars"].astype(float).mean()),
        "best": float(pnl.max()),
        "worst": float(pnl.min()),
    }


@dataclass(frozen=True)
class MonteCarloResult:
    """Block-bootstrap distribution of the equity path over a shuffled trade order.

    A *report-layer* summary (never a gate): the realized backtest is one ordering of
    the trades; reshuffling in blocks (to keep short streaks intact) shows how much of
    the drawdown was luck of the sequence versus structural. ``drawdown_quantiles`` maps
    a probability to the *fractional* max drawdown at or below which that share of paths
    fall; ``ruin_prob`` is the probability the equity ever touches ``ruin_equity``.
    """

    n_trades: int
    n_paths: int
    block: int
    ruin_equity: float
    observed_max_drawdown: float
    drawdown_quantiles: dict[float, float] = field(default_factory=dict)
    ruin_prob: float = 0.0
    median_terminal_equity: float = 1.0


def _equity_drawdown(equity: np.ndarray) -> np.ndarray:
    """Per-path fractional drawdown series; ``equity`` is ``(n_paths, n+1)`` incl. start."""
    peak = np.maximum.accumulate(equity, axis=1)
    dd: np.ndarray = (peak - equity) / peak
    return dd


def monte_carlo_trade_paths(
    pnls: Sequence[float] | pd.Series,
    *,
    n_paths: int = 2000,
    block: int = 1,
    seed: int = 0,
    quantiles: tuple[float, ...] = (0.5, 0.9, 0.95, 0.99),
    ruin_equity: float = 0.0,
    start_equity: float = 1.0,
) -> MonteCarloResult:
    """Circular block-bootstrap of a per-trade P&L sequence into an equity distribution.

    ``pnls`` are additive per-trade contributions in capital-fraction units (the ``pnl``
    column of :func:`quant.portfolio.core.trades_from_weights`): the equity path is
    ``start_equity + cumsum(pnl)``. Each bootstrap path resamples ``ceil(n/block)`` blocks
    of ``block`` consecutive trades (wrapping circularly, so streaks survive) and
    truncates to ``n``. ``block=1`` is the plain i.i.d. bootstrap. Deterministic in
    ``seed`` (hermetic).
    """
    pnl = np.asarray(list(pnls) if isinstance(pnls, Sequence) else pnls, dtype=float)
    pnl = pnl[np.isfinite(pnl)]
    n = int(pnl.size)
    if n == 0:
        return MonteCarloResult(
            n_trades=0,
            n_paths=0,
            block=block,
            ruin_equity=ruin_equity,
            observed_max_drawdown=0.0,
            drawdown_quantiles={q: 0.0 for q in quantiles},
            ruin_prob=0.0,
            median_terminal_equity=start_equity,
        )
    if block < 1:
        raise ValueError(f"block must be >= 1, got {block}")
    block = min(block, n)

    # Observed path (the realized ordering) — the reference the bootstrap is spread around.
    observed = np.concatenate([[start_equity], start_equity + np.cumsum(pnl)])
    observed_max_dd = float(_equity_drawdown(observed[None, :])[0].max())

    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block))
    starts = rng.integers(0, n, size=(n_paths, n_blocks))
    offsets = np.arange(block)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    idx = idx.reshape(n_paths, n_blocks * block)[:, :n]
    sample = pnl[idx]

    equity = start_equity + np.cumsum(sample, axis=1)
    equity = np.concatenate([np.full((n_paths, 1), start_equity), equity], axis=1)
    max_dd = _equity_drawdown(equity).max(axis=1)
    min_equity = equity.min(axis=1)

    return MonteCarloResult(
        n_trades=n,
        n_paths=n_paths,
        block=block,
        ruin_equity=ruin_equity,
        observed_max_drawdown=observed_max_dd,
        drawdown_quantiles={q: float(np.quantile(max_dd, q)) for q in quantiles},
        ruin_prob=float((min_equity <= ruin_equity).mean()),
        median_terminal_equity=float(np.median(equity[:, -1])),
    )
