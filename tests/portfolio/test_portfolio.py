from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import (
    mean_variance,
    risk_parity,
    turnover_blend,
    vol_target,
)
from quant.portfolio.covariance import ledoit_wolf_cov, portfolio_vol, sample_cov


def _returns(n: int = 252, cols: int = 4, vol: float = 0.01, seed: int = 0) -> pd.DataFrame:
    """Synthetic daily-return panel: independent gaussian names, deterministic seed."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    data = rng.normal(0.0, vol, (n, cols))
    return pd.DataFrame(data, index=idx, columns=[f"S{i}" for i in range(cols)])


def _const_corr_returns(
    n: int, cols: int, rho: float, vol: float = 0.01, seed: int = 0
) -> pd.DataFrame:
    """Panel where every pair has true correlation `rho` (one-factor model)."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    f = rng.normal(0.0, 1.0, (n, 1))
    eps = rng.normal(0.0, 1.0, (n, cols))
    z = np.sqrt(rho) * f + np.sqrt(1.0 - rho) * eps
    return pd.DataFrame(z * vol, index=idx, columns=[f"S{i}" for i in range(cols)])


def _block_corr_returns(n: int, vol: float = 0.01, seed: int = 0) -> pd.DataFrame:
    """6 names in 2 blocks of 3: strong intra-block, ~0 cross-block correlation.

    The true correlation structure is heterogeneous, so a constant-correlation target is
    misspecified and Ledoit-Wolf lands on an interior shrinkage intensity 0 < δ < 1.
    """
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    g_a = rng.normal(0.0, 1.0, (n, 1))
    g_b = rng.normal(0.0, 1.0, (n, 1))
    eps = rng.normal(0.0, 1.0, (n, 6))
    load_a = np.array([0.8, 0.8, 0.8, 0.0, 0.0, 0.0])
    load_b = np.array([0.0, 0.0, 0.0, 0.8, 0.8, 0.8])
    z = load_a * g_a + load_b * g_b + np.sqrt(1.0 - 0.64) * eps
    return pd.DataFrame(z * vol, index=idx, columns=[f"S{i}" for i in range(6)])


def _offdiag_corr_std(cov: pd.DataFrame) -> float:
    c = cov.to_numpy(dtype=float)
    d = np.sqrt(np.diag(c))
    corr = c / np.outer(d, d)
    n = c.shape[0]
    off = corr[~np.eye(n, dtype=bool)]
    return float(off.std())


def test_ledoit_wolf_symmetric_and_psd() -> None:
    r = _const_corr_returns(n=120, cols=6, rho=0.4, seed=1)
    cov = ledoit_wolf_cov(r)
    assert list(cov.index) == list(r.columns)
    assert np.allclose(cov.values, cov.values.T)  # symmetric
    eig = np.linalg.eigvalsh(cov.to_numpy(dtype=float))
    assert eig.min() >= -1e-12  # positive semidefinite


def test_ledoit_wolf_shrinks_offdiagonals_toward_target() -> None:
    # heterogeneous (block) correlations => interior shrinkage 0 < delta < 1
    r = _block_corr_returns(n=60, seed=2)
    s = sample_cov(r)
    lw = ledoit_wolf_cov(r)
    # variances (diagonal) are preserved by the constant-correlation target
    assert np.allclose(np.diag(lw.to_numpy()), np.diag(s.to_numpy()), rtol=0.02)
    # off-diagonal correlations are pulled IN toward the average correlation -> less dispersed
    assert _offdiag_corr_std(lw) < _offdiag_corr_std(s)
    sc = s.to_numpy(dtype=float)
    lc = lw.to_numpy(dtype=float)
    d = np.sqrt(np.diag(sc))
    sample_corr = sc / np.outer(d, d)
    lw_corr = lc / np.outer(d, d)
    off = ~np.eye(sc.shape[0], dtype=bool)
    # interior blend: shrunk correlations are NOT all collapsed onto the target value
    assert lw_corr[off].std() > 1e-6
    # ...yet each one moved strictly toward the average correlation (between sample and rbar)
    rbar = sample_corr[off].mean()
    lo = np.minimum(sample_corr[off], rbar)
    hi = np.maximum(sample_corr[off], rbar)
    assert np.all(lw_corr[off] >= lo - 1e-9)
    assert np.all(lw_corr[off] <= hi + 1e-9)
    # each pair is pulled toward rbar relative to the sample (never further away)
    assert np.all(np.abs(lw_corr[off] - rbar) <= np.abs(sample_corr[off] - rbar) + 1e-9)


def test_ledoit_wolf_more_shrinkage_when_noisier() -> None:
    # same world; fewer observations => noisier sample => more shrinkage toward target
    noisy = _block_corr_returns(n=60, seed=3)
    calm = _block_corr_returns(n=2000, seed=3)
    ratio_noisy = _offdiag_corr_std(ledoit_wolf_cov(noisy)) / _offdiag_corr_std(sample_cov(noisy))
    ratio_calm = _offdiag_corr_std(ledoit_wolf_cov(calm)) / _offdiag_corr_std(sample_cov(calm))
    # smaller ratio = correlations pulled in harder
    assert ratio_noisy < ratio_calm


