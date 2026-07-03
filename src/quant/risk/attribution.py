"""Realized-PnL attribution — factor vs. specific (Citadel-PRD F3).

Closes the loop the experiment ledger opens: not just *did a strategy pass*, but *what was it
actually betting on and why did it make money*. Reusing the F1 :class:`quant.risk.FactorModel`,
:func:`attribute_pnl` splits a book's realized per-period PnL into

* **factor PnL** — the factor exposure we carried (``p = B'w``) times the realized factor
  return ``f`` (and, per factor, ``p_k · f_k``), and
* **specific PnL** — the idiosyncratic residual (total - factor).

Convention matches the backtest engines: the weight formed on ``t-1`` earns the return on
``t`` (``held = weights.shift(1)``), so factor + specific sum to total by construction.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quant.risk.factor_model import FactorModel


@dataclass(frozen=True)
class PnlAttribution:
    """Per-date PnL split into factor / specific, with a per-factor breakdown.

    Attributes:
        total: realized PnL per date (``Σ held_w · r``).
        factor: the factor-attributed part per date.
        specific: the idiosyncratic residual per date (``total - factor``).
        by_factor: ``(dates x factors)`` per-factor PnL (sums across columns to ``factor``).
    """

    total: pd.Series
    factor: pd.Series
    specific: pd.Series
    by_factor: pd.DataFrame

    def summary(self) -> dict[str, object]:
        """Cumulative totals and the factor share of PnL."""
        total = float(self.total.sum())
        factor = float(self.factor.sum())
        specific = float(self.specific.sum())
        return {
            "total": total,
            "factor": factor,
            "specific": specific,
            "by_factor": self.by_factor.sum(),
            "factor_share": (factor / total) if total != 0 else float("nan"),
        }


def attribute_pnl(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    model: FactorModel,
    *,
    factor_returns: pd.DataFrame | None = None,
) -> PnlAttribution:
    """Split a book's realized PnL into factor vs. specific using the fitted risk model.

    Args:
        weights: ``(dates x names)`` target book; the weight on ``t-1`` earns the return on ``t``.
        returns: ``(dates x names)`` realized per-period returns.
        model: a fitted :class:`FactorModel` supplying exposures and factor returns.
        factor_returns: optional override for the realized factor returns (defaults to the
            model's estimated ``factor_returns``).
    """
    names = returns.columns
    held = weights.reindex(index=returns.index, columns=names).shift(1)
    total = (held * returns).sum(axis=1, min_count=1).fillna(0.0)

    fr = model.factor_returns if factor_returns is None else factor_returns
    fr = fr.reindex(returns.index)

    # Book factor exposure carried into each date: p_{t-1,k} = Σ_i w_{t-1,i} B_{t-1,i,k}.
    carried = {
        f: (weights * model.exposures[f].reindex(index=weights.index, columns=weights.columns))
        .sum(axis=1, min_count=1)
        .reindex(returns.index)
        .shift(1)
        for f in model.factor_names
    }
    exposure = pd.DataFrame(carried)  # dates x factors
    by_factor = (exposure * fr).reindex(index=returns.index, columns=model.factor_names).fillna(0.0)
    factor = by_factor.sum(axis=1)
    specific = total - factor
    return PnlAttribution(total=total, factor=factor, specific=specific, by_factor=by_factor)
