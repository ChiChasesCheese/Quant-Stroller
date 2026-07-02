"""Combine many feature panels into one cross-sectional score panel.

Every public function takes ``features: Mapping[name -> panel]`` where each panel
is a ``dates x tickers`` DataFrame already shaped as a cross-sectional signal
(higher = more attractive within a date). The fitted variants additionally take
``forward_returns`` (``dates x tickers``): the value at row ``t`` is the return
realised over the *next* period and is therefore only observable at ``t + 1``.

Causality is the whole contract. Two rules make every score strictly causal, so
a truncation-invariance gate (delete all data after ``t`` -> ``score.loc[t]``
unchanged) holds for every function here:

* a feature value at row ``t`` is observable at ``t`` and may be used at ``t``;
* a ``forward_returns`` value at row ``t`` is observable only at ``t + 1``, so any
  weight/coefficient applied at date ``t`` is fit on ``forward_returns`` rows
  ``<= t - 1`` only.

Two real fitted implementations share that contract -- IC-weighting and a rolling
cross-sectional ridge -- which is what makes the IC-vs-ridge split a real seam
rather than a premature one.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import reduce

import numpy as np
import numpy.typing as npt
import pandas as pd

__all__ = [
    "equal_weight",
    "ic_weight",
    "ic_weights",
    "rank_ic",
    "rolling_ridge",
    "rolling_ridge_betas",
]


def _zscore(panel: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional (per-date) z-score; uses only the values within each row."""
    mu = panel.mean(axis=1)
    sd = panel.std(axis=1, ddof=0).replace(0.0, np.nan)
    return panel.sub(mu, axis=0).div(sd, axis=0)


def _row_corr(a: pd.DataFrame, b: pd.DataFrame) -> pd.Series:
    """Per-date cross-sectional Pearson correlation on the two panels' common support."""
    mask = a.notna() & b.notna()
    a = a.where(mask)
    b = b.where(mask)
    a = a.sub(a.mean(axis=1), axis=0)
    b = b.sub(b.mean(axis=1), axis=0)
    num = (a * b).sum(axis=1, min_count=1)
    den = np.sqrt((a * a).sum(axis=1, min_count=1) * (b * b).sum(axis=1, min_count=1))
    return num / den.replace(0.0, np.nan)


def rank_ic(feature: pd.DataFrame, forward_returns: pd.DataFrame) -> pd.Series:
    """Per-date cross-sectional rank information coefficient (Spearman).

    For each date, the Spearman correlation between the feature and the realised
    forward return across tickers. Indexed by date ``t``: because the forward
    return at row ``t`` is only observable at ``t + 1``, this value is itself only
    known one period later -- callers must lag it before using it as a weight.
    """
    cols = feature.columns.union(forward_returns.columns)
    idx = feature.index.union(forward_returns.index)
    f = feature.reindex(index=idx, columns=cols).rank(axis=1)
    y = forward_returns.reindex(index=idx, columns=cols).rank(axis=1)
    return _row_corr(f, y)


def _grid(features: Mapping[str, pd.DataFrame]) -> tuple[list[str], pd.Index, pd.Index]:
    """Sorted feature names + the union date index and ticker columns."""
    if not features:
        raise ValueError("features must contain at least one panel")
    names = sorted(features)
    index = reduce(lambda a, b: a.union(b), (features[n].index for n in names))
    columns = reduce(lambda a, b: a.union(b), (features[n].columns for n in names))
    return names, index, columns