def test_ledoit_wolf_handles_missing_observations() -> None:
    r = _const_corr_returns(n=120, cols=6, rho=0.4, seed=4)
    r.iloc[10:15, 2] = np.nan  # a name missing on a few days
    cov = ledoit_wolf_cov(r)
    assert not np.isnan(cov.to_numpy()).any()
    eig = np.linalg.eigvalsh(cov.to_numpy(dtype=float))
    assert eig.min() >= -1e-12


def _turnover(w: pd.DataFrame) -> float:
    return float(w.diff().abs().sum(axis=1).sum())


def _flipping_target(n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rows = [[1.0, 0.0] if i % 2 == 0 else [0.0, 1.0] for i in range(n)]
    return pd.DataFrame(rows, index=idx, columns=["A", "B"])


def test_turnover_blend_lam_zero_is_identity() -> None:
    target = _flipping_target()
    out = turnover_blend(target, lam=0.0)
    assert np.allclose(out.values, target.values)


def test_turnover_blend_high_lam_cuts_turnover() -> None:
    target = _flipping_target()
    raw = turnover_blend(target, lam=0.0)  # == target
    sticky = turnover_blend(target, lam=0.9)
    assert _turnover(sticky) < _turnover(raw)  # blending toward held book cuts trading
    assert _turnover(sticky) < 0.25 * _turnover(raw)  # and cuts it a lot


def test_turnover_blend_recursion_hand_value() -> None:
    idx = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    target = pd.DataFrame([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]], index=idx, columns=["A", "B"])
    out = turnover_blend(target, lam=0.5)
    # w0 = t0 = [1,0]
    # w1 = 0.5*w0 + 0.5*t1 = [0.5, 0.5]
    # w2 = 0.5*w1 + 0.5*t2 = [0.75, 0.25]
    assert np.allclose(out.iloc[0].values, [1.0, 0.0])
    assert np.allclose(out.iloc[1].values, [0.5, 0.5])
    assert np.allclose(out.iloc[2].values, [0.75, 0.25])


def test_turnover_blend_handles_nan_as_zero() -> None:
    idx = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    target = pd.DataFrame([[np.nan, 1.0], [0.5, 0.5], [1.0, 0.0]], index=idx, columns=["A", "B"])
    out = turnover_blend(target, lam=0.5)
    assert not np.isnan(out.to_numpy()).any()
    assert np.allclose(out.iloc[0].values, [0.0, 1.0])  # missing name held flat


def test_vol_target_scales_down_in_high_vol_regime() -> None:
    # one asset, constant unit weight; calm regime then turbulent regime
    n = 300
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    daily = np.empty(n)
    daily[:150] = rng.normal(0.0, 0.005, 150)  # calm
    daily[150:] = rng.normal(0.0, 0.03, 150)  # turbulent
    returns = pd.DataFrame({"A": daily}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["A"])
    scaled = vol_target(weights, returns, target_vol=0.1, window=63)
    calm = scaled["A"].iloc[120]  # inside calm regime, past the window
    rough = scaled["A"].iloc[280]  # deep inside turbulent regime
    assert rough < calm  # turbulence => smaller position
    assert calm > 1.0  # calm vol below target => lever up


def test_vol_target_achieves_target_on_constant_vol() -> None:
    n = 600
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(8)
    returns = pd.DataFrame({"A": rng.normal(0.0, 0.02, n)}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["A"])
    scaled = vol_target(weights, returns, target_vol=0.1, window=63)
    port = (scaled.shift(1) * returns).sum(axis=1).dropna()
    realized_ann = port.std() * np.sqrt(252)
    assert 0.08 < realized_ann < 0.12  # vol-targeted portfolio lands near 10%


def test_vol_target_is_causal() -> None:
    n = 250
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(9)
    base = pd.DataFrame({"A": rng.normal(0.0, 0.01, n)}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["A"])
    bumped = base.copy()
    k = 180
    bumped.iloc[k, 0] *= 50.0  # a huge shock on exactly one day

    s_base = vol_target(weights, base, window=63)
    s_bump = vol_target(weights, bumped, window=63)
    # the weight ON the shock day cannot know that day's return -> unchanged
    assert np.isclose(s_base["A"].iloc[k], s_bump["A"].iloc[k])
    # but the NEXT day's weight sees it -> changed (scaled down)
    assert not np.isclose(s_base["A"].iloc[k + 1], s_bump["A"].iloc[k + 1])
    assert s_bump["A"].iloc[k + 1] < s_base["A"].iloc[k + 1]


def test_risk_parity_equal_vol_uncorrelated_is_equal_weight() -> None:
    cov = pd.DataFrame(
        np.diag([0.04, 0.04, 0.04]),
        index=["A", "B", "C"],
        columns=["A", "B", "C"],
    )
    w = risk_parity(cov)
    assert np.allclose(w.values, 1.0 / 3.0)
    assert np.isclose(w.sum(), 1.0)


