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

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.alpha.features import cs_zscore
from quant.data.liquidity import dollar_volume


def _rolling_beta(returns: pd.DataFrame, market: pd.Series, window: int) -> pd.DataFrame:
    """Rolling OLS beta of each name vs the market return, per date (causal)."""
    cov = returns.rolling(window).cov(market)
    var = market.rolling(window).var()
    return cov.div(var, axis=0)


def _cs_value_z(panel: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional *value* z-score per date: ``(x - rowmean) / rowstd`` (NaN-safe).

    Distinct from :func:`cs_zscore`, which z-scores *ranks*. Non-linear size must be value-based:
    ranking is invariant to the monotone cube (``rank(s³) == rank(s)``), so a rank z-score of the
    cube collapses back onto size and carries no curvature. Values keep the curvature."""
    return panel.sub(panel.mean(axis=1), axis=0).div(panel.std(axis=1).replace(0, np.nan), axis=0)


def _nonlinear_size(log_mcap: pd.DataFrame, size_factor: pd.DataFrame) -> pd.DataFrame:
    """Barra USE4 "Non-linear Size" / CNE6 "Mid Cap" - the curvature of the size-return relation.

    Value-standardize ``ln(market cap)`` per date and winsorize at +/-3 sigma (so one tiny name
    can't dominate the cube), cube it, and re-standardize — that is the raw curvature signal. Then
    **orthogonalize it against the model's actual ``size`` factor last** (residual of the
    cross-sectional projection onto ``size_factor``) so the exposure is exactly size-orthogonal —
    pure curvature, no leftover linear size tilt — and value-standardize the residual. The cube is
    value-based on purpose: rank z-scores are invariant to the monotone cube (``rank(s³)==rank(s)``)
    and would collapse back onto size. Purely per-date cross-sectional ⇒ strictly causal;
    ``min_count=1`` ignores NaN names."""
    z = _cs_value_z(log_mcap).clip(-3.0, 3.0)
    z = z.sub(z.mean(axis=1), axis=0)  # re-center after winsorizing so the cube is well-scaled
    cube = _cs_value_z(z**3)
    s = size_factor
    b = (cube * s).sum(axis=1, min_count=1) / (s * s).sum(axis=1, min_count=1)
    return _cs_value_z(cube.sub(s.mul(b, axis=0)))


def _size_decile_dummies(log_mcap: pd.DataFrame, *, n_deciles: int = 10) -> dict[str, pd.DataFrame]:
    """Per-date market-cap decile one-hot panels — nonparametric size for XS residualization.

    Rank names by ``ln(mcap)`` within each date (ties averaged), map ranks onto ``n_deciles``
    equal-count buckets, and emit ``size_decile_0`` … ``size_decile_{n-1}`` as 0/1 panels
    (0 = smallest). Names with NaN mcap are 0 in every bucket. Purely per-date ⇒ causal.

    Dates with fewer than ``n_deciles`` finite names leave all buckets at 0 (degenerate — the
    downstream ``lstsq`` fit will skip / min-norm the date). Like sector dummies, the full set
    sums to the market intercept for covered names; ``lstsq`` absorbs the collinearity.
    """
    if n_deciles < 2:
        raise ValueError(f"n_size_deciles must be >= 2, got {n_deciles}")

    ranks = log_mcap.rank(axis=1, method="average", na_option="keep")
    n_valid = log_mcap.notna().sum(axis=1).to_numpy(dtype=float)
    rank_arr = ranks.to_numpy(dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        # equal-count buckets: floor((rank-1) * n / n_valid), clipped to [0, n-1]
        decile = np.floor((rank_arr - 1.0) * n_deciles / n_valid[:, None])
    decile = np.clip(decile, 0, n_deciles - 1)
    invalid = ~np.isfinite(rank_arr) | (n_valid[:, None] < n_deciles)

    out: dict[str, pd.DataFrame] = {}
    for d in range(n_deciles):
        flags = (decile == d) & ~invalid
        out[f"size_decile_{d}"] = pd.DataFrame(
            flags.astype(float), index=log_mcap.index, columns=log_mcap.columns
        )
    return out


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
    shares_outstanding: pd.Series | Mapping[str, float] | None = None,
    size: bool = False,
    nonlinear_size: bool = False,
    size_decile: bool = False,
    n_size_deciles: int = 10,
    sector_map: Mapping[str, str] | None = None,
    sector: bool = False,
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
        shares_outstanding: static per-name share count (index/keys = ``close`` columns);
            required when ``size=True``. It is deliberately static (non-PIT): the cross-sectional
            *rank* of ``ln(market cap)`` is what the regression uses, and that rank is insensitive
            to the modest time drift of a share count, so using today's snapshot over history does
            not leak future information (a name absent here becomes NaN size — never guessed).
        size: add a ``"size"`` style exposure = ``ln(shares_outstanding * close)`` (log market
            cap), cross-sectionally z-scored like the other style factors when ``standardize`` is
            True (default False, backward compatible). Raises ``ValueError`` if True without
            ``shares_outstanding``. size is a real style axis the base five happen to omit — the
            dominant unmeasured exposure of a micro-cap book.
        nonlinear_size: Barra USE4 / CNE6 Mid-Cap curvature companion (default False).
        size_decile: append nonparametric ``size_decile_0`` … ``size_decile_{n-1}`` one-hot
            panels from per-date ``ln(mcap)`` ranks (default False). Use when a linear (+NLS)
            size slope leaves a deep-tail residual on micro-cap books — A-share size-return is
            extremely nonlinear; decile dummies clean the *cross-sectional* attribution lens.
            Requires ``size=True``. Like sector dummies: 0/1, never z-scored, appended after
            standardization. Skill verdicts still belong to time-series
            :func:`~quant.risk.spanning.spanning_regression`; this only tightens the XS ruler.
        n_size_deciles: number of equal-count size buckets when ``size_decile=True`` (default 10).
            Must be ``>= 2``.
        sector_map: ``{ticker: sector}`` map (e.g. GICS); required when ``sector=True``.
        sector: append one-hot ``sector_<s>`` industry exposures via :func:`sector_dummies`
            (default False, backward compatible). Like ``market``, these categorical 0/1 level
            columns are appended *after* standardization and are never z-scored. Raises
            ``ValueError`` if True without ``sector_map``. NOTE the full set of industry dummies
            sums to the ``market`` intercept column, so enabling both makes the design matrix
            rank-deficient; the downstream ``lstsq`` fits (``FactorModel.fit`` and the e2e) take
            the minimum-norm solution, so the column space — and thus the fitted values / R² — is
            unaffected.

    Returns:
        ``{factor_name: (dates x names)}`` — ``momentum``, ``short_reversal``, ``volatility``,
        ``beta``, when ``volume`` is given ``liquidity``, when ``size`` is True ``size``, when
        ``nonlinear_size`` / ``size_decile`` are on the corresponding companions, when
        ``market_intercept`` is True ``market`` (constant 1.0), and when ``sector`` is True one
        ``sector_<s>`` panel per sector.
    """
    if size and shares_outstanding is None:
        raise ValueError("size=True requires shares_outstanding (a per-name share count).")
    if nonlinear_size and not size:
        raise ValueError(
            "nonlinear_size=True requires size=True (it is derived from the size exposure)."
        )
    if size_decile and not size:
        raise ValueError(
            "size_decile=True requires size=True (decile buckets are built from ln(mcap))."
        )
    if size_decile and n_size_deciles < 2:
        raise ValueError(f"n_size_deciles must be >= 2, got {n_size_deciles}")
    if sector and sector_map is None:
        raise ValueError("sector=True requires sector_map (a {ticker: sector} mapping).")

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
    if size:
        shares = pd.Series(shares_outstanding, dtype=float).reindex(close.columns)
        market_cap = close.mul(shares, axis=1)
        raw["size"] = np.log(market_cap.where(market_cap > 0))

    out = raw if not standardize else {name: cs_zscore(panel) for name, panel in raw.items()}
    if nonlinear_size:
        # Barra USE4 "Non-linear Size" / CNE6 "Mid Cap": the curvature of the size-return
        # relationship a single ln-mcap slope misses (the non-monotone small-firm/mid-cap
        # effect). Derived from the *standardized* size so it composes with the other z-scored
        # styles; appended after standardization since it is itself a finished z-scored exposure.
        out = dict(out)
        out["nonlinear_size"] = _nonlinear_size(raw["size"], out["size"])
    if size_decile:
        # Nonparametric size buckets (0=smallest). Categorical 0/1 — never z-scored; same
        # placement as sector / market intercept (after style standardization).
        out = dict(out)
        out.update(_size_decile_dummies(raw["size"], n_deciles=n_size_deciles))
    if market_intercept:
        out = dict(out)
        out["market"] = pd.DataFrame(1.0, index=close.index, columns=close.columns)
    if sector:
        assert sector_map is not None  # guarded above
        out = dict(out)
        out.update(sector_dummies(sector_map, close.index, close.columns))
    return out


def sector_dummies(
    sector_map: Mapping[str, str],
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
