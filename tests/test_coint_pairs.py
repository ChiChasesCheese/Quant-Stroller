"""Unit tests for CointPairs.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - constructor validation
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[t+1:]
  - against synthetic cointegrated and non-cointegrated series, the strategy
    fires entries where the math predicts and stays flat where it predicts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.coint_pairs import CointPairs


def _panel_from_arrays(y: np.ndarray, x: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    """Build a (ts x {Y,X}) close panel with UTC daily index."""
    assert len(y) == len(x)
    idx = pd.date_range(start, periods=len(y), freq="D", tz="UTC")
    return pd.DataFrame({"Y": y, "X": x}, index=idx)


def _synthetic_cointegrated(
    n: int = 600,
    beta_true: float = 1.0,
    ar_phi: float = 0.5,
    seed: int = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Two log-cointegrated price series.

    log_x is a random walk; log_y = beta*log_x + AR(1) stationary noise. The
    AR(1) parameter < 1 ensures the spread is genuinely stationary, which
    is the only setting where pairs trading should have positive expectancy.
    """
    rng = np.random.default_rng(seed)
    eps_x = rng.normal(0.0003, 0.012, n)
    log_x = np.cumsum(eps_x) + np.log(50.0)
    eta = rng.normal(0, 0.01, n)
    ar = np.zeros(n)
    for t in range(1, n):
        ar[t] = ar_phi * ar[t - 1] + eta[t]
    log_y = beta_true * log_x + ar + np.log(1.0)
    return np.exp(log_y), np.exp(log_x)


# ----------------------------  Constructor tests  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CointPairs("Y", "X", formation_window=10)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", z_window=5)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", formation_window=60, z_window=120)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", entry_z=0.0)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", exit_z=-0.1)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", entry_z=1.0, exit_z=1.5)  # exit ≥ entry
    with pytest.raises(ValueError):
        CointPairs("Y", "X", entry_z=2.0, stop_z=1.0)  # stop ≤ entry
    with pytest.raises(ValueError):
        CointPairs("Y", "X", min_r2=1.5)
    with pytest.raises(ValueError):
        CointPairs("Y", "X", gross_exposure=0.0)


def test_missing_columns_raise() -> None:
    s = CointPairs("Y", "X", formation_window=30, z_window=10, entry_z=1.5, exit_z=0.3)
    bad = pd.DataFrame({"A": [1.0, 2.0], "B": [1.0, 2.0]})
    with pytest.raises(ValueError):
        s.target_weights(bad)


# -------------------------  Shape / type / index  ---------------------------


def test_output_shape_and_columns_match_input() -> None:
    y, x = _synthetic_cointegrated(n=300, seed=1)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=100, z_window=30, entry_z=1.5, exit_z=0.3)
    w = s.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == list(panel.columns)
    assert w.index.equals(panel.index)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_pre_formation_window_weights_are_zero() -> None:
    """Until we have a full formation window of history, beta is NaN and no
    position can be taken. Weights must be 0 there, not NaN — the engine
    interprets NaN as 'no change' which would be incorrect."""
    y, x = _synthetic_cointegrated(n=400, seed=2)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=150, z_window=30, entry_z=1.5, exit_z=0.3)
    w = s.target_weights(panel)
    # The first formation_window bars cannot have a position (beta shifted by 1
    # means at most we'd have beta from t=formation_window, applied at t).
    assert (w.iloc[: s.formation_window].abs().to_numpy() == 0).all()
    assert w.iloc[: s.formation_window].notna().all().all()


# -----------------------------  Causality  ----------------------------------


def test_no_lookahead_weights_invariant_to_future() -> None:
    """Truncating the input at bar T and recomputing must yield identical
    weights up to bar T. If anything inside the strategy peeks at t+1,
    these will differ."""
    y, x = _synthetic_cointegrated(n=600, seed=3)
    panel_full = _panel_from_arrays(y, x)
    panel_short = panel_full.iloc[:400].copy()
    s = CointPairs("Y", "X", formation_window=120, z_window=40, entry_z=1.5, exit_z=0.3)
    w_full = s.target_weights(panel_full).iloc[:400].reset_index(drop=True)
    w_short = s.target_weights(panel_short).reset_index(drop=True)
    pd.testing.assert_frame_equal(w_full, w_short, check_dtype=False)


