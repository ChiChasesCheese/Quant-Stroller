"""End-to-end composition test for the *newest* pieces (the modules added since the first
integration proof): orthogonalize -> grinold_forecast -> factor_model_covariance -> every
optimizer/diagnostic that consumes a covariance -> turnover/cost_drag -> CPCV split+reconstruct
-> alpha decay. The point is to prove they interoperate — especially that the structured
factor-model covariance is accepted everywhere a covariance is, and that grinold_forecast feeds
the sizers — and to surface contract mismatches the unit tests don't reach.

Deterministic, network-free; runs in the normal suite.

**2026-08 (qs-6yyk.12):** ``orthogonalize`` moved ``quant.alpha.orthogonalize`` ->
``research/orthogonalize.py`` — it had no remaining ``src`` consumer once the last REJECTed pod
factor that used it (``earnings_preannouncement_v2``) moved out too. The composition this file
proves is unchanged; only the import path is.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.alpha.breadth import information_coefficient
from quant.alpha.decay import half_life
from quant.alpha.forecast import grinold_forecast
from quant.backtest.turnover import cost_drag, portfolio_turnover
from quant.experiment.splits import (
    combinatorial_purged_split,
    n_backtest_paths,
    reconstruct_cpcv_paths,
)
from quant.portfolio.black_litterman import black_litterman, implied_equilibrium_returns
from quant.portfolio.construction import (
    diversification_ratio,
    effective_number_of_bets,
    hierarchical_risk_parity,
    maximum_diversification,
    mean_variance,
    minimum_variance,
    risk_budget,
    risk_contributions,
    risk_parity,
)
from quant.portfolio.covariance import factor_model_covariance, portfolio_vol
from quant.portfolio.kelly import kelly_weights
from research.orthogonalize import symmetric_orthogonalize


def _factor_world() -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(7)
    t, n, k = 1500, 6, 2
    idx = pd.date_range("2016-01-01", periods=t, freq="B")
    names = [f"s{i}" for i in range(n)]
    fac = pd.DataFrame(rng.normal(0, 0.02, (t, k)), index=idx, columns=["f0", "f1"])
    loadings = rng.normal(0, 1, (n, k))
    eps = rng.normal(0, 0.01, (t, n))
    rets = pd.DataFrame(fac.to_numpy() @ loadings.T + eps, index=idx, columns=names)
    return rets, fac, loadings


def test_structured_covariance_feeds_the_entire_portfolio_stack() -> None:
    rets, fac, _ = _factor_world()
    cov = factor_model_covariance(rets, fac)
    names = list(rets.columns)

    # the structured covariance must be accepted by every consumer of a covariance
    mu = rets.mean()
    kw = kelly_weights(mu, cov)
    mv = mean_variance(mu, cov)
    rp = risk_parity(cov)
    hrp = hierarchical_risk_parity(cov)
    assert np.isfinite(kw.to_numpy()).all()
    assert np.isfinite(mv.to_numpy()).all()
    assert abs(rp.sum() - 1.0) < 1e-9 and abs(hrp.sum() - 1.0) < 1e-9

    # diagnostics consume it too
    rc = risk_contributions(rp, cov)
    assert abs(rc.sum() - 1.0) < 1e-9
    assert 1.0 < effective_number_of_bets(rp, cov) <= len(names) + 1e-6
    assert diversification_ratio(rp, cov) > 1.0
    assert portfolio_vol(rp, cov) > 0.0


def test_grinold_forecast_feeds_the_sizers() -> None:
    rets, _, _ = _factor_world()
    # a cross-sectional score that genuinely predicts the next bar's return
    scores = rets.shift(1).dropna()
    fwd = rets.loc[scores.index]
    ic = information_coefficient(scores, fwd)
    vol = rets.std()
    alpha = grinold_forecast(scores, ic=ic if np.isfinite(ic) else 0.05, vol=vol)
    assert alpha.shape == scores.shape
    # the last forecast row sizes cleanly through Kelly on the structured covariance
    cov = factor_model_covariance(rets, _factor_world()[1])
    w = kelly_weights(alpha.iloc[-1], cov)
    assert np.isfinite(w.to_numpy()).all()


def test_orthogonalize_decay_turnover_and_cpcv_paths_compose() -> None:
    rets, fac, _ = _factor_world()

    # orthogonalize a few signal columns -> identity covariance
    ortho = symmetric_orthogonalize(rets.iloc[:, :3])
    assert np.allclose(np.cov(ortho.to_numpy().T, ddof=0), np.eye(3), atol=1e-8)

    # alpha decay on a persistent factor (AR(1)-ish) returns a finite, positive half-life or inf
    hl = half_life(fac["f0"].cumsum())  # a trending series -> long/inf half-life
    assert hl > 0.0

    # a simple weight panel -> turnover + cost drag are sane and consistent
    weights = rets.rank(axis=1, pct=True).sub(0.5)  # cross-sectional long/short, rebalanced daily
    to = portfolio_turnover(weights)
    drag = cost_drag(weights, cost_bps=5.0, periods_per_year=252)
    assert to > 0.0
    assert abs(drag - 2.0 * to * (5.0 / 1e4) * 252) < 1e-9

    # CPCV: split the return index and reconstruct the C(N-1,k-1) full-timeline paths
    splits = combinatorial_purged_split(rets.index, n_groups=6, n_test_groups=2, embargo=5)
    oos = [pd.Series(float(i), index=s.test) for i, s in enumerate(splits)]
    paths = reconstruct_cpcv_paths(rets.index, splits, oos)
    assert len(paths) == n_backtest_paths(6, 2) == math.comb(5, 1)
    for p in paths:
        assert list(p.index) == list(rets.index)


def test_newest_constructors_compose_with_the_structured_covariance() -> None:
    rets, fac, _ = _factor_world()
    cov = factor_model_covariance(rets, fac)
    names = list(rets.columns)

    # the forecast-free frontier constructors all consume the structured covariance
    gmv = minimum_variance(cov)
    mdp = maximum_diversification(cov)
    rb = risk_budget(cov, pd.Series([0.4, 0.2, 0.15, 0.1, 0.1, 0.05], index=names))
    for w in (gmv, mdp, rb):
        assert np.isfinite(w.to_numpy()).all()
        assert abs(w.sum() - 1.0) < 1e-9
    # global min-variance really is the lowest-variance fully-invested book here
    eq = pd.Series(1.0 / len(names), index=names)
    assert portfolio_vol(gmv, cov) <= portfolio_vol(eq, cov) + 1e-12
    # a risk-budgeted book reproduces its target shares — s0 (0.4) carries the most risk
    rc = risk_contributions(rb, cov)
    assert rc.idxmax() == "s0"


def test_black_litterman_posterior_feeds_the_optimizers() -> None:
    rets, fac, _ = _factor_world()
    cov = factor_model_covariance(rets, fac)
    names = list(rets.columns)

    # market-implied prior from a cap-weighted book, then a bullish view on 's0'
    w_mkt = pd.Series(1.0 / len(names), index=names)
    pi = implied_equilibrium_returns(cov, w_mkt)
    views = pd.DataFrame([[1.0, 0.0, 0.0, 0.0, 0.0, 0.0]], columns=names)
    q = pd.Series([float(pi["s0"]) + 0.05])  # above the prior
    res = black_litterman(pi, cov, views, q)
    assert pi["s0"] < res.posterior_mean["s0"]  # the view tilts the posterior up

    # the posterior expected returns size cleanly through the optimizers
    mv = mean_variance(res.posterior_mean, cov)
    kw = kelly_weights(res.posterior_mean, cov)
    assert np.isfinite(mv.to_numpy()).all() and np.isfinite(kw.to_numpy()).all()
    # the bullish view raises s0's mean-variance weight vs the no-view prior book
    assert mean_variance(res.posterior_mean, cov)["s0"] > mean_variance(pi, cov)["s0"]
