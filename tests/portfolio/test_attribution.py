"""Marginal-contribution decomposition (qs-r0c).

Pins the two-source split (return-driven vs diversification-driven), the fixed-weight
sweep, that the w->0 derivative matches the numeric slope, and the degenerate edges.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.attribution import (
    candidate_marginal_contributions,
    marginal_contribution,
    marginal_contribution_report,
    marginal_contribution_summary,
)


def _series(vals: list[float], start: str = "2020-01-01") -> pd.Series:
    idx = pd.date_range(start, periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def _synthetic(n: int = 500, seed: int = 0) -> tuple[pd.Series, pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    book = pd.Series(rng.normal(0.0005, 0.01, n), index=idx)
    # a diversifier: uncorrelated, similar vol, modest positive mean
    diversifier = pd.Series(rng.normal(0.0005, 0.01, n), index=idx)
    # a redundant high-corr sleeve: mostly the book plus a little noise
    redundant = book * 0.9 + pd.Series(rng.normal(0.0, 0.002, n), index=idx)
    return book, diversifier, redundant


def test_derivative_equals_numeric_slope_at_zero() -> None:
    book, cand, _ = _synthetic()
    mc = marginal_contribution(book, cand, periods_per_year=252)
    # finite-difference the exact combined Sharpe at a tiny weight
    eps = 1e-4
    combined = (1 - eps) * book + eps * cand
    s_combined = (combined.mean() / combined.std(ddof=1)) * np.sqrt(252)
    numeric_slope = (s_combined - mc.base_sharpe) / eps
    assert mc.marginal_sharpe == np.float64(mc.return_driven) + mc.diversification_driven
    assert abs(mc.marginal_sharpe - numeric_slope) < 0.05 * abs(numeric_slope) + 0.02


def test_diversifier_contribution_is_diversification_driven() -> None:
    book, diversifier, _ = _synthetic()
    mc = marginal_contribution(book, diversifier, name="div")
    # near-zero correlation, comparable Sharpe => the win comes from diversification
    assert abs(mc.correlation) < 0.15
    assert mc.diversification_driven > 0.0
    assert mc.diversification_driven > mc.return_driven


def test_redundant_sleeve_has_small_diversification_term() -> None:
    book, _, redundant = _synthetic()
    mc = marginal_contribution(book, redundant, name="redundant")
    # highly correlated, similar vol => rho*sigma_c/sigma_b ~ 1 => diversification ~ 0
    assert mc.correlation > 0.8
    assert abs(mc.diversification_driven) < abs(
        marginal_contribution(book, _synthetic()[1]).diversification_driven
    )


def test_sweep_covers_requested_weights_and_is_exact() -> None:
    book, cand, _ = _synthetic()
    mc = marginal_contribution(book, cand, test_weights=(0.1, 0.25))
    assert list(mc.sweep["weight"]) == [0.1, 0.25]
    # re-derive one row independently
    w = 0.25
    combined = (1 - w) * book + w * cand
    expected = (combined.mean() / combined.std(ddof=1)) * np.sqrt(252) - mc.base_sharpe
    got = float(mc.sweep.loc[mc.sweep["weight"] == 0.25, "delta_sharpe"].iloc[0])
    assert got == pytest.approx(float(expected))


def test_accepts_per_pod_dataframe_as_equal_weight_book() -> None:
    book, cand, redundant = _synthetic()
    pods = pd.DataFrame({"a": book, "b": redundant})
    mc = marginal_contribution(pods, cand)
    # equal-weight aggregate of the two pods is the base book
    agg = pods.mean(axis=1)
    base_sharpe = (agg.mean() / agg.std(ddof=1)) * np.sqrt(252)
    assert mc.base_sharpe == pytest.approx(float(base_sharpe))


def test_insufficient_overlap_is_degenerate() -> None:
    book = _series([0.01, 0.02, 0.03])
    cand = _series([0.01], start="2021-01-01")  # no common dates
    mc = marginal_contribution(book, cand)
    assert mc.n_obs == 0
    assert mc.marginal_sharpe == 0.0
    assert mc.sweep.empty


def test_report_renders_and_names_dominant_source() -> None:
    book, diversifier, _ = _synthetic()
    mc = marginal_contribution(book, diversifier, name="div_sleeve")
    md = marginal_contribution_report(mc)
    assert "div_sleeve" in md
    assert "分散化驱动" in md
    assert "| 10% |" in md


def test_report_handles_degenerate() -> None:
    book = _series([0.01, 0.02])
    cand = _series([0.01], start="2021-01-01")
    md = marginal_contribution_report(marginal_contribution(book, cand))
    assert "公共交易日不足" in md


def test_candidate_batch_preserves_names_and_split() -> None:
    book, diversifier, redundant = _synthetic()
    batch = candidate_marginal_contributions(
        book, {"div": diversifier, "red": redundant}, test_weights=(0.1,)
    )
    assert [m.candidate for m in batch] == ["div", "red"]
    by_name = {m.candidate: m for m in batch}
    assert by_name["div"].diversification_driven > by_name["div"].return_driven
    assert by_name["red"].correlation > 0.8
    assert list(by_name["div"].sweep["weight"]) == [0.1]


def test_summary_is_json_friendly() -> None:
    book, cand, _ = _synthetic()
    summary = marginal_contribution_summary(marginal_contribution(book, cand, name="x"))
    assert summary["candidate"] == "x"
    assert "return_driven" in summary and "diversification_driven" in summary
    assert isinstance(summary["sweep"], list)
    assert set(summary["sweep"][0]) >= {"weight", "combined_sharpe", "delta_sharpe"}
