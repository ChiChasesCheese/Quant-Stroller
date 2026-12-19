"""Spec for ERC (equal-risk-contribution) pod weights (BACKLOG framework high-priority #3a).

Rolling-Sharpe weights chase recent performance; ERC is the risk-parity alternative — size
each pod so its CONTRIBUTION to book risk (RC_i = w_i · (Σw)_i) is equal. Robust to expected-
return estimation error, and the natural chassis for a cross-asset risk-parity sleeve.

Known analytic anchors used below:
* uncorrelated pods → ERC = inverse-vol weights (RC_i = w_i²sigma_i² equal ⇒ w ∝ 1/sigma);
* symmetric case (equal vols, equal pairwise corr) → equal weights;
* general PD covariance → all risk contributions equal (the defining property).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.allocation import allocate, erc_from_cov, erc_weights


def test_uncorrelated_erc_is_inverse_vol() -> None:
    cov = pd.DataFrame(np.diag([0.01, 0.04]), index=["a", "b"], columns=["a", "b"])  # vol 1:2
    w = erc_from_cov(cov)
    assert w["a"] == pytest.approx(2.0 / 3.0, rel=1e-4)
    assert w["b"] == pytest.approx(1.0 / 3.0, rel=1e-4)
    assert float(w.sum()) == pytest.approx(1.0)


def test_erc_from_cov_falls_back_to_equal_weight_on_non_positive_diagonal() -> None:
    # a zero-variance pod makes the quadratic step undefined → equal-weight fallback
    cov = pd.DataFrame([[0.0, 0.0], [0.0, 0.04]], index=["flat", "live"], columns=["flat", "live"])
    w = erc_from_cov(cov)
    assert np.allclose(w.to_numpy(), [0.5, 0.5])
    assert float(w.sum()) == pytest.approx(1.0)


def test_symmetric_case_is_equal_weight() -> None:
    n = 4
    corr = np.full((n, n), 0.5)
    np.fill_diagonal(corr, 1.0)
    cov = pd.DataFrame(corr * 0.02**2, index=list("abcd"), columns=list("abcd"))
    w = erc_from_cov(cov)
    assert np.allclose(w.to_numpy(), 0.25, atol=1e-6)


def test_risk_contributions_are_equal_on_general_cov() -> None:
    rng = np.random.default_rng(0)
    a = rng.standard_normal((6, 4))
    cov_m = a.T @ a / 6 + np.eye(4) * 1e-4  # random PD
    cov = pd.DataFrame(cov_m, index=list("wxyz"), columns=list("wxyz"))
    w = erc_from_cov(cov)
    rc = w.to_numpy() * (cov_m @ w.to_numpy())
    assert np.allclose(rc, rc.mean(), rtol=1e-3)  # the defining ERC property
    assert (w > 0).all()


def test_erc_weights_panel_is_causal_and_normalized() -> None:
    rng = np.random.default_rng(1)
    idx = pd.date_range("2020-01-01", periods=300, freq="B", tz="UTC")
    panel = pd.DataFrame(
        rng.standard_normal((300, 3)) * [0.005, 0.01, 0.02], index=idx, columns=["lo", "mid", "hi"]
    )
    w = erc_weights(panel, window=60)
    # warmup rows are NaN; afterwards rows sum to 1 and low-vol pod gets the most capital.
    valid = w.dropna()
    assert len(valid) > 0
    assert np.allclose(valid.sum(axis=1).to_numpy(), 1.0)
    assert (valid["lo"] > valid["hi"]).all()
    # causal: truncating the future never changes the shared early rows.
    w_cut = erc_weights(panel.iloc[:-50], window=60)
    pd.testing.assert_frame_equal(w_cut, w.iloc[: len(w_cut)], check_names=False)


def test_allocate_accepts_erc_scheme() -> None:
    rng = np.random.default_rng(2)
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    pods = pd.DataFrame(
        rng.standard_normal((400, 3)) * [0.004, 0.008, 0.012] + 0.0002,
        index=idx,
        columns=["p1", "p2", "p3"],
    )
    res = allocate(pods, window=60, scheme="erc")
    assert len(res.firm_return.dropna()) > 0
    live = res.weights.dropna(how="all")
    assert (live.sum(axis=1) <= 1.0 + 1e-9).all()  # gross cap holds
    with pytest.raises(ValueError):
        allocate(pods, window=60, scheme="nope")