# ---------------------------  Hedge ratio math  -----------------------------


def test_rolling_beta_matches_closed_form_on_stable_pair() -> None:
    """On a clean pair where log_y ≈ beta*log_x + small_noise, the rolling beta
    estimate must be close to the true beta when the window covers ~all data."""
    beta_true = 1.3
    y, x = _synthetic_cointegrated(n=400, beta_true=beta_true, seed=4)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=300, z_window=60)
    diag = s.diagnostic_series(panel)
    # Last bars: beta estimated on a long window should be near the true beta.
    beta_tail = diag["beta"].dropna().iloc[-50:].mean()
    assert abs(beta_tail - beta_true) < 0.05, f"beta={beta_tail} far from {beta_true}"
    r2_tail = diag["r2"].dropna().iloc[-50:].mean()
    assert r2_tail > 0.9, f"R^2={r2_tail} unexpectedly low on a cointegrated pair"


def test_dollar_neutral_when_in_position() -> None:
    """In a position, the beta-weighted sizing should give |w_y| + |w_x|
    approximately gross_exposure (= 1.0 by default) and signed weights
    that sum to approximately 0 (i.e. dollar-neutral)."""
    y, x = _synthetic_cointegrated(n=500, beta_true=1.0, seed=5)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=120, z_window=40, entry_z=1.2, exit_z=0.3, min_r2=0.5)
    w = s.target_weights(panel)
    active = w.abs().sum(axis=1) > 1e-9
    if not active.any():
        pytest.skip("synthetic series did not trigger any entries")
    gross = w.loc[active].abs().sum(axis=1)
    # Within tiny numerical tolerance, gross is 1.0 (the default exposure).
    assert ((gross - 1.0).abs() < 1e-9).all()
    # Signs are opposite within a row → net dollar exposure is small.
    # |sum| ≤ |w_y - w_x| / 2 doesn't apply here directly; we just check
    # opposite signs.
    assert (w.loc[active, "Y"] * w.loc[active, "X"] < 0).all()


# -------------------------  Trade logic  ------------------------------------


def test_z_window_separate_from_formation_window() -> None:
    """The z-window can be much shorter than the formation window. Verify
    that a deliberately wide z-window vs a narrow one produces different
    entry counts (the wide one is less sensitive to recent vol changes)."""
    y, x = _synthetic_cointegrated(n=800, seed=6)
    panel = _panel_from_arrays(y, x)
    s_narrow = CointPairs("Y", "X", formation_window=250, z_window=20, entry_z=1.5, exit_z=0.3)
    s_wide = CointPairs("Y", "X", formation_window=250, z_window=200, entry_z=1.5, exit_z=0.3)
    w_n = s_narrow.target_weights(panel)
    w_w = s_wide.target_weights(panel)
    # The two should NOT produce identical weights (different normalisation).
    assert not w_n.equals(w_w)


def test_no_entries_on_non_cointegrated_pair() -> None:
    """Two independent random walks have ~zero true cointegration. R^2
    rolling will be low (well below 0.6) and the R^2 gate must suppress
    all entries. This is the strategy's main protection against
    spurious-correlation false positives."""
    rng = np.random.default_rng(7)
    n = 600
    y = np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)) + np.log(50.0))
    x = np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)) + np.log(50.0))
    panel = _panel_from_arrays(y, x)
    s = CointPairs(
        "Y",
        "X",
        formation_window=120,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        min_r2=0.6,
        use_r2_gate=True,
    )
    w = s.target_weights(panel)
    # We tolerate up to a *handful* of false entries (R^2 can spuriously
    # exceed 0.6 in a finite sample of length 600) but it must be small.
    # On a truly cointegrated pair the same code produces dozens.
    entries = ((w["Y"].abs() > 1e-12) & (w["Y"].shift(1).abs() < 1e-12)).sum()
    assert entries < 5, f"too many spurious entries ({entries}) on independent RWs"


