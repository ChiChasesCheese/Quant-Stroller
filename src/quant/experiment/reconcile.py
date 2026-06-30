"""Sim-vs-live reconciliation — did the paper edge survive contact with reality.

The two backtest gates (`run_experiment`, `promote`) answer *is the edge real* and *does
it survive realistic execution*. This closes the last loop: once a strategy is live, its
realized return stream must be reconciled against the paper (backtest) stream it was
promoted on. Most backtest-to-live failures are unmodeled cost/slippage (a constant drag
that shifts the level) or regime drift (the edge decaying out-of-sample); both show up
here as a negative mean drift / Sharpe decay or a rising tracking error.

Pure function over two aligned return Series — no live feed required to develop or test it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


def _sharpe(returns: pd.Series, periods_per_year: int) -> float:
    sd = float(returns.std(ddof=0))
    if sd == 0.0:
        return 0.0
    return float(returns.mean() / sd * np.sqrt(periods_per_year))


@dataclass
class ReconcileResult:
    """The gap between a realized (live) stream and the paper stream it was promoted on."""

    n: int
    correlation: float
    tracking_error: float  # annualized std of (live - paper)
    mean_drift: float  # annualized mean of (live - paper); negative = live earns less
    paper_sharpe: float
    live_sharpe: float
    sharpe_decay: float  # live_sharpe - paper_sharpe; negative = the edge decayed
    hit_rate: float  # fraction of days live and paper agree in sign

    def summary(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "correlation": self.correlation,
            "tracking_error": self.tracking_error,
            "mean_drift": self.mean_drift,
            "paper_sharpe": self.paper_sharpe,
            "live_sharpe": self.live_sharpe,
            "sharpe_decay": self.sharpe_decay,
            "hit_rate": self.hit_rate,
        }


def reconcile(
    live_returns: pd.Series, paper_returns: pd.Series, *, periods_per_year: int = 252
) -> ReconcileResult:
    """Reconcile a realized return stream against the paper stream it was promoted on.

    Aligns the two on their common dates (inner join, NaNs dropped) and reports: their
    correlation, the annualized **tracking error** (std of live - paper), the annualized
    **mean drift** (negative when live earns less — the unmodeled-cost tell), each stream's
    Sharpe and the **Sharpe decay** (live - paper, negative when the edge eroded), and the
    sign-agreement **hit rate**. ``live_returns`` first so a negative drift/decay reads as
    'live underperformed paper'."""
    aligned = pd.concat(
        [live_returns.rename("live"), paper_returns.rename("paper")], axis=1
    ).dropna()
    live, paper = aligned["live"], aligned["paper"]
    n = len(aligned)
    diff = live - paper
    corr = float(live.corr(paper)) if n > 1 else float("nan")
    paper_sr = _sharpe(paper, periods_per_year)
    live_sr = _sharpe(live, periods_per_year)
    nonzero = int((paper != 0.0).sum())
    agree = ((np.sign(live) == np.sign(paper)) & (paper != 0.0)).sum()
    hit_rate = float(agree / nonzero) if nonzero else 0.0
    return ReconcileResult(
        n=n,
        correlation=corr,
        tracking_error=float(diff.std(ddof=0) * np.sqrt(periods_per_year)),
        mean_drift=float(diff.mean() * periods_per_year),
        paper_sharpe=paper_sr,
        live_sharpe=live_sr,
        sharpe_decay=live_sr - paper_sr,
        hit_rate=hit_rate,
    )
