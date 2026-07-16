"""Factor-timing engine: shrinkage math, managed construction, and the OOS harness.

These are the spec for the reproduction of Lehnherr-Mehta-Nagel (2025). No network:
factor returns and predictors are constructed in-memory with a fixed seed, and the
one scenario that must "work" is engineered so a lagged predictor genuinely forecasts
a factor — then timing *must* beat the static book."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.factortiming.managed import CONST_PREDICTOR, build_managed
from quant.factortiming.predictors import build_default_predictors, zscore_expanding
from quant.factortiming.shrinkage import (
    implied_factor_weights,
    kns_weights,
    ledoit_wolf_identity,
    rescale_rotation,
)
from quant.factortiming.timing import TimingConfig, run_factor_timing


def _months(n: int, start: str = "1970-01-31") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="ME", tz="UTC")


# ---- shrinkage math ---------------------------------------------------------


def test_ledoit_wolf_identity_psd_and_intensity_bounds() -> None:
    rng = np.random.default_rng(0)
    x = rng.standard_normal((200, 8))
    cov, delta = ledoit_wolf_identity(x)
    assert 0.0 <= delta <= 1.0
    assert np.allclose(cov, cov.T)
    assert np.all(np.linalg.eigvalsh(cov) > 0)  # positive definite


def _correlated(rng: np.random.Generator, t: int, n: int = 10) -> np.ndarray:
    """Returns with a real common-factor covariance — the scaled-identity target is
    genuinely misspecified, so the shrinkage intensity reflects sampling noise."""
    common = rng.standard_normal((t, 1))
    loadings = np.linspace(0.6, 1.4, n)
    return common @ loadings[None, :] + 0.3 * rng.standard_normal((t, n))


def test_ledoit_wolf_shrinks_harder_on_noisier_sample() -> None:
    rng = np.random.default_rng(1)
    # SAME true covariance, fewer observations -> noisier S -> stronger pull to target
    _, delta_large_t = ledoit_wolf_identity(_correlated(rng, 2000))
    _, delta_small_t = ledoit_wolf_identity(_correlated(rng, 30))
    assert delta_small_t > delta_large_t


def test_kns_weights_lambda_zero_is_naive() -> None:
    cov = np.array([[0.04, 0.01], [0.01, 0.05]])
    mu = np.array([0.02, 0.03])
    w = kns_weights(mu, cov, lam=0.0, t=120, free_mask=np.array([True, False]))
    assert np.allclose(w, np.linalg.solve(cov, mu))


def test_kns_weights_lambda_infinity_zeroes_timing_weights() -> None:
    # column 1 is a timing portfolio (not free); a huge lambda must drive its weight ~0
    cov = np.array([[0.04, 0.01], [0.01, 0.05]])
    mu = np.array([0.02, 0.03])
    w = kns_weights(mu, cov, lam=1e12, t=120, free_mask=np.array([True, False]))
    assert abs(w[1]) < 1e-6
    assert abs(w[0]) > 1e-3  # the free raw-factor weight survives


def test_rotation_rescales_gross_to_one() -> None:
    implied = np.array([0.6, -0.9, 0.0])
    out = rescale_rotation(implied)
    assert np.isclose(np.abs(out).sum(), 1.0)
    assert np.allclose(np.sign(out), np.sign(implied))
    assert np.allclose(rescale_rotation(np.zeros(3)), 0.0)  # degenerate book unchanged


def test_implied_factor_weights_sums_contributions_per_factor() -> None:
    w = np.array([1.0, 2.0, 3.0, 4.0])
    x = np.array([1.0, 0.5, 1.0, -0.5])
    fidx = np.array([0, 0, 1, 1])  # cols 0,1 -> factor 0 ; cols 2,3 -> factor 1
    implied = implied_factor_weights(w, x, fidx, n_factors=2)
    assert implied[0] == pytest.approx(1.0 * 1.0 + 2.0 * 0.5)  # 2.0
    assert implied[1] == pytest.approx(3.0 * 1.0 + 4.0 * -0.5)  # 1.0


# ---- managed construction ---------------------------------------------------


def test_const_predictor_reproduces_raw_factor() -> None:
    idx = _months(6)
    factors = pd.DataFrame({"HML": [0.01, -0.02, 0.03, 0.0, 0.05, -0.01]}, index=idx)
    m = build_managed(factors, predictors={})
    assert m.columns == ["HML__const"]
    assert bool(m.free_mask[0]) is True
    # const predictor => G == F exactly (no lag needed for a constant)
    assert np.allclose(m.returns["HML__const"].to_numpy(), factors["HML"].to_numpy())


def test_managed_applies_causal_lag() -> None:
    idx = _months(5)
    factors = pd.DataFrame({"F": [0.10, 0.20, 0.30, 0.40, 0.50]}, index=idx)
    pred = pd.DataFrame({"F": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=idx)
    m = build_managed(factors, predictors={"z": pred}, lag=1)
    # G_t = X_{t-1} * F_t ; first row drops (no X_{t-1}). Check row for month index 1:
    g = m.returns["F__z"]
    # month 1: X_0 (=1.0) * F_1 (=0.20) = 0.20
    assert g.iloc[0] == pytest.approx(1.0 * 0.20)
    # month 4: X_3 (=4.0) * F_4 (=0.50) = 2.0
    assert g.iloc[-1] == pytest.approx(4.0 * 0.50)
    assert CONST_PREDICTOR in "".join(m.columns)


# ---- predictors: factor-specific + common macro -----------------------------


def test_zscore_expanding_is_causal() -> None:
    idx = _months(60)
    panel = pd.DataFrame({"F": np.arange(60.0)}, index=idx)
    z = zscore_expanding(panel, min_periods=36)
    # warms up as NaN until min_periods, then standardises using only data through t
    assert z["F"].iloc[:35].isna().all()
    assert not np.isnan(z["F"].iloc[40])


def test_build_default_predictors_broadcasts_common_macro() -> None:
    idx = _months(120)
    factors = pd.DataFrame({"F0": np.linspace(0, 1, 120), "F1": np.linspace(1, 0, 120)}, index=idx)
    term = pd.Series(np.sin(np.arange(120) / 6.0), index=idx)  # a common macro series
    preds = build_default_predictors(factors, macro={"term": term})
    assert "mom" in preds and "vol" in preds and "term" in preds
    # the macro predictor is the SAME series broadcast across every factor column
    tp = preds["term"]
    assert list(tp.columns) == ["F0", "F1"]
    aligned = tp["F0"].dropna()
    assert aligned.equals(tp["F1"].dropna())  # identical across factors (common predictor)


# ---- OOS harness ------------------------------------------------------------


def _engineered_bundle(n: int = 360, seed: int = 7):  # type: ignore[no-untyped-def]
    """Two factors; a lagged predictor genuinely forecasts factor F0's sign."""
    rng = np.random.default_rng(seed)
    idx = _months(n)
    z0 = rng.standard_normal(n)  # predictor for F0
    z1 = rng.standard_normal(n)  # useless predictor for F1
    f0 = np.empty(n)
    f1 = np.empty(n)
    f0[0] = 0.0
    for t in range(1, n):
        f0[t] = 0.010 + 0.05 * z0[t - 1] + 0.02 * rng.standard_normal()
    f1 = 0.008 + 0.03 * rng.standard_normal(n)
    factors = pd.DataFrame({"F0": f0, "F1": f1}, index=idx)
    # standardised contemporaneous predictor panels (z-scored already)
    zpanel = pd.DataFrame({"F0": z0, "F1": z1}, index=idx)
    return factors, {"z": zpanel}