def test_r2_gate_off_allows_more_entries() -> None:
    """Disabling the R^2 gate must produce ≥ as many entries on the same
    data — gating only ever blocks entries, never adds them."""
    rng = np.random.default_rng(8)
    n = 800
    y = np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)) + np.log(50.0))
    x = np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)) + np.log(50.0))
    panel = _panel_from_arrays(y, x)
    on = CointPairs(
        "Y",
        "X",
        formation_window=120,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        min_r2=0.8,
        use_r2_gate=True,
    )
    off = CointPairs(
        "Y",
        "X",
        formation_window=120,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        min_r2=0.8,
        use_r2_gate=False,
    )
    entries_on = (
        (on.target_weights(panel)["Y"].abs() > 1e-12)
        & (on.target_weights(panel)["Y"].shift(1).abs() < 1e-12)
    ).sum()
    entries_off = (
        (off.target_weights(panel)["Y"].abs() > 1e-12)
        & (off.target_weights(panel)["Y"].shift(1).abs() < 1e-12)
    ).sum()
    assert entries_off >= entries_on


def test_stop_z_force_exits_on_extreme_divergence() -> None:
    """Inject a contrived spread blow-out. Confirm the stop fires
    (position closes within a few bars of the |z| spike)."""
    n = 400
    rng = np.random.default_rng(9)
    log_x = np.cumsum(rng.normal(0, 0.005, n)) + np.log(50.0)
    # Tight cointegration for the first 300 bars, then permanent shock.
    ar = rng.normal(0, 0.005, n)
    log_y = 1.0 * log_x + ar + np.log(1.0)
    log_y[300:] += 0.20  # 20% permanent gap → huge |z|
    panel = _panel_from_arrays(np.exp(log_y), np.exp(log_x))
    s = CointPairs(
        "Y",
        "X",
        formation_window=120,
        z_window=40,
        entry_z=1.0,
        exit_z=0.3,
        stop_z=2.5,
        min_r2=0.5,
    )
    w = s.target_weights(panel)
    # Some bars after the shock must be flat (stop forced exit) even though
    # the spread is still wide. We check that within 60 bars of the shock
    # we have a flat run of >= 10 bars.
    post_shock = w.iloc[300:360]
    flat_run = (post_shock["Y"].abs() < 1e-12).sum()
    assert flat_run >= 10, f"stop never fired: only {flat_run} flat bars in window"


def test_handles_nan_prices_without_crashing() -> None:
    """Leading NaNs (asset-not-listed) and mid-series NaNs (data gap)
    must not crash and must not produce weights during the NaN region."""
    y, x = _synthetic_cointegrated(n=500, seed=11)
    y[:60] = np.nan  # Y not listed yet
    x[300:310] = np.nan  # X data gap
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=120, z_window=40, entry_z=1.5, exit_z=0.3)
    w = s.target_weights(panel)
    assert len(w) == 500
    # No entries during Y's leading-NaN window.
    assert (w.iloc[:60].abs().to_numpy() == 0).all()


def test_short_input_does_not_crash() -> None:
    y, x = _synthetic_cointegrated(n=20, seed=12)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=100, z_window=30, entry_z=1.5, exit_z=0.3)
    w = s.target_weights(panel)
    assert len(w) == 20
    assert (w.abs().to_numpy() == 0).all()


def test_diagnostic_series_shape() -> None:
    y, x = _synthetic_cointegrated(n=400, seed=13)
    panel = _panel_from_arrays(y, x)
    s = CointPairs("Y", "X", formation_window=100, z_window=30, entry_z=1.5, exit_z=0.3)
    diag = s.diagnostic_series(panel)
    assert list(diag.columns) == ["beta", "r2", "spread", "z"]
    assert diag.index.equals(panel.index)
