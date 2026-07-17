"""Tests-as-spec for the risk-contribution decomposition (which positions drive book risk)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import risk_contributions, risk_parity


def _cov(corr: np.ndarray, vols: list[float], names: list[str]) -> pd.DataFrame:
    d = np.diag(vols)
    return pd.DataFrame(d @ corr @ d, index=names, columns=names)


def test_contributions_sum_to_one() -> None:
    names = list("abc")
    cov = _cov(np.eye(3) * 0.5 + np.full((3, 3), 0.5), [0.1, 0.15, 0.2], names)
    w = pd.Series([0.5, 0.3, 0.2], index=names)
    rc = risk_contributions(w, cov)
    assert abs(rc.sum() - 1.0) < 1e-9


def test_risk_parity_portfolio_has_equal_contributions() -> None:
    # the defining property: feeding risk_parity weights back in yields ~equal contributions
    names = list("abcd")
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, (4, 4))
    cov = pd.DataFrame(a @ a.T + np.eye(4), index=names, columns=names)
    w = risk_parity(cov)
    rc = risk_contributions(w, cov)
    assert np.allclose(rc.to_numpy(), 0.25, atol=1e-6)  # equal risk contribution by construction


def test_higher_vol_position_contributes_more() -> None:
    names = ["calm", "wild"]
    cov = _cov(np.eye(2), [0.05, 0.20], names)  # equal weight, but wild has 4x vol
    rc = risk_contributions(pd.Series([0.5, 0.5], index=names), cov)
    assert rc["wild"] > rc["calm"]


def test_single_asset_contributes_everything() -> None:
    cov = pd.DataFrame([[0.04]], index=["a"], columns=["a"])
    rc = risk_contributions(pd.Series([1.0], index=["a"]), cov)
    assert abs(rc["a"] - 1.0) < 1e-9


def test_degenerate_zero_variance_book_is_zero_not_a_crash() -> None:
    cov = pd.DataFrame(np.zeros((2, 2)), index=["a", "b"], columns=["a", "b"])
    rc = risk_contributions(pd.Series([0.5, 0.5], index=["a", "b"]), cov)
    assert (rc == 0.0).all()
