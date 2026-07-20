"""Marginal contribution of a candidate pod/family to an existing book (qs-r0c).

The incremental-allocation question a central risk desk asks before adding a sleeve:
*does this candidate help because it earns more, or because it diversifies?* Adding a
weight ``w`` of candidate ``c`` to book ``b`` moves the book Sharpe by

    dS/dw |_(w=0) = (mu_c - mu_b) / sigma_b        # return-driven
                  + S_b * (1 - rho * sigma_c / sigma_b)   # diversification-driven

(both in annualized-Sharpe-per-unit-weight). The first term is positive when the
candidate simply out-earns the book; the second is positive when ``rho * sigma_c <
sigma_b`` — the candidate lowers book vol faster than it dilutes return. Alongside the
exact ``ΔSharpe`` at a fixed test-weight sweep, the split says *why* a candidate helps
(or doesn't). Pure and causal over realized returns; a report, never an allocator gate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class MarginalContribution:
    """Two-source decomposition of a candidate's marginal Sharpe contribution."""

    candidate: str
    n_obs: int
    base_sharpe: float
    candidate_sharpe: float
    correlation: float
    return_driven: float
    diversification_driven: float
    marginal_sharpe: float
    sweep: pd.DataFrame = field(default_factory=pd.DataFrame)


def _annualized(returns: pd.Series, periods_per_year: int) -> tuple[float, float, float]:
    """(annualized mean, annualized vol, annualized Sharpe) — sample std, ddof=1."""
    mean = float(returns.mean()) * periods_per_year
    std = float(returns.std(ddof=1)) * np.sqrt(periods_per_year)
    sharpe = mean / std if std > 0 else 0.0
    return mean, std, sharpe


def _aggregate_book(
    book_returns: pd.Series | pd.DataFrame | dict[str, pd.Series],
) -> pd.Series:
    """Base book aggregate return series (equal-weight mean if given per-pod streams)."""
    if isinstance(book_returns, pd.Series):
        return book_returns
    frame = book_returns if isinstance(book_returns, pd.DataFrame) else pd.DataFrame(book_returns)
    return frame.mean(axis=1, skipna=False)


def marginal_contribution(
    book_returns: pd.Series | pd.DataFrame | dict[str, pd.Series],
    candidate_returns: pd.Series,
    *,
    name: str = "candidate",
    test_weights: Sequence[float] = (0.05, 0.10, 0.20),
    periods_per_year: int = 252,
) -> MarginalContribution:
    """Decompose a candidate's marginal Sharpe into return vs diversification sources.

    ``book_returns`` is the existing book's aggregate return series, or a set of pod
    streams (equal-weighted into the base book). Series are inner-joined on common dates
    and NaN rows dropped. The ``sweep`` reports the *exact* combined Sharpe and ΔSharpe at
    each fixed test weight (book held at ``1-w``, candidate at ``w``); the scalar fields
    report the ``w→0`` derivative and its two-source split.
    """
    base = _aggregate_book(book_returns)
    joined = pd.concat([base.rename("book"), candidate_returns.rename("cand")], axis=1).dropna()
    n = len(joined)
    if n < 2:
        return MarginalContribution(
            candidate=name,
            n_obs=n,
            base_sharpe=0.0,
            candidate_sharpe=0.0,
            correlation=float("nan"),
            return_driven=0.0,
            diversification_driven=0.0,
            marginal_sharpe=0.0,
            sweep=pd.DataFrame(columns=["weight", "combined_sharpe", "delta_sharpe"]),
        )

    rb, rc = joined["book"], joined["cand"]
    mu_b, sigma_b, s_b = _annualized(rb, periods_per_year)
    mu_c, sigma_c, s_c = _annualized(rc, periods_per_year)
    rho = float(rb.corr(rc)) if sigma_b > 0 and sigma_c > 0 else float("nan")

    if sigma_b > 0 and np.isfinite(rho):
        return_driven = (mu_c - mu_b) / sigma_b
        diversification_driven = s_b * (1.0 - rho * sigma_c / sigma_b)
    else:
        return_driven = diversification_driven = 0.0
    marginal = return_driven + diversification_driven

    rows = []
    for w in test_weights:
        combined = (1.0 - w) * rb + w * rc
        _, _, s_combined = _annualized(combined, periods_per_year)
        rows.append(
            {"weight": float(w), "combined_sharpe": s_combined, "delta_sharpe": s_combined - s_b}
        )
    sweep = pd.DataFrame(rows, columns=["weight", "combined_sharpe", "delta_sharpe"])

    return MarginalContribution(
        candidate=name,
        n_obs=n,
        base_sharpe=s_b,
        candidate_sharpe=s_c,
        correlation=rho,
        return_driven=return_driven,
        diversification_driven=diversification_driven,
        marginal_sharpe=marginal,
        sweep=sweep,
    )


