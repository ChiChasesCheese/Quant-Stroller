"""Combine several uncorrelated strategy "sleeves" (return streams) into a portfolio.

A single Sharpe-0.6 strategy is unremarkable; the value of an uncorrelated, market-neutral
sleeve (like G10 FX value) is that combining N of them stacks the Sharpe (~x sqrt(N) when
independent and equal-quality), and the ensemble can then be levered more safely than any
single leg. This module quantifies that: align return streams, measure their correlation,
combine them (inverse-vol or equal weight), and report the diversification benefit."""

from __future__ import annotations

import numpy as np
import pandas as pd


def align_returns(returns: dict[str, pd.Series]) -> pd.DataFrame:
    """Inner-join the sleeves on their common dates (drop rows where any is missing)."""
    return pd.DataFrame(returns).dropna()


def correlation_matrix(returns: dict[str, pd.Series]) -> pd.DataFrame:
    return align_returns(returns).corr()


def _weights(panel: pd.DataFrame, scheme: str) -> pd.Series:
    if scheme == "equal":
        w = pd.Series(1.0, index=panel.columns)
    elif scheme == "inverse_vol":
        inv = 1.0 / panel.std().replace(0.0, np.nan)
        w = inv.fillna(0.0)
    else:
        raise ValueError(f"unknown scheme {scheme!r} (use 'equal' or 'inverse_vol')")
    total = w.sum()
    return w / total if total > 0 else w


def combine_sleeves(returns: dict[str, pd.Series], *, scheme: str = "inverse_vol") -> pd.Series:
    """Portfolio daily return series from weighting the aligned sleeves.

    `inverse_vol` weights each sleeve by 1/its-vol (risk parity-ish — the noisier leg gets
    less); `equal` weights them equally. Weights are static (computed over the full sample)."""
    panel = align_returns(returns)
    if panel.empty:
        return pd.Series(dtype=float)
    w = _weights(panel, scheme)
    return (panel * w).sum(axis=1)


def diversification_report(
    returns: dict[str, pd.Series], *, scheme: str = "inverse_vol", periods_per_year: int = 252
) -> dict[str, object]:
    """Per-sleeve Sharpe, mean pairwise correlation, the combined Sharpe, and the
    diversification ratio (combined Sharpe / the best single sleeve's Sharpe)."""
    panel = align_returns(returns)

    def _sharpe(r: pd.Series) -> float:
        return float(r.mean() / r.std() * np.sqrt(periods_per_year)) if r.std() > 0 else 0.0

    per = {c: _sharpe(panel[c]) for c in panel.columns}
    corr = panel.corr()
    off = corr.where(~np.eye(len(corr), dtype=bool))
    mean_corr = float(np.nanmean(off.to_numpy())) if len(corr) > 1 else 0.0
    combined = _sharpe(combine_sleeves(returns, scheme=scheme))
    best = max(per.values()) if per else 0.0
    return {
        "per_sleeve_sharpe": per,
        "mean_correlation": mean_corr,
        "combined_sharpe": combined,
        "div_ratio": float(combined / best) if best > 0 else 0.0,
    }