def test_timing_beats_static_when_predictor_is_real() -> None:
    factors, preds = _engineered_bundle()
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=120, oos_months=12))
    s = res.summary()
    assert s["sharpe_timed"] > s["sharpe_static"]


def _spurious_bundle(n: int = 360, k: int = 4, n_noise: int = 16, seed: int = 3):  # type: ignore[no-untyped-def]
    """K factors with real premia but NO genuine predictability, timed against many
    pure-noise predictors. In-sample the noise predictors fit spurious timing gains;
    out of sample those vanish — so the un-shrunk (λ=0) book must lose to the shrunk
    one, which is pulled toward the static factor premia. This is the paper's headline
    result ("without shrinkage the gains disappear") in a controlled setting."""
    rng = np.random.default_rng(seed)
    idx = _months(n)
    premia = np.linspace(0.004, 0.010, k)
    factors = pd.DataFrame(
        {f"F{j}": premia[j] + 0.04 * rng.standard_normal(n) for j in range(k)}, index=idx
    )
    preds = {
        f"noise{j}": pd.DataFrame({f"F{c}": rng.standard_normal(n) for c in range(k)}, index=idx)
        for j in range(n_noise)
    }
    return factors, preds


def test_shrinkage_beats_naive_on_spurious_predictors() -> None:
    factors, preds = _spurious_bundle()
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=120, oos_months=12))
    s = res.summary()
    # un-shrunk timing chases noise and loses OOS; the shrunk book recovers the premia
    assert s["sharpe_timed"] > s["sharpe_naive_lambda0"]
    assert (res.chosen_lambda > 0).any()


def test_harness_exposes_traded_factor_weights() -> None:
    # Deployment / cost accounting needs the book actually held each OOS month:
    # per-factor implied weights after the layer-3 gross=1 rescale.
    factors, preds = _engineered_bundle()
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=120, oos_months=12))
    w = res.implied_weights
    assert list(w.columns) == m.factor_names
    assert w.index.equals(res.oos_returns.index)
    gross = w.abs().sum(axis=1)
    assert np.allclose(gross.dropna(), 1.0)  # rotation constraint holds every month
    # turnover is computable and finite
    turnover = w.diff().abs().sum(axis=1).dropna()
    assert np.isfinite(turnover).all()


def test_harness_series_share_oos_index() -> None:
    factors, preds = _engineered_bundle(n=300)
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=120, oos_months=12))
    idx = res.oos_returns.index
    assert res.static_returns.index.equals(idx)
    assert res.equal_weight_returns.index.equals(idx)
    assert res.naive_returns.index.equals(idx)
    assert len(idx) > 0


def test_harness_raises_on_too_little_history() -> None:
    factors, preds = _engineered_bundle(n=140)
    m = build_managed(factors, preds)
    with pytest.raises(ValueError, match="not enough history"):
        run_factor_timing(m, TimingConfig(min_train=240, oos_months=12))
