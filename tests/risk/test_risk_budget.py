"""Tests-as-spec for risk budgeting (Roncalli) — the general case of risk parity.

risk_parity gives *equal* risk contributions; risk_budget targets an *arbitrary* contribution
vector b, so RC_i is proportional to b_i. The same Spinu cyclical descent, with the budget term
b_i in place of the constant. Equal budget reproduces risk_parity; a doubled budget doubles a
name's share of portfolio risk.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import risk_budget, risk_contributions, risk_parity


def _cov() -> pd.DataFrame:
    names = list("abcd")
    rng = np.random.default_rng(0)
    a = rng.normal(size=(4, 4))
    return pd.DataFrame(a @ a.T + np.eye(4), index=names, columns=names)


def test_risk_contributions_are_proportional_to_the_budget() -> None:
    cov = _cov()
    budget = pd.Series([0.4, 0.3, 0.2, 0.1], index=cov.columns)
    w = risk_budget(cov, budget)
    rc = risk_contributions(w, cov)
    ratio = rc.to_numpy() / (budget / budget.sum()).to_numpy()
    assert np.allclose(ratio, ratio.mean(), rtol=1e-4)  # RC_i / b_i constant across i


def test_equal_budget_reproduces_risk_parity() -> None:
    cov = _cov()
    equal = pd.Series(1.0, index=cov.columns)
    assert np.allclose(risk_budget(cov, equal).to_numpy(), risk_parity(cov).to_numpy(), atol=1e-8)


def test_doubling_a_budget_doubles_its_risk_share() -> None:
    cov = _cov()
    base = risk_contributions(risk_budget(cov, pd.Series(1.0, index=cov.columns)), cov)
    tilted_budget = pd.Series([2.0, 1.0, 1.0, 1.0], index=cov.columns)
    tilted = risk_contributions(risk_budget(cov, tilted_budget), cov)
    assert tilted["a"] > base["a"]
    assert abs(tilted["a"] / tilted["b"] - 2.0) < 1e-3  # 'a' carries ~2x the risk of 'b'


def test_weights_are_positive_and_sum_to_one() -> None:
    cov = _cov()
    w = risk_budget(cov, pd.Series([0.5, 0.2, 0.2, 0.1], index=cov.columns))
    assert abs(w.sum() - 1.0) < 1e-9
    assert (w > 0).all()


def test_budget_normalization_is_scale_invariant() -> None:
    cov = _cov()
    b = pd.Series([4.0, 3.0, 2.0, 1.0], index=cov.columns)
    assert np.allclose(risk_budget(cov, b).to_numpy(), risk_budget(cov, b * 10.0).to_numpy())


def test_nan_names_are_dropped() -> None:
    names = list("abc")
    cov = pd.DataFrame(np.eye(3), index=names, columns=names)
    cov.loc["c", :] = np.nan
    cov.loc[:, "c"] = np.nan
    w = risk_budget(cov, pd.Series(1.0, index=names))
    assert w["c"] == 0.0
    assert abs(w.sum() - 1.0) < 1e-9
