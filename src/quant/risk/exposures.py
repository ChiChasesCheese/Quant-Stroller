"""Causal style / sector factor-exposure builders — the F1 design-matrix source.

Turns the data we already have (close, optionally volume, a sector map) into the ``{factor:
(dates x names)}`` exposures that :class:`quant.risk.FactorModel` and
:func:`quant.risk.factor_neutralize` consume. Every exposure on date ``t`` uses only
information available at ``t`` (backward rolling windows + shifts), so it is strictly causal
and composes with the truncation gate. Style exposures are cross-sectionally z-scored (via
:func:`quant.alpha.features.cs_zscore`) so factors are comparable and the regression is
well-scaled.

Style factors buildable from price/volume alone: ``momentum`` (12-1), ``short_reversal``
(1M), ``volatility`` (trailing return std), ``beta`` (rolling vs an equal-weight market),
``liquidity`` (log trailing dollar volume). ``value`` / ``size`` need fundamentals / market
cap and are left to a caller that has them (pass them straight to ``FactorModel``/
``factor_neutralize`` alongside these).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.features import cs_zscore
from quant.data.liquidity import dollar_volume


def _rolling_beta(returns: pd.DataFrame, market: pd.Series, window: int) -> pd.DataFrame:
    """Rolling OLS beta of each name vs the market return, per date (causal)."""
    cov = returns.rolling(window).cov(market)
    var = market.rolling(window).var()
    return cov.div(var, axis=0)


def style_exposures(
    close: pd.DataFrame,
    *,
    volume: pd.DataFrame | None = None,
    market: pd.Series | None = None,
    standardize: bool = True,
    mom_lookback: int = 252,
    mom_gap: int = 21,
    reversal_window: int = 21,
    vol_window: int = 60,
    beta_window: int = 252,
    liquidity_window: int = 60,
    market_intercept: bool = False,
) -> dict[str, pd.DataFrame]:
    """Build causal, (optionally) z-scored style exposures from a close panel.

    Args:
        close: ``(dates x names)`` prices (adjusted).
        volume: optional ``(dates x names)`` share volume; enables the ``liquidity`` factor.
        market: optional market return series; defaults to the equal-weight cross-sectional
            mean return.
        standardize: cross-sectionally z-score each exposure per date (default True). Pass
            False to get the raw factor values (useful for inspection / tests).
        market_intercept: add a ``"market"`` exposure column that is exactly ``1.0`` for every
            name on every date (default False, backward compatible). This is a common level,
            not a style spread, so it is never cross-sectionally z-scored (a constant row has
            zero cross-sectional std — z-scoring would divide by zero); it is appended after
            standardization regardless of the ``standardize`` flag. In the factor-model
            regression it acts as a market intercept, absorbing the day's common up/down move
            into its own factor instead of leaking it into every name's ``specific`` residual
            (the failure mode on broad up/down days with no level term in the design matrix).

    Returns:
        ``{factor_name: (dates x names)}`` — ``momentum``, ``short_reversal``, ``volatility``,
        ``beta``, when ``volume`` is given ``liquidity``, and when ``market_intercept`` is
        True, ``market`` (constant 1.0).
    """
    returns = close.pct_change(fill_method=None)
    mkt = returns.mean(axis=1) if market is None else market.reindex(returns.index)

    raw: dict[str, pd.DataFrame] = {
        "momentum": close.shift(mom_gap) / close.shift(mom_lookback) - 1.0,
        "short_reversal": -(close / close.shift(reversal_window) - 1.0),
        "volatility": returns.rolling(vol_window).std(),
        "beta": _rolling_beta(returns, mkt, beta_window),
    }
    if volume is not None:
        dv = dollar_volume(close, volume).rolling(liquidity_window).mean()
        raw["liquidity"] = np.log(dv.where(dv > 0))

    out = raw if not standardize else {name: cs_zscore(panel) for name, panel in raw.items()}
    if market_intercept:
        out = dict(out)
        out["market"] = pd.DataFrame(1.0, index=close.index, columns=close.columns)
    return out


def sector_dummies(
    sector_map: dict[str, str],
    index: pd.Index,
    columns: pd.Index,
) -> dict[str, pd.DataFrame]:
    """One-hot sector exposure panels from a ``{ticker: sector}`` map.

    Returns ``{f"sector_{s}": (index x columns)}`` where each panel is 1.0 for names in that
    sector and 0.0 otherwise (constant over time). A name absent from ``sector_map`` is 0 in
    every sector. Sectors are emitted in first-seen order over ``columns``.
    """
    sectors: list[str] = []
    for name in columns:
        s = sector_map.get(str(name))
        if s is not None and s not in sectors:
            sectors.append(s)

    out: dict[str, pd.DataFrame] = {}
    for s in sectors:
        flags = pd.Series(
            {name: 1.0 if sector_map.get(str(name)) == s else 0.0 for name in columns}
        )
        panel = pd.DataFrame(
            np.tile(flags.to_numpy(dtype=float), (len(index), 1)), index=index, columns=columns
        )
        out[f"sector_{s}"] = panel
    return out
