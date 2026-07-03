"""Spec for the risk-model-aware constrained optimizer (Citadel-PRD F1, final slice).

Turns an alpha (expected-return / score per name for one date) plus a fitted
:class:`quant.risk.FactorModel` into a target book that maximizes risk-adjusted alpha while
respecting neutrality + caps. The core is the analytic mean-variance direction ``inv(Sigma) @ alpha``
projected onto the factor/dollar-neutral subspace (exact equality constraints via Lagrange),
then scaled to a gross budget and clipped to a per-name cap. "Keep only idiosyncratic bets,
sized by the risk model."
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.risk import FactorModel, style_exposures
from quant.risk.optimize import optimize_portfolio


def _model(seed: int = 0, n_names: int = 40, n_dates: int = 900):
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2016-01-01", periods=n_dates, freq="B", tz="UTC")
    steps = rng.standard_normal((n_dates, n_names)) * 0.012
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=dates, columns=names)
    ex = style_exposures(close, standardize=True)
    fm = FactorModel.fit(close.pct_change(fill_method=None), ex)
    alpha = pd.Series(rng.standard_normal(n_names), index=names)
    return fm, ex, alpha, names


def test_unconstrained_is_sigma_inv_alpha_direction() -> None:
    fm, _, alpha, names = _model(seed=1)
    w = optimize_portfolio(alpha, fm, factor_neutral=False, dollar_neutral=False, gross=1.0)
    sigma = fm.covariance(names).to_numpy()
    expected = np.linalg.solve(sigma, alpha.reindex(names).to_numpy())
    # same direction (cosine ~ 1).
    a = w.reindex(names).to_numpy()
    cos = float(a @ expected / (np.linalg.norm(a) * np.linalg.norm(expected)))
    assert cos > 0.999


def test_factor_and_dollar_neutral() -> None:
    fm, ex, alpha, _ = _model(seed=2)
    w = optimize_portfolio(alpha, fm, factor_neutral=True, dollar_neutral=True, gross=1.0)
    when = w.index  # names
    for panel in ex.values():
        net = float((w * panel.iloc[-1].reindex(when).fillna(0.0)).sum())
        assert abs(net) < 1e-6
    assert abs(float(w.sum())) < 1e-6


def test_gross_budget_respected() -> None:
    fm, _, alpha, _ = _model(seed=3)
    w = optimize_portfolio(alpha, fm, gross=2.0)
    assert float(w.abs().sum()) == pytest.approx(2.0, rel=1e-9)


def test_position_cap_respected() -> None:
    fm, _, alpha, _ = _model(seed=4)
    w = optimize_portfolio(alpha, fm, gross=1.0, max_position=0.05)
    assert float(w.abs().max()) <= 0.05 + 1e-9


def test_iters_jointly_enforces_caps_and_neutrality() -> None:
    fm, ex, alpha, _ = _model(seed=41)
    cap = 0.03  # small enough to bind after the neutral projection is scaled to gross=1

    def worst_factor_exposure(w: pd.Series) -> float:
        last = w.index
        return max(
            abs(float((w * panel.iloc[-1].reindex(last).fillna(0.0)).sum()))
            for panel in ex.values()
        )

    once = optimize_portfolio(alpha, fm, gross=1.0, max_position=cap, iters=0)
    pocs = optimize_portfolio(alpha, fm, gross=1.0, max_position=cap, iters=200)

    # both respect the cap ...
    assert float(once.abs().max()) <= cap + 1e-9
    assert float(pocs.abs().max()) <= cap + 1e-9
    # ... but a single clip breaks neutrality, while POCS restores it to tolerance.
    assert worst_factor_exposure(once) > 1e-3  # the documented gap
    assert worst_factor_exposure(pocs) < 1e-3
    assert abs(float(pocs.sum())) < 1e-3  # dollar-neutral too


def test_tilts_toward_boosted_alpha() -> None:
    fm, _, alpha, names = _model(seed=5)
    base = optimize_portfolio(alpha, fm, factor_neutral=False, dollar_neutral=False, gross=1.0)
    boosted = alpha.copy()
    boosted[names[0]] += 5.0  # make one name far more attractive
    tilted = optimize_portfolio(boosted, fm, factor_neutral=False, dollar_neutral=False, gross=1.0)
    assert tilted[names[0]] > base[names[0]]


def test_missing_alpha_names_get_zero_weight() -> None:
    fm, _, alpha, names = _model(seed=6)
    alpha = alpha.copy()
    alpha[names[0]] = np.nan
    w = optimize_portfolio(alpha, fm, gross=1.0)
    assert w[names[0]] == 0.0
    assert np.isfinite(w.to_numpy()).all()


def test_empty_alpha_returns_flat_book() -> None:
    fm, _, alpha, _ = _model(seed=7)
    w = optimize_portfolio(alpha * np.nan, fm, gross=1.0)
    assert float(w.abs().sum()) == pytest.approx(0.0, abs=1e-12)