def test_risk_parity_higher_vol_gets_less_weight() -> None:
    cov = pd.DataFrame(
        np.diag([0.01, 0.04]),  # vols 0.1 and 0.2
        index=["A", "B"],
        columns=["A", "B"],
    )
    w = risk_parity(cov)
    assert w["A"] > w["B"]  # the calmer name carries more weight
    # uncorrelated => inverse-vol: w ∝ [1/0.1, 1/0.2] = [2/3, 1/3]
    assert np.allclose(w.values, [2.0 / 3.0, 1.0 / 3.0])


def test_risk_parity_equalizes_risk_contributions_under_correlation() -> None:
    vols = np.array([0.1, 0.2, 0.3])
    corr = np.array([[1.0, 0.3, 0.2], [0.3, 1.0, 0.5], [0.2, 0.5, 1.0]])
    sigma = np.outer(vols, vols) * corr
    cov = pd.DataFrame(sigma, index=["A", "B", "C"], columns=["A", "B", "C"])
    w = risk_parity(cov)
    assert (w > 0).all()
    assert np.isclose(w.sum(), 1.0)
    # the defining property: each asset contributes equal risk w_i * (Σw)_i
    rc = w.to_numpy() * (sigma @ w.to_numpy())
    assert np.allclose(rc, rc.mean(), rtol=1e-3)


def test_risk_parity_drops_missing_names() -> None:
    cov = pd.DataFrame(
        np.diag([0.04, 0.04, 0.04]),
        index=["A", "B", "C"],
        columns=["A", "B", "C"],
    )
    cov.loc["B", :] = np.nan
    cov.loc[:, "B"] = np.nan
    w = risk_parity(cov)
    assert w["B"] == 0.0
    assert np.isclose(w["A"] + w["C"], 1.0)


def test_mean_variance_two_asset_diagonal_closed_form() -> None:
    mu = pd.Series({"A": 0.10, "B": 0.05})
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.01]], index=["A", "B"], columns=["A", "B"])
    # raw = inv(cov) @ mu = [0.10/0.04, 0.05/0.01] = [2.5, 5.0]; L1 = 7.5
    w = mean_variance(mu, cov)
    assert np.isclose(w["A"], 1.0 / 3.0)
    assert np.isclose(w["B"], 2.0 / 3.0)
    assert np.isclose(w.abs().sum(), 1.0)  # normalized to gross=1


def test_mean_variance_gross_scales_weights() -> None:
    mu = pd.Series({"A": 0.10, "B": 0.05})
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.01]], index=["A", "B"], columns=["A", "B"])
    base = mean_variance(mu, cov, gross=1.0)
    doubled = mean_variance(mu, cov, gross=2.0)
    assert np.allclose(doubled.values, 2.0 * base.values)
    assert np.isclose(doubled.abs().sum(), 2.0)


def test_mean_variance_gross_is_l1_with_shorts() -> None:
    # negative expected return -> a short leg; gross is the sum of |weights|
    mu = pd.Series({"A": 0.10, "B": -0.05})
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.01]], index=["A", "B"], columns=["A", "B"])
    w = mean_variance(mu, cov)
    assert w["A"] > 0 and w["B"] < 0  # long the winner, short the loser
    assert np.isclose(w.abs().sum(), 1.0)  # |0.333| + |0.667| = 1.0


def test_sample_cov_matches_pandas_and_symmetric() -> None:
    r = _returns()
    cov = sample_cov(r)
    assert list(cov.index) == list(r.columns)
    assert list(cov.columns) == list(r.columns)
    # symmetric
    assert np.allclose(cov.values, cov.values.T)
    # full-sample sample covariance equals pandas .cov() (ddof=1)
    assert np.allclose(cov.values, r.cov().values)


def test_portfolio_vol_two_asset_hand_value() -> None:
    cov = pd.DataFrame([[0.04, 0.01], [0.01, 0.09]], index=["A", "B"], columns=["A", "B"])
    w = pd.Series({"A": 0.5, "B": 0.5})
    # variance = 0.25*0.04 + 0.25*0.09 + 2*0.25*0.01 = 0.0375 -> vol = sqrt(0.0375)
    assert portfolio_vol(w, cov) == np.sqrt(0.0375)


def test_portfolio_vol_aligns_on_labels_and_annualizes() -> None:
    cov = pd.DataFrame([[0.04, 0.01], [0.01, 0.09]], index=["A", "B"], columns=["A", "B"])
    # weights given in a different label order must align, not be taken positionally
    w = pd.Series({"B": 0.5, "A": 0.5})
    base = portfolio_vol(w, cov)
    assert base == np.sqrt(0.0375)
    # annualization scales by sqrt(periods)
    assert portfolio_vol(w, cov, periods_per_year=252) == base * np.sqrt(252)


def test_sample_cov_window_uses_only_trailing_rows() -> None:
    r = _returns(n=300)
    cov = sample_cov(r, window=63)
    # equals the covariance of just the last 63 rows, not the full sample
    assert np.allclose(cov.values, r.tail(63).cov().values)
    assert not np.allclose(cov.values, r.cov().values)
