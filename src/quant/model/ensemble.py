"""Weak-signal ensembling — blend many signal panels into one book (Citadel-PRD F2).

The scoreboard vets survivors one at a time; the edge is *combining* many weak, low-correlation
signals (the "0.3 Sharpes -> >2.0" arithmetic). This layer takes several signal WEIGHT panels
and produces ONE tradeable ``(dates x names)`` book, weighting each signal by its return-stream
covariance so a redundant (highly-correlated) signal is down-weighted and a unique one earns
more. Reuses :func:`quant.portfolio.covariance.ledoit_wolf_cov` for shrinkage.

Distinct from ``portfolio.sleeves`` (return *series*, not a book) and ``model.combine``
(*feature* panels -> a *score*). The combination weights are computed causally (a trailing
window, lagged) so the blended book drops into ``run_experiment`` and clears the truncation gate.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.portfolio.covariance import ledoit_wolf_cov, sample_cov

_RIDGE = 1e-12


def signal_returns(signals: Mapping[str, pd.DataFrame], returns: pd.DataFrame) -> pd.DataFrame:
    """Each signal's realized daily return stream (``held = weights.shift(1)``)."""
    out: dict[str, pd.Series] = {}
    for name, sig in signals.items():
        held = sig.reindex(index=returns.index, columns=returns.columns).shift(1)
        out[name] = (held * returns).sum(axis=1, min_count=1).fillna(0.0)
    return pd.DataFrame(out)


def combo_weights(cov: pd.DataFrame, method: str = "min_variance") -> pd.Series:
    """Per-signal blend weights (summing to 1) from a signal-return covariance matrix.

    ``equal`` = 1/N; ``inverse_vol`` ∝ 1/vol; ``min_variance`` ∝ Σ⁻¹1 (negatives clipped to 0
    then renormalized — an alpha blend does not invert a signal). Falls back to equal weight if
    a scheme degenerates.
    """
    names = list(cov.columns)
    n = len(names)
    if n == 0:
        return pd.Series(dtype=float)
    diag = np.clip(np.diag(cov.to_numpy(dtype=float)), 1e-18, None)
    if method == "equal":
        w = np.ones(n)
    elif method == "inverse_vol":
        w = 1.0 / np.sqrt(diag)
    elif method == "min_variance":
        sigma = cov.to_numpy(dtype=float) + _RIDGE * np.eye(n)
        try:
            w = np.linalg.solve(sigma, np.ones(n))
        except np.linalg.LinAlgError:
            w = np.ones(n)
        w = np.clip(w, 0.0, None)
    else:
        raise ValueError(f"unknown method {method!r} (equal / inverse_vol / min_variance)")
    total = w.sum()
    if not np.isfinite(total) or total <= 0:
        w = np.ones(n)
        total = float(n)
    return pd.Series(w / total, index=names)


def _cov(sr: pd.DataFrame, shrinkage: bool) -> pd.DataFrame:
    return ledoit_wolf_cov(sr) if shrinkage else sample_cov(sr)


def blend_weights(
    signals: Mapping[str, pd.DataFrame],
    returns: pd.DataFrame,
    *,
    method: str = "min_variance",
    shrinkage: bool = True,
    window: int | None = None,
    min_periods: int = 60,
) -> pd.DataFrame:
    """Per-date cross-signal blend weights ``(dates x signal)`` (the ensemble's inner state).

    With ``window=None`` the weights are static over the full sample (mild lookahead — fine for
    a quick diagnostic); with ``window`` they are causal (the covariance on date ``t`` uses only
    signal returns strictly before ``t``; NaN rows before ``min_periods`` history).
    """
    names = list(signals)
    sr = signal_returns(signals, returns)
    idx = returns.index

    if window is None:
        c = combo_weights(_cov(sr.dropna(), shrinkage), method)
        return pd.DataFrame(
            np.tile(c.reindex(names).to_numpy(), (len(idx), 1)), index=idx, columns=names
        )
    rows: dict[pd.Timestamp, pd.Series] = {}
    sr_arr = sr.reindex(idx)
    for i in range(len(idx)):
        hist = sr_arr.iloc[max(0, i - window) : i].dropna()  # dates strictly before t
        # A zero-variance column means that signal hasn't traded yet in this window (e.g. a
        # momentum book still flat inside its formation period) — its covariance is undefined,
        # so treat it like insufficient history rather than feeding NaNs to the estimator.
        if len(hist) < min_periods or not bool((hist.std() > 0).all()):
            continue
        rows[idx[i]] = combo_weights(_cov(hist, shrinkage), method).reindex(names)
    return pd.DataFrame(rows).T.reindex(index=idx, columns=names)


def ensemble_signals(
    signals: Mapping[str, pd.DataFrame],
    returns: pd.DataFrame,
    *,
    method: str = "min_variance",
    shrinkage: bool = True,
    window: int | None = None,
    min_periods: int = 60,
) -> pd.DataFrame:
    """Blend several signal weight panels into one ``(dates x names)`` book.

    Each signal is weighted by :func:`combo_weights` of the signals' return-stream covariance
    (see :func:`blend_weights` for the weight series itself). With ``window=None`` the blend
    weights are static over the full sample (a mild lookahead — fine for a quick diagnostic).
    Pass ``window`` for CAUSAL, deployable weights: the covariance on date ``t`` uses only
    signal returns strictly before ``t``.

    Args:
        signals: ``{name: (dates x names) weight panel}``.
        returns: ``(dates x names)`` realized returns (to score each signal).
        method: ``equal`` / ``inverse_vol`` / ``min_variance``.
        shrinkage: use Ledoit-Wolf shrinkage on the signal covariance (else sample cov).
        window: trailing window for causal weights; ``None`` = static full-sample.
        min_periods: minimum history before a windowed weight is emitted (else all-zero book
            that date).
    """
    names = list(signals)
    idx = returns.index
    cw = blend_weights(
        signals,
        returns,
        method=method,
        shrinkage=shrinkage,
        window=window,
        min_periods=min_periods,
    )

    book = pd.DataFrame(0.0, index=idx, columns=returns.columns)
    for s in names:
        contrib = signals[s].reindex(index=idx, columns=returns.columns).mul(cw[s], axis=0)
        book = book.add(contrib, fill_value=0.0)
    return book.fillna(0.0)
