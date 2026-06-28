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


def _mean_off_diagonal(corr: pd.DataFrame) -> float:
    if len(corr) < 2:
        return 0.0
    off = corr.where(~np.eye(len(corr), dtype=bool))
    return float(np.nanmean(off.to_numpy()))


def stress_correlation(
    returns: dict[str, pd.Series], *, benchmark: str, q: float = 0.05
) -> dict[str, object]:
    """Correlation conditional on stress vs calm — the defense against correlation breakdown.

    Average correlation lies: sleeves that look ~0-correlated in normal times can spike toward
    +1 in a crisis (forced deleveraging, risk-off), exactly when diversification is needed.
    This splits the days by the `benchmark` sleeve's worst `q` quantile (stress) vs the rest
    (calm) and reports both correlation matrices plus `breakdown` = stress mean corr - calm
    mean corr (positive = diversification degrades under stress). Measure THIS, not the average."""
    panel = align_returns(returns)
    if benchmark not in panel.columns:
        raise ValueError(f"benchmark {benchmark!r} not among sleeves {list(panel.columns)}")
    bench = panel[benchmark]
    is_stress = bench <= bench.quantile(q)
    calm_corr, stress_corr = panel[~is_stress].corr(), panel[is_stress].corr()
    calm_mc, stress_mc = _mean_off_diagonal(calm_corr), _mean_off_diagonal(stress_corr)
    return {
        "calm_corr": calm_corr,
        "stress_corr": stress_corr,
        "calm_mean_corr": calm_mc,
        "stress_mean_corr": stress_mc,
        "breakdown": stress_mc - calm_mc,
    }


def diversification_report(
    returns: dict[str, pd.Series], *, scheme: str = "inverse_vol", periods_per_year: int = 252
) -> dict[str, object]:
    """Per-sleeve Sharpe, mean pairwise correlation, the combined Sharpe, and the
    diversification ratio (combined Sharpe / the best single sleeve's Sharpe)."""
    panel = align_returns(returns)

    def _sharpe(r: pd.Series) -> float:
        return float(r.mean() / r.std() * np.sqrt(periods_per_year)) if r.std() > 0 else 0.0

    per = {c: _sharpe(panel[c]) for c in panel.columns}
    mean_corr = _mean_off_diagonal(panel.corr())
    combined = _sharpe(combine_sleeves(returns, scheme=scheme))
    best = max(per.values()) if per else 0.0
    return {
        "per_sleeve_sharpe": per,
        "mean_correlation": mean_corr,
        "combined_sharpe": combined,
        "div_ratio": float(combined / best) if best > 0 else 0.0,
    }