def candidate_marginal_contributions(
    book_returns: pd.Series | pd.DataFrame | dict[str, pd.Series],
    candidates: dict[str, pd.Series],
    *,
    test_weights: Sequence[float] = (0.05, 0.10, 0.20),
    periods_per_year: int = 252,
) -> list[MarginalContribution]:
    """Batch :func:`marginal_contribution` for named candidate families.

    Order follows ``candidates`` insertion order. Pure report helper — never decides
    capital allocation.
    """
    return [
        marginal_contribution(
            book_returns,
            series,
            name=name,
            test_weights=test_weights,
            periods_per_year=periods_per_year,
        )
        for name, series in candidates.items()
    ]


def marginal_contribution_summary(mc: MarginalContribution) -> dict[str, object]:
    """JSON-friendly dict of a :class:`MarginalContribution` (for ``BookResult.detail``)."""
    return {
        "candidate": mc.candidate,
        "n_obs": mc.n_obs,
        "base_sharpe": mc.base_sharpe,
        "candidate_sharpe": mc.candidate_sharpe,
        "correlation": mc.correlation,
        "return_driven": mc.return_driven,
        "diversification_driven": mc.diversification_driven,
        "marginal_sharpe": mc.marginal_sharpe,
        "sweep": mc.sweep.to_dict(orient="records"),
    }


def marginal_contribution_report(mc: MarginalContribution) -> str:
    """Render a :class:`MarginalContribution` as a Markdown report section."""
    lines = [f"## 增量持仓边际贡献 · `{mc.candidate}`(报告层,非闸门)", ""]
    if mc.n_obs < 2:
        lines += ["_与现有 book 的公共交易日不足,无法评估边际贡献。_", ""]
        return "\n".join(lines) + "\n"

    driver = "收益驱动" if mc.return_driven >= mc.diversification_driven else "分散化驱动"
    lines += [
        f"- 现有 book Sharpe **{mc.base_sharpe:+.2f}**;候选独立 Sharpe **{mc.candidate_sharpe:+.2f}**;"
        f"与 book 相关性 **{mc.correlation:+.2f}**(n={mc.n_obs})",
        f"- 边际 Sharpe(w→0 斜率)**{mc.marginal_sharpe:+.3f}** = "
        f"收益驱动 **{mc.return_driven:+.3f}** + 分散化驱动 **{mc.diversification_driven:+.3f}** "
        f"→ 主导来源:**{driver}**",
        "",
        "| 测试权重 | 合并 Sharpe | ΔSharpe |",
        "|---|---|---|",
    ]
    for _, r in mc.sweep.iterrows():
        lines.append(
            f"| {r['weight']:.0%} | {r['combined_sharpe']:+.2f} | {r['delta_sharpe']:+.3f} |"
        )
    lines += [
        "",
        "_收益驱动 = 候选超额均值抬升;分散化驱动 = `rho·sig_c < sig_b` 时候选降波快于稀释收益。_",
        "",
    ]
    return "\n".join(lines) + "\n"
