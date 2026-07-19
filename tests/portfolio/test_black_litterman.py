"""Tests-as-spec for Black-Litterman — blend a market-equilibrium prior with active views.

The canonical Bayesian return model (Black-Litterman 1992): start from the returns the market
is implicitly forecasting (reverse-optimize the cap-weighted book), then tilt toward your views
in proportion to their confidence. Posterior expected returns then feed mean_variance / kelly.
Verified against the closed form's limiting behaviour (no views -> prior; certain view -> the
view holds exactly).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.black_litterman import (
    black_litterman,
    implied_equilibrium_returns,
)
from quant.portfolio.construction import mean_variance


def _cov() -> pd.DataFrame:
    names = list("abcd")
    rng = np.random.default_rng(0)
    a = rng.normal(size=(4, 4))
    return pd.DataFrame(a @ a.T / 10 + np.eye(4) * 0.04, index=names, columns=names)


def test_implied_returns_reverse_then_forward_recovers_market_weights() -> None:
    cov = _cov()
    w_mkt = pd.Series([0.4, 0.3, 0.2, 0.1], index=cov.columns)
    delta = 2.5
    pi = implied_equilibrium_returns(cov, w_mkt, risk_aversion=delta)
    # forward mean-variance on the implied returns recovers the market book (up to gross norm)
    w = mean_variance(pi, cov, gross=float(w_mkt.abs().sum()))
    assert np.allclose(w.reindex(cov.columns).to_numpy(), w_mkt.to_numpy(), atol=1e-9)


def test_no_views_returns_the_prior() -> None:
    cov = _cov()
    pi = pd.Series([0.05, 0.04, 0.03, 0.02], index=cov.columns)
    empty_p = pd.DataFrame(columns=cov.columns)
    empty_q = pd.Series(dtype=float)
    res = black_litterman(pi, cov, empty_p, empty_q)
    assert np.allclose(res.posterior_mean.reindex(cov.columns).to_numpy(), pi.to_numpy(), atol=1e-9)


def test_a_certain_view_holds_exactly() -> None:
    cov = _cov()
    pi = pd.Series([0.05, 0.04, 0.03, 0.02], index=cov.columns)
    # absolute view: asset 'a' will return 0.20; near-zero omega == near-certainty
    p = pd.DataFrame([[1.0, 0.0, 0.0, 0.0]], columns=cov.columns)
    q = pd.Series([0.20])
    omega = pd.DataFrame([[1e-12]])
    res = black_litterman(pi, cov, p, q, omega=omega)
    assert abs(res.posterior_mean["a"] - 0.20) < 1e-4  # P mu_BL == Q for a certain view


def test_a_view_tilts_the_posterior_between_prior_and_view() -> None:
    cov = _cov()
    pi = pd.Series([0.05, 0.04, 0.03, 0.02], index=cov.columns)
    p = pd.DataFrame([[1.0, 0.0, 0.0, 0.0]], columns=cov.columns)
    q = pd.Series([0.20])  # bullish view on 'a', above its prior 0.05
    res = black_litterman(pi, cov, p, q)  # default (moderate) confidence
    assert pi["a"] < res.posterior_mean["a"] < q[0]  # posterior sits between prior and view


def test_relative_view_raises_one_leg_over_the_other() -> None:
    cov = _cov()
    pi = pd.Series([0.04, 0.04, 0.04, 0.04], index=cov.columns)  # flat prior
    p = pd.DataFrame([[1.0, -1.0, 0.0, 0.0]], columns=cov.columns)  # a outperforms b by...
    q = pd.Series([0.03])
    res = black_litterman(pi, cov, p, q)
    assert res.posterior_mean["a"] > res.posterior_mean["b"]  # the spread view tilts a over b


def test_posterior_covariance_is_symmetric_psd() -> None:
    cov = _cov()
    pi = pd.Series([0.05, 0.04, 0.03, 0.02], index=cov.columns)
    p = pd.DataFrame([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, -1.0, 0.0]], columns=cov.columns)
    q = pd.Series([0.20, 0.01])
    res = black_litterman(pi, cov, p, q)
    m = res.posterior_cov.to_numpy()
    assert np.allclose(m, m.T)
    assert np.linalg.eigvalsh(m).min() > -1e-12
