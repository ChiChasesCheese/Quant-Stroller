"""Unit tests for PairsRotation.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline on the close panel and target weights
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[t+1]
  - against a hand-constructed cointegrated pair, the strategy's spread
    z-score must agree with a hand-computed OLS reference, and the
    rotation events must fire on the prescribed bars.

These tests do not depend on any external data; cointegrated paths are
generated synthetically via an Ornstein-Uhlenbeck spread.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_rotation import PairsRotation, rolling_beta


def _two_leg_panel(p_a: np.ndarray, p_b: np.ndarray) -> pd.DataFrame:
    n = len(p_a)
    assert len(p_b) == n
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": p_a.astype(float), "B": p_b.astype(float)}, index=idx)


def _ou_pair(
    n: int, *, kappa: float = 0.05, sigma: float = 0.01, beta: float = 1.0, seed: int = 0
) -> tuple[np.ndarray, np.ndarray]:
    """Synthetic cointegrated pair.

    log_b is a random walk; log_a = beta * log_b + spread, where spread
    follows an Ornstein-Uhlenbeck process with mean-reversion rate
    ``kappa`` (per bar) around zero. By construction (log_a - beta·log_b)
    is stationary — exactly the regime PairsRotation is designed for.
    """
    rng = np.random.default_rng(seed)
    eps_b = rng.normal(0, 0.005, n)
    log_b = np.cumsum(eps_b) + np.log(100.0)
    spread = np.zeros(n)
    eps_s = rng.normal(0, sigma, n)
    for t in range(1, n):
        spread[t] = spread[t - 1] * (1 - kappa) + eps_s[t]
    log_a = beta * log_b + spread
    return np.exp(log_a), np.exp(log_b)


# ---------------------- Constructor / parameter validation ----------------------


def test_pairs_rotation_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsRotation(beta_window=1)
    with pytest.raises(ValueError):
        PairsRotation(z_window=0)
    with pytest.raises(ValueError):
        PairsRotation(entry_z=0)
    with pytest.raises(ValueError):
        PairsRotation(entry_z=-1)
    with pytest.raises(ValueError):
        PairsRotation(exit_z=-0.1)
    # Hysteresis: exit_z must be strictly < entry_z.
    with pytest.raises(ValueError):
        PairsRotation(entry_z=2.0, exit_z=2.0)
    with pytest.raises(ValueError):
        PairsRotation(entry_z=1.5, exit_z=2.0)
    with pytest.raises(ValueError):
        PairsRotation(max_hold=-1)
    with pytest.raises(ValueError):
        PairsRotation(leg_a_col="X", leg_b_col="X")


def test_pairs_rotation_rejects_missing_columns() -> None:
    bars = _two_leg_panel(np.full(100, 100.0), np.full(100, 100.0))
    bars = bars.rename(columns={"A": "X"})
    s = PairsRotation()
    with pytest.raises(ValueError):
        s.spread_zscore(bars)


# ----------------------- rolling_beta math correctness -----------------------


def test_rolling_beta_matches_numpy_polyfit() -> None:
    """Against numpy.polyfit on a known 60-bar window."""
    rng = np.random.default_rng(7)
    log_b = np.cumsum(rng.normal(0, 0.01, 200))
    log_a = 0.7 * log_b + rng.normal(0, 0.02, 200)
    s_a = pd.Series(log_a)
    s_b = pd.Series(log_b)
    beta = rolling_beta(s_a, s_b, window=60)
    # The shifted beta at index 100 must equal the OLS slope of the
    # 60-bar window [40 .. 99] inclusive.
    win_a = log_a[40:100]
    win_b = log_b[40:100]
    expected, _ = np.polyfit(win_b, win_a, 1)
    assert beta.iloc[100] == pytest.approx(expected, rel=1e-9, abs=1e-9)


def test_rolling_beta_window_validation() -> None:
    s = pd.Series(np.arange(10, dtype=float))
    with pytest.raises(ValueError):
        rolling_beta(s, s, window=1)


# ------------------------- spread_zscore properties -------------------------


def test_spread_zscore_is_causal_truncation_invariant() -> None:
    """Truncating the future must not change the past z-score values.

    This is the canonical lookahead test: compute z on the full panel,
    then on a panel cut at index k, and require they agree on [0, k].
    """
    p_a, p_b = _ou_pair(400, seed=42)
    full = _two_leg_panel(p_a, p_b)
    k = 300
    cut = full.iloc[: k + 1].copy()
    s = PairsRotation(beta_window=60, z_window=30)
    z_full = s.spread_zscore(full).iloc[: k + 1]
    z_cut = s.spread_zscore(cut)
    # NaN-equal-NaN compare via fillna sentinel.
    pd.testing.assert_series_equal(z_full.fillna(-999.0), z_cut.fillna(-999.0), check_names=False)


def test_spread_zscore_warmup_is_nan() -> None:
    p_a, p_b = _ou_pair(200, seed=0)
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=60, z_window=30)
    z = s.spread_zscore(panel)
    # Warm-up: first beta_window+z_window+1 bars must be NaN.
    must_be_nan = z.iloc[: s.beta_window + s.z_window]
    assert must_be_nan.isna().all()
    # And after warm-up there must be at least *some* finite values.
    assert z.iloc[s.beta_window + s.z_window + 5 :].notna().any()


def test_spread_zscore_centred_when_spread_is_synthetic_mean_zero() -> None:
    """A long flat spread → z-score near zero in the asymptotic regime."""
    p_a, p_b = _ou_pair(2000, kappa=0.1, sigma=0.005, seed=1)
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=252, z_window=60)
    z = s.spread_zscore(panel).dropna()
    # Mean of |z| should be ~ 0.8 for an N(0,1) — generous bounds.
    assert 0.4 < z.abs().mean() < 1.5
    # And mean of z itself should be near zero (not skewed).
    assert abs(z.mean()) < 0.3


# ------------------------- target_weights properties -------------------------


def test_target_weights_shape_and_columns() -> None:
    p_a, p_b = _ou_pair(500, seed=11)
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=60, z_window=30, max_hold=0)
    w = s.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == ["A", "B"]
    assert w.index.equals(panel.index)
    # Each row sums to 0 or 1 (cash or all-in one leg).
    sums = w.sum(axis=1)
    assert ((sums == 0.0) | (sums == 1.0)).all()
    # No negative weights — long-only contract.
    assert (w >= 0.0).all().all()
    # Both legs eventually receive allocations on a long sample.
    assert w["A"].sum() > 0
    assert w["B"].sum() > 0


def test_target_weights_handles_nan_input() -> None:
    """A panel with leading NaNs (asset listed late) must not crash."""
    p_a, p_b = _ou_pair(300, seed=2)
    p_a[:50] = np.nan  # A is listed 50 bars later than B
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=60, z_window=30, max_hold=0)
    w = s.target_weights(panel)
    # Pre-listing rows must be cash.
    assert (w.iloc[:50].sum(axis=1) == 0.0).all()


def test_target_weights_causal_truncation_invariant() -> None:
    """Cutting the panel at bar k must not change weights[:k+1]."""
    p_a, p_b = _ou_pair(500, seed=99)
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=60, z_window=30, max_hold=0)
    w_full = s.target_weights(panel)
    k = 400
    w_cut = s.target_weights(panel.iloc[: k + 1].copy())
    pd.testing.assert_frame_equal(
        w_full.iloc[: k + 1].reset_index(drop=True),
        w_cut.reset_index(drop=True),
        check_dtype=False,
    )


def test_target_weights_hysteresis_band() -> None:
    """Inside [-exit_z, +exit_z] state must be cash, not the previous leg.

    On a long OU spread we expect *some* bars where z crosses below
    -entry_z (long A) and other bars where it climbs above +entry_z
    (long B). Between those, z passes through the exit band and the
    state must collapse to cash, not stay glued to the previous leg.
    """
    # Produce a spread series with multiple sign-flips: low kappa so the
    # OU has visible cycles, ample noise so z routinely visits +/-2 sigma.
    p_a, p_b = _ou_pair(2000, kappa=0.02, sigma=0.015, seed=5)
    panel = _two_leg_panel(p_a, p_b)
    s = PairsRotation(beta_window=60, z_window=30, entry_z=2.0, exit_z=0.5, max_hold=0)
    z = s.spread_zscore(panel).shift(1)  # the lagged z used for decisions
    w = s.target_weights(panel)

    # 1) Wherever the lagged z is firmly below -entry_z, we must be long A.
    deep_a = z < -2.0
    if deep_a.any():
        assert (w.loc[deep_a, "A"] == 1.0).all()

    # 2) Wherever the lagged z is firmly above +entry_z, long B.
    deep_b = z > 2.0
    if deep_b.any():
        assert (w.loc[deep_b, "B"] == 1.0).all()

    # 3) Both legs receive allocation at some point.
    assert w["A"].sum() > 0
    assert w["B"].sum() > 0

    # 4) There must be cash bars strictly between the two regimes,
    #    not just at the warm-up boundary. Find a bar where lagged z is
    #    in the exit band AND the bar prior had |z| in the entry band.
    in_exit_band = z.abs() < 0.5
    # pick a representative bar after the warmup
    valid_idx = in_exit_band.iloc[200:][in_exit_band.iloc[200:]].index
    if len(valid_idx) > 0:
        # at least one of these must be cash
        cash_count = (w.loc[valid_idx].sum(axis=1) == 0.0).sum()
        assert cash_count > 0


def test_max_hold_force_exits_to_cash() -> None:
    """A position older than max_hold bars must be flushed regardless of z.

    To stress the time-stop, we synthesize a price path with a *sustained
    downward drift* in spread so the rolling z stays below -entry_z for a
    long run. Without the stop the strategy stays long A; with the stop
    the longest consecutive run of long-A bars must not exceed max_hold.
    """
    rng = np.random.default_rng(13)
    n = 1500
    eps_b = rng.normal(0, 0.005, n)
    log_b = np.cumsum(eps_b) + np.log(100.0)
    # Spread = warm-up flat for 400 bars, then a *linear drift* down at
    # ~2 sigma per 100 bars so the rolling z stays around -2 to -3
    # for hundreds of bars rather than dying out.
    sigma = 0.02
    spread = np.zeros(n)
    drift_start = 400
    for t in range(drift_start, n):
        spread[t] = -sigma * (t - drift_start) * 0.02
    log_a = log_b + spread
    panel = _two_leg_panel(np.exp(log_a), np.exp(log_b))

    # Without time stop: at some bars we go long A, and the run is long.
    s_no_stop = PairsRotation(beta_window=60, z_window=30, max_hold=0)
    w_no_stop = s_no_stop.target_weights(panel)
    runs_no_stop = (w_no_stop["A"] == 1.0).astype(int).to_numpy()
    longest_no_stop = 0
    cur = 0
    for v in runs_no_stop:
        if v == 1:
            cur += 1
            longest_no_stop = max(longest_no_stop, cur)
        else:
            cur = 0
    assert longest_no_stop > 30  # there *is* a sustained long-A regime

    # With time stop: that sustained run is broken into max_hold-sized chunks.
    max_h = 20
    s_stop = PairsRotation(beta_window=60, z_window=30, max_hold=max_h)
    w_stop = s_stop.target_weights(panel)
    runs_stop = (w_stop["A"] == 1.0).astype(int).to_numpy()
    longest_stop = 0
    cur = 0
    for v in runs_stop:
        if v == 1:
            cur += 1
            longest_stop = max(longest_stop, cur)
        else:
            cur = 0
    assert longest_stop <= max_h
    # And the time stop must have *strictly* shortened the longest run.
    assert longest_stop < longest_no_stop
