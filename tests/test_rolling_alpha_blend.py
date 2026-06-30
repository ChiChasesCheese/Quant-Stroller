"""Tests-as-spec for the deployable (causal) rolling bounded-regression alpha blend."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import rolling_alpha_blend


def _alpha(mu: float, sigma: float, n: int = 1500, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2013-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_rolling_blend_of_real_alphas_has_positive_sharpe() -> None:
    alphas = {f"a{i}": _alpha(0.0012, 0.01, seed=i) for i in range(3)}
    blend = rolling_alpha_blend(alphas, window=252, rebalance=21)
    active = blend.iloc[252:]  # past the warmup
    sharpe = active.mean() / active.std() * np.sqrt(252)
    assert sharpe > 0.5  # the blended positive-edge alphas earn


def test_rolling_blend_warmup_is_flat() -> None:
    alphas = {"a": _alpha(0.001, 0.01, seed=1), "b": _alpha(0.001, 0.01, seed=2)}
    blend = rolling_alpha_blend(alphas, window=126, rebalance=21)
    assert (blend.iloc[:126] == 0.0).all()  # no weights estimated yet -> flat


def test_rolling_blend_is_causal() -> None:
    alphas = {"a": _alpha(0.001, 0.01, n=900, seed=1), "b": _alpha(0.001, 0.012, n=900, seed=2)}
    full = rolling_alpha_blend(alphas, window=126, rebalance=21)
    trunc_alphas = {k: v.iloc[:600] for k, v in alphas.items()}
    trunc = rolling_alpha_blend(trunc_alphas, window=126, rebalance=21)
    shared = full.iloc[:600].index
    pd.testing.assert_series_equal(full.loc[shared], trunc.loc[shared])


def test_rolling_blend_single_alpha_recovers_the_alpha() -> None:
    # a robustly-positive alpha (its trailing mean never flips negative), so long_only never
    # drops it -> it holds weight 1 and the blend equals the alpha itself, post-warmup
    a = _alpha(0.003, 0.004, seed=1)
    blend = rolling_alpha_blend({"a": a}, window=126, rebalance=21)
    pd.testing.assert_series_equal(blend.iloc[126:], a.iloc[126:], check_names=False)


def test_rolling_blend_drops_a_losing_alpha_under_long_only() -> None:
    # long_only must not short a losing alpha: it sits flat in the (vast majority of) windows
    # whose trailing mean is negative, and when held its weight is non-negative (never -alpha)
    losing = _alpha(-0.0015, 0.01, seed=5)  # negative drift throughout
    blend = rolling_alpha_blend({"only": losing}, window=126, rebalance=21).iloc[126:]
    active = losing.iloc[126:]
    assert (blend == 0.0).mean() > 0.7  # dropped in most windows
    # held only as a non-negative multiple of the alpha (weight in {0, 1}) -> never shorted
    ratio = blend[blend != 0.0] / active[blend != 0.0]
    assert (ratio > 0).all()
