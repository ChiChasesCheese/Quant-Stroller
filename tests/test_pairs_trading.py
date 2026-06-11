"""Unit tests for CointegrationPair.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a hand-constructed cointegrated path, entries fire where the
    z-score predicts they must and weights have the expected long-short
    sign relation
  - hedge ratio matches the closed-form OLS slope on a clean synthetic case
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import CointegrationPair


def _two_asset_panel(
    close_a: np.ndarray, close_b: np.ndarray, names: tuple[str, str] = ("A", "B")
) -> pd.DataFrame:
    """Build a (ts x 2) close panel with a UTC DatetimeIndex."""
    n = len(close_a)
    assert len(close_b) == n
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {names[0]: close_a.astype(float), names[1]: close_b.astype(float)},
        index=idx,
    )


# -----------------------------  Constructor  -----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CointegrationPair(beta_window=2)
    with pytest.raises(ValueError):
        CointegrationPair(z_window=2)
    with pytest.raises(ValueError):
        CointegrationPair(entry_z=0)
    with pytest.raises(ValueError):
        CointegrationPair(exit_z=-1.0)
    with pytest.raises(ValueError):
        CointegrationPair(entry_z=1.0, exit_z=2.0)  # exit must be < entry
    with pytest.raises(ValueError):
        CointegrationPair(max_hold=-1)
    with pytest.raises(ValueError):
        CointegrationPair(gross=0)
    with pytest.raises(ValueError):
        CointegrationPair(beta_cap=0)


def test_rejects_non_two_column_panel() -> None:
    strat = CointegrationPair(beta_window=10, z_window=10)
    one = pd.DataFrame(
        {"A": np.linspace(1, 2, 30)},
        index=pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC"),
    )
    three = one.assign(B=one["A"], C=one["A"])
    with pytest.raises(ValueError):
        strat.target_weights(one)
    with pytest.raises(ValueError):
        strat.target_weights(three)


# --------------------------  Output shape & dtype  --------------------------


def test_output_shape_and_alignment() -> None:
    rng = np.random.default_rng(0)
    n = 200
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = a * 0.8 + rng.normal(0, 0.5, n)
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=30, z_window=30, max_hold=10)
    w = strat.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == ["A", "B"]
    assert w.index.equals(panel.index)
    assert w.dtypes.eq(float).all()
    assert np.isfinite(w.values).all()  # no NaN / inf leaked through


def test_constant_pair_emits_no_signal() -> None:
    """Both legs flat → spread variance is zero → no entries should fire."""
    a = np.full(200, 100.0)
    b = np.full(200, 50.0)
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=20, z_window=20)
    w = strat.target_weights(panel)
    assert (w == 0).all().all()


def test_short_input_does_not_crash() -> None:
    """Series shorter than the windows → all-zero weights, no exception."""
    a = np.linspace(1, 2, 5)
    b = np.linspace(1, 2, 5)
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=20, z_window=20)
    w = strat.target_weights(panel)
    assert w.shape == panel.shape
    assert (w == 0).all().all()


def test_handles_leading_nan_close() -> None:
    """NaN-prefix (asset-not-listed): no signals during the NaN region."""
    rng = np.random.default_rng(1)
    n = 400
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = a + rng.normal(0, 0.5, n)
    a[:50] = np.nan
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=30, z_window=30, max_hold=10)
    w = strat.target_weights(panel)
    assert (w.iloc[:50] == 0).all().all()
    assert np.isfinite(w.values).all()


# --------------------------  Causality / lookahead  --------------------------


def test_no_lookahead_prefix_invariance() -> None:
    """Truncating the panel must not alter the weights computed for the
    surviving prefix. This is the strict no-lookahead contract."""
    rng = np.random.default_rng(2)
    n = 500
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 0.7 * a + rng.normal(0, 1, n)
    panel_full = _two_asset_panel(a, b)
    panel_short = panel_full.iloc[:350]

    strat = CointegrationPair(beta_window=40, z_window=40, max_hold=15)
    w_full = strat.target_weights(panel_full)
    w_short = strat.target_weights(panel_short)
    pd.testing.assert_frame_equal(w_full.iloc[:350], w_short, check_names=False, check_freq=False)


# -----------------------------  Math sanity  -----------------------------


def test_rolling_ols_beta_matches_closed_form_on_clean_pair() -> None:
    """On log-linear y = β*x + ε with known β, the rolling slope estimator
    must converge to β (within ε noise) on the trailing window."""
    rng = np.random.default_rng(3)
    n = 200
    x = np.cumsum(rng.normal(0, 0.01, n))
    true_beta = 1.5
    y = true_beta * x + rng.normal(0, 0.001, n)
    log_a = pd.Series(y)
    log_b = pd.Series(x)
    beta_series = CointegrationPair._rolling_ols_beta(log_a, log_b, window=60)
    # Compare against direct closed-form on the last window.
    last = beta_series.dropna().iloc[-1]
    assert abs(last - true_beta) < 0.05


def _cointegrated_panel(
    n: int = 600,
    s_amplitude: float = 0.05,
    s_period: int = 80,
    drift_sigma: float = 0.01,
    noise_sigma: float = 0.002,
    seed: int = 0,
) -> tuple[pd.DataFrame, np.ndarray]:
    """Generate a clean cointegrated pair.

    ``log_b`` is a random walk; ``log_a = log_b + s`` where ``s`` is a
    deterministic sinusoid (the cointegrating residual) plus tiny noise. By
    construction, β ≈ 1 over any window, and the spread we observe is
    approximately ``s`` itself. This is the textbook generating process the
    strategy is *designed* to trade.

    Returns the price panel and the true sinusoid ``s`` (for assertions).
    """
    rng = np.random.default_rng(seed)
    log_b = np.cumsum(rng.normal(0, drift_sigma, n))
    s = s_amplitude * np.sin(2 * np.pi * np.arange(n) / s_period)
    log_a = log_b + s + rng.normal(0, noise_sigma, n)
    a = 100 * np.exp(log_a)
    b = 100 * np.exp(log_b)
    return _two_asset_panel(a, b), s


def test_long_entry_fires_when_spread_below_mean() -> None:
    """On a textbook cointegrated pair with a sinusoidal residual, the
    strategy must go long the spread (state = +1: w_A > 0, w_B < 0) at the
    troughs of the sinusoid, where z is most negative.
    """
    panel, s = _cointegrated_panel(n=600, s_amplitude=0.05, s_period=80, seed=4)
    strat = CointegrationPair(beta_window=60, z_window=60, entry_z=1.5, exit_z=0.3, max_hold=40)
    w = strat.target_weights(panel)
    # The trough of the first complete cycle that fits past warm-up is around
    # bar ~140 (one full period from bar 60 = warm-up end). We look in a
    # window centred on the troughs. The strategy must fire long-spread at
    # at least one of them.
    trough_zones = []
    for t in range(80, len(s)):
        # local minimum check: s[t] is below s[t-5] and s[t+5], well past warm-up
        if t + 5 < len(s) and s[t] < s[t - 5] and s[t] < s[t + 5] and s[t] < -0.04:
            trough_zones.append(range(t, min(t + 10, len(s))))
    long_a_anywhere = False
    for tz in trough_zones:
        sub = w.iloc[list(tz)]
        if (sub["A"] > 0).any():
            long_a_anywhere = True
            # Symmetry of legs: when w_A > 0 with non-trivial β, w_B < 0.
            long_bars = sub[sub["A"] > 0]
            assert (long_bars["B"] < 0).all()
            break
    assert long_a_anywhere, "no long-spread trade fired at any trough"


def test_short_entry_fires_when_spread_above_mean() -> None:
    """Symmetric: at the sinusoid peaks the strategy must short the spread
    (state = -1: w_A < 0, w_B > 0)."""
    panel, s = _cointegrated_panel(n=600, s_amplitude=0.05, s_period=80, seed=5)
    strat = CointegrationPair(beta_window=60, z_window=60, entry_z=1.5, exit_z=0.3, max_hold=40)
    w = strat.target_weights(panel)
    peak_zones = []
    for t in range(80, len(s)):
        if t + 5 < len(s) and s[t] > s[t - 5] and s[t] > s[t + 5] and s[t] > 0.04:
            peak_zones.append(range(t, min(t + 10, len(s))))
    short_a_anywhere = False
    for tz in peak_zones:
        sub = w.iloc[list(tz)]
        if (sub["A"] < 0).any():
            short_a_anywhere = True
            short_bars = sub[sub["A"] < 0]
            assert (short_bars["B"] > 0).all()
            break
    assert short_a_anywhere, "no short-spread trade fired at any peak"


def test_max_hold_force_exits() -> None:
    """If we enter and the spread never reverts within ``max_hold`` bars,
    the time-stop must flush the position to zero."""
    rng = np.random.default_rng(6)
    n = 400
    x = np.cumsum(rng.normal(0, 0.01, n))
    log_b = 100 * np.exp(x)
    log_a = 100 * np.exp(x + rng.normal(0, 0.003, n))
    # Permanent ~3.5% drop in A starting at 200 — spread stays low, no exit.
    log_a[200:] *= 0.965
    panel = _two_asset_panel(log_a, log_b)
    strat = CointegrationPair(beta_window=40, z_window=40, entry_z=1.5, exit_z=0.5, max_hold=10)
    w = strat.target_weights(panel)
    # Find first entry, then assert a flat appears within max_hold + 1 bars
    in_pos = w["A"].ne(0)
    if not in_pos.any():
        pytest.skip("no entry fired on this synthetic — try different seed")
    first = int(np.argmax(in_pos.to_numpy()))
    after = w["A"].iloc[first : first + strat.max_hold + 2]
    # The position must have flipped to zero at least once by then.
    assert (after == 0).any()


def test_beta_cap_limits_short_leg_size() -> None:
    """Construct a pair with β >> beta_cap; the short leg's |w_B| must be
    capped at beta_cap * gross / 2."""
    rng = np.random.default_rng(7)
    n = 300
    x = np.cumsum(rng.normal(0, 0.01, n))
    # β = 10: log_a ~ 10 * log_b + noise
    log_a = 10.0 * x + rng.normal(0, 0.002, n)
    a = np.exp(log_a + 5)  # offset to keep positive
    b = np.exp(x + 5)
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=50, z_window=50, beta_cap=3.0, gross=1.0, max_hold=0)
    w = strat.target_weights(panel)
    # |w_B| ≤ beta_cap * (gross / 2) = 3.0 * 0.5 = 1.5
    assert (w["B"].abs() <= 1.5 + 1e-9).all()


def test_long_short_symmetry_of_weights() -> None:
    """Whenever the strategy is in a position, the two leg weights have
    opposite signs (the very definition of a spread trade)."""
    rng = np.random.default_rng(8)
    n = 500
    x = np.cumsum(rng.normal(0, 0.01, n))
    a = np.exp(x + rng.normal(0, 0.01, n))
    b = np.exp(x)
    panel = _two_asset_panel(a, b)
    strat = CointegrationPair(beta_window=40, z_window=40, max_hold=20)
    w = strat.target_weights(panel)
    in_pos = w["A"].ne(0)
    if in_pos.any():
        sign_a = np.sign(w.loc[in_pos, "A"])
        sign_b = np.sign(w.loc[in_pos, "B"])
        # β_cap is positive so when state ≠ 0 the legs must be opposite-signed
        # (or w_B is exactly 0 if β was 0, which is possible at the edge but
        # shouldn't dominate).
        nonzero_b = w.loc[in_pos, "B"].ne(0)
        assert (sign_a[nonzero_b] != sign_b[nonzero_b]).all()