def ic_weights(
    features: Mapping[str, pd.DataFrame],
    forward_returns: pd.DataFrame,
    *,
    window: int = 252,
) -> pd.DataFrame:
    """Causal trailing rank-IC weight for each feature (``dates x feature-name``).

    The weight applied at date ``t`` is the rolling mean over ``window`` of each
    feature's per-date rank-IC, **lagged one period** so it only averages ICs whose
    forward return was already realised by ``t`` (the IC at row ``s`` needs the
    forward return at ``s``, observable at ``s + 1 <= t``). A feature whose recent
    cross-sectional predictiveness is zero earns ~0 weight; a sign-flipped feature
    earns a negative weight and is automatically inverted.
    """
    names, index, columns = _grid(features)
    min_periods = max(2, window // 2)
    fwd = forward_returns.reindex(index=index, columns=columns)
    weights = {}
    for n in names:
        ic = rank_ic(features[n].reindex(index=index, columns=columns), fwd)
        weights[n] = ic.shift(1).rolling(window, min_periods=min_periods).mean()
    return pd.DataFrame(weights, index=index, columns=names)


def ic_weight(
    features: Mapping[str, pd.DataFrame],
    forward_returns: pd.DataFrame,
    *,
    window: int = 252,
) -> pd.DataFrame:
    """IC-weighted combined score: ``sum_f w_f(t) * zscore(feature_f).loc[t]``.

    ``w_f`` is the causal trailing rank-IC weight (:func:`ic_weights`), so the score
    at date ``t`` uses only information observable by ``t``: deleting all data after
    ``t`` leaves ``score.loc[t]`` unchanged. Higher score = more attractive.
    """
    names, index, columns = _grid(features)
    w = ic_weights(features, forward_returns, window=window)
    score: pd.DataFrame | None = None
    for n in names:
        z = _zscore(features[n]).reindex(index=index, columns=columns)
        contrib = z.mul(w[n], axis=0)
        score = contrib if score is None else score.add(contrib, fill_value=0.0)
    assert score is not None  # _grid guarantees >= 1 feature
    return score.where(w.notna().any(axis=1), other=np.nan)


def _feature_cube(
    features: Mapping[str, pd.DataFrame], index: pd.Index, columns: pd.Index, names: list[str]
) -> npt.NDArray[np.float64]:
    """Stack z-scored feature panels into a ``(T, N, F)`` cube aligned to the grid."""
    panels = [_zscore(features[n]).reindex(index=index, columns=columns).to_numpy() for n in names]
    cube: npt.NDArray[np.float64] = np.stack(panels, axis=2).astype(np.float64)
    return cube


def rolling_ridge_betas(
    features: Mapping[str, pd.DataFrame],
    forward_returns: pd.DataFrame,
    *,
    train: int = 756,
    refit: int = 21,
    alpha: float = 10.0,
    embargo: int = 0,
) -> pd.DataFrame:
    """Coefficients of a rolling cross-sectional ridge (``dates x feature-name``).

    The ridge predicts ``forward_returns`` from the stacked z-scored features via the
    numpy normal equations ``beta = (XᵀX + alpha*I)⁻¹ Xᵀy``. It is refit every
    ``refit`` days on a schedule **anchored at the start** (so truncating the input
    never shifts the refit grid), training only on rows whose forward return is
    already realised by the fit date (row ``r`` is eligible iff ``r + 1 + embargo <= t``).
    **Set ``embargo = horizon - 1`` when the target is an h-day forward return** — with
    the default 0, the last ``h - 1`` training rows' targets are not yet realised at the
    fit date and leak post-fit prices into the beta (the purge problem). The fitted
    ``beta`` is then carried forward and applied at later dates. Rows before the first
    fit (``< train``) are NaN.
    """
    if embargo < 0:
        raise ValueError("embargo must be >= 0")
    names, index, columns = _grid(features)
    n_f = len(names)
    feats = _feature_cube(features, index, columns, names)
    fwd = forward_returns.reindex(index=index, columns=columns).to_numpy().astype(np.float64)
    n_t = feats.shape[0]
    ridge = alpha * np.eye(n_f)
    betas = np.full((n_t, n_f), np.nan)
    beta: npt.NDArray[np.float64] | None = None
    next_refit = train
    for t in range(n_t):
        if t >= next_refit:
            # only rows whose forward return is realised by date t (r + 1 + embargo <= t)
            cut = t - embargo
            if cut > 0:
                x = feats[:cut].reshape(-1, n_f)
                y = fwd[:cut].reshape(-1)
                ok = np.isfinite(y) & np.isfinite(x).all(axis=1)
                if int(ok.sum()) > n_f * 5:
                    xo, yo = x[ok], y[ok]
                    beta = np.linalg.solve(xo.T @ xo + ridge, xo.T @ yo)
            next_refit += refit
        if beta is not None:
            betas[t] = beta
    return pd.DataFrame(betas, index=index, columns=names)


def rolling_ridge(
    features: Mapping[str, pd.DataFrame],
    forward_returns: pd.DataFrame,
    *,
    train: int = 756,
    refit: int = 21,
    alpha: float = 10.0,
    embargo: int = 0,
) -> pd.DataFrame:
    """Score from a rolling cross-sectional ridge: ``feature_f(t) . beta_f(t)``.

    ``beta`` is the causal fit of :func:`rolling_ridge_betas` (pass ``embargo = h - 1``
    for an h-day forward-return target), applied to the same date's z-scored features,
    so the score at date ``t`` uses only data observable by ``t`` (truncation-invariant).
    Rows before the first fit are NaN. Higher = more attractive.
    """
    names, index, columns = _grid(features)
    feats = _feature_cube(features, index, columns, names)
    betas = rolling_ridge_betas(
        features, forward_returns, train=train, refit=refit, alpha=alpha, embargo=embargo
    ).to_numpy()
    score: npt.NDArray[np.float64] = np.einsum("tnf,tf->tn", feats, betas)
    return pd.DataFrame(score, index=index, columns=columns)


def equal_weight(features: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """Mean of the cross-sectionally z-scored feature panels (the baseline).

    Strictly causal by construction: each output row depends only on the same
    input row (z-score is per-date).
    """
    names, index, columns = _grid(features)
    stack = np.stack(
        [_zscore(features[n]).reindex(index=index, columns=columns).to_numpy() for n in names]
    )
    with np.errstate(invalid="ignore"):
        summed = np.nansum(stack, axis=0)
        count = np.sum(~np.isnan(stack), axis=0)
    mean = np.where(count > 0, summed / np.where(count == 0, 1, count), np.nan)
    return pd.DataFrame(mean, index=index, columns=columns)
