"""Tests-as-spec for factor/beta neutralization (EPIC A5).

Citadel maximizes idiosyncratic risk and neutralizes broad factor exposure (beta hedged
via index/futures overlays). These helpers measure a stream's trailing factor beta and
hedge it out, causally.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.factor_risk import beta_hedge, rolling_beta


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def _full_beta(returns: pd.Series, factor: pd.Series) -> float:
    f = factor.reindex(returns.index)
    aligned = pd.concat([returns, f], axis=1).dropna()
    cov = aligned.cov().iloc[0, 1]
    var = aligned.iloc[:, 1].var()
    return float(cov / var)


def test_rolling_beta_recovers_a_known_loading() -> None:
    rng = np.random.default_rng(0)
    n = 1500
    factor = _series(rng.normal(0.0, 0.01, n))
    returns = 1.5 * factor + _series(rng.normal(0.0, 0.002, n))  # true beta 1.5
    beta = rolling_beta(returns, factor, window=252).dropna()
    assert abs(beta.mean() - 1.5) < 0.1  # trailing estimate centers on the true loading


def test_rolling_beta_is_causal() -> None:
    rng = np.random.default_rng(1)
    n = 800
    factor = _series(rng.normal(0.0, 0.01, n))
    returns = 1.2 * factor + _series(rng.normal(0.0, 0.003, n))
    full = rolling_beta(returns, factor, window=126)
    trunc = rolling_beta(returns.iloc[:500], factor.iloc[:500], window=126)
    shared = full.iloc[:500].dropna().index
    pd.testing.assert_series_equal(full.loc[shared], trunc.loc[shared])


def test_beta_hedge_neutralizes_factor_exposure() -> None:
    rng = np.random.default_rng(2)
    n = 1500
    factor = _series(rng.normal(0.0, 0.01, n))
    returns = 1.2 * factor + _series(rng.normal(0.0, 0.002, n))  # heavily factor-loaded
    hedged = beta_hedge(returns, factor, window=252).dropna()
    raw_beta = abs(_full_beta(returns, factor))
    residual_beta = abs(_full_beta(hedged, factor))
    assert raw_beta > 1.0  # the raw stream is very exposed
    assert residual_beta < 0.3  # the hedge knocks the net beta toward zero
    assert residual_beta < raw_beta * 0.5  # and clearly reduces it


def test_beta_hedge_barely_touches_an_independent_stream() -> None:
    rng = np.random.default_rng(3)
    n = 1200
    factor = _series(rng.normal(0.0, 0.01, n))
    indep = _series(rng.normal(0.0005, 0.01, n))  # independent of the factor
    hedged = beta_hedge(indep, factor, window=252).dropna()
    base = indep.loc[hedged.index]
    # an already-neutral stream is left essentially unchanged (beta ~ 0 -> subtract ~ 0)
    assert abs(hedged.std() - base.std()) < 0.1 * base.std()
