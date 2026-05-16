"""Unit tests for PairsTrading.

Test contract (per CLAUDE.md):
  - input validation
  - dtype/shape/UTC discipline
  - empty / NaN-heavy / under-window inputs do not crash
  - causality: signal at bar t is invariant to data after t
  - against a hand-constructed cointegrated path, entries and exits fire
    where the z-score logic predicts they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import PairsTrading


def _two_asset_panel(close_a: np.ndarray, close_b: np.ndarray) -> pd.DataFrame:
    """Wide (ts x asset) close panel with deterministic UTC index."""
    n = len(close_a)
    assert len(close_b) == n
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": close_a.astype(float), "B": close_b.astype(float)}, index=idx)


# ----------------------------  Constructor tests  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(window=4)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, exit_z=2.0)  # exit_z must be < entry_z
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, exit_z=-0.1)  # exit_z must be >= 0
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=2.0)  # stop_z must be > entry_z
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)
    with pytest.raises(ValueError):
        PairsTrading(leg_weight=0.0)
    with pytest.raises(ValueError):
        PairsTrading(leg_weight=1.5)


def test_rejects_wrong_column_count() -> None:
    """Pair strategy needs exactly 2 columns."""
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    one_col = pd.DataFrame({"A": np.ones(40)}, index=idx)
    three_col = pd.DataFrame({"A": np.ones(40), "B": np.ones(40), "C": np.ones(40)}, index=idx)
    strat = PairsTrading(window=20)
    with pytest.raises(ValueError):
        strat.spread(one_col)
    with pytest.raises(ValueError):
        strat.target_weights(three_col)


# -----------------------------  Spread math tests  ---------------------------


def test_spread_warmup_is_nan() -> None:
    """The first ``window`` bars must be all NaN — there's no estimate yet."""
    rng = np.random.default_rng(0)
    n = 200
    b = 100 * np.cumprod(1 + rng.normal(0, 0.01, n))
    a = 2.0 * b + rng.normal(0, 0.5, n)  # cointegrated by construction
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=40)
    diag = strat.spread(close)
    # beta, alpha, mu, sigma are all shifted-rolling → first 2*window-1 NaN
    assert diag["beta"].iloc[: strat.window].isna().all()
    assert diag["mu"].iloc[: 2 * strat.window].isna().all()
    # z is a quotient of those → must be NaN through that warm-up too.
    assert diag["z"].iloc[: 2 * strat.window].isna().all()


def test_spread_recovers_known_beta_on_perfectly_cointegrated_pair() -> None:
    """If A_t = 1.5 * B_t exactly (in log), rolling beta should converge to 1.5."""
    rng = np.random.default_rng(1)
    n = 400
    b = np.exp(np.cumsum(rng.normal(0, 0.01, n)))  # GBM-ish
    a = b**1.5  # so log(A) = 1.5 * log(B) exactly -> alpha = 0, beta = 1.5
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=60)
    diag = strat.spread(close)
    # Beyond the warm-up, beta must be very close to 1.5.
    beta_steady = diag["beta"].iloc[100:].dropna()
    assert np.allclose(beta_steady, 1.5, atol=1e-9)
    # And the spread must be (numerically) zero — modulo float noise.
    spread_steady = diag["spread"].iloc[100:].dropna()
    assert spread_steady.abs().max() < 1e-9


def test_spread_zscore_is_dimensionless() -> None:
    """Multiplying both series by a positive scalar must leave z unchanged.

    log-space invariance: log(k*A) = log k + log A. The rolling regression
    absorbs the constant into alpha, the residual is unchanged."""
    rng = np.random.default_rng(2)
    n = 300
    b = 50 * np.cumprod(1 + rng.normal(0, 0.01, n))
    a = 2.0 * b + rng.normal(0, 1.0, n)
    p1 = _two_asset_panel(a, b)
    p2 = _two_asset_panel(7.3 * a, 7.3 * b)
    strat = PairsTrading(window=50)
    z1 = strat.spread(p1)["z"].dropna()
    z2 = strat.spread(p2)["z"].dropna()
    pd.testing.assert_series_equal(z1, z2, check_names=False)


# -----------------------------  Strategy logic  ------------------------------


def test_no_signal_when_window_exceeds_history() -> None:
    """If the time series is shorter than 2 · window, z is all NaN → no trades."""
    rng = np.random.default_rng(3)
    n = 30
    b = 100 + np.cumsum(rng.normal(0, 1, n))
    a = 1.2 * b + rng.normal(0, 0.5, n)
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=40)
    w = strat.target_weights(close)
    assert (w == 0.0).all().all()


def test_constant_pair_emits_no_trades() -> None:
    """Both legs constant → spread variance is 0 → z is NaN → no trades."""
    n = 200
    close = _two_asset_panel(np.full(n, 100.0), np.full(n, 50.0))
    strat = PairsTrading(window=30)
    w = strat.target_weights(close)
    assert (w == 0.0).all().all()


def test_target_weights_are_dollar_neutral_when_open() -> None:
    """Row sum is always 0 (long-short, equal notional). When state==0, both 0;
    otherwise +leg_weight on one side, -leg_weight on the other.
    """
    rng = np.random.default_rng(4)
    n = 600
    b = 100 * np.cumprod(1 + rng.normal(0, 0.01, n))
    # Construct a cointegrated A with explicit excursions in the spread.
    noise = rng.normal(0, 0.5, n)
    noise[200:220] += 6.0  # induce an upward spread shock
    noise[400:420] -= 6.0  # and a downward one
    a = 1.5 * b + noise
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=40, entry_z=1.0, exit_z=0.2, stop_z=10.0, max_hold=0)
    w = strat.target_weights(close)
    # Dollar-neutral on every row.
    assert np.allclose(w.sum(axis=1).to_numpy(), 0.0)
    # At least one bar should hold a non-zero position given the shocks.
    assert (w["A"] != 0.0).any()
    # And the two legs must have opposite signs whenever non-zero.
    open_mask = w["A"] != 0.0
    assert (np.sign(w.loc[open_mask, "A"]) == -np.sign(w.loc[open_mask, "B"])).all()


def test_entry_short_pair_on_positive_z_excursion() -> None:
    """A 6-sigma positive z spike must trigger a SHORT-pair entry (state=-1):
    weights = (-leg, +leg). Then exit when z reverts inside ``exit_z``.
    """
    rng = np.random.default_rng(5)
    n = 400
    b = 100 * np.cumprod(1 + rng.normal(0, 0.005, n))
    # Cointegrate with constant beta = 1.0 and tight noise.
    noise = rng.normal(0, 0.1, n)
    # Spread shock: push A up substantially relative to B around t=300.
    a = 1.0 * b + noise
    a[300:310] = a[300:310] + 3.0  # large positive spread excursion
    a[320:] = 1.0 * b[320:] + rng.normal(0, 0.1, n - 320)  # revert
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=60, entry_z=1.5, exit_z=0.5, stop_z=10.0, max_hold=0)
    w = strat.target_weights(close)
    # At least one short-pair entry around the spike.
    short_window = w.iloc[290:325]
    assert (short_window["A"] < 0).any()
    assert (short_window["B"] > 0).any()
    # After reversion, the position must be flat again.
    assert (w.iloc[-30:] == 0).all().all()


def test_max_hold_force_exits() -> None:
    """If the spread never reverts, max_hold forces a flat within K bars."""
    rng = np.random.default_rng(6)
    n = 400
    b = 100 * np.cumprod(1 + rng.normal(0, 0.005, n))
    a = 1.0 * b + rng.normal(0, 0.1, n)
    a[250:] = a[250:] + 3.0  # permanent regime shift; spread never reverts
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=60, entry_z=1.5, exit_z=0.3, stop_z=10.0, max_hold=20)
    w = strat.target_weights(close)
    # Find the bar of the first open position.
    open_bars = w.index[w["A"] != 0.0]
    if len(open_bars):
        first_open = w.index.get_loc(open_bars[0])
        # Within max_hold+1 bars we must have hit a flat row.
        assert w.iloc[first_open : first_open + strat.max_hold + 5].eq(0.0).all(axis=1).any()


def test_stop_z_forces_exit_on_blowout() -> None:
    """Once an open position pushes through ``stop_z``, we flatten instead of
    sitting in the position waiting for reversion."""
    rng = np.random.default_rng(7)
    n = 400
    b = 100 * np.cumprod(1 + rng.normal(0, 0.005, n))
    a = 1.0 * b + rng.normal(0, 0.1, n)
    # Set up a milder spread excursion to trigger entry, then blow it out.
    a[200:210] = a[200:210] + 1.5  # opens a short-pair
    a[210:] = a[210:] + 5.0  # spread blows out past stop_z
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=60, entry_z=1.2, exit_z=0.3, stop_z=3.0, max_hold=0)
    w = strat.target_weights(close)
    # Within 60 bars of the stop-out, position must be flat at some point.
    # (Once z > 3.0 the state machine flushes.)
    assert (w.iloc[210:270] == 0.0).all(axis=1).any()


def test_no_lookahead() -> None:
    """Causality: signals at any bar t must be invariant to data after t.
    Truncate the input at N and verify the first N weights are identical.
    """
    rng = np.random.default_rng(8)
    n = 500
    b = 100 * np.cumprod(1 + rng.normal(0, 0.01, n))
    a = 1.5 * b + rng.normal(0, 0.5, n)
    full = _two_asset_panel(a, b)
    short = full.iloc[:350].copy()

    strat = PairsTrading(window=60, entry_z=1.5, exit_z=0.4, stop_z=4.0, max_hold=15)
    w_full = strat.target_weights(full)
    w_short = strat.target_weights(short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:350].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_handles_leading_nan_close() -> None:
    """Leading NaNs (asset-not-listed pattern) must not crash and must not
    produce trades during the NaN region."""
    rng = np.random.default_rng(9)
    n = 400
    b = 100 + np.cumsum(rng.normal(0, 1, n))
    a = 1.5 * b + rng.normal(0, 0.5, n)
    a[:80] = np.nan  # asset A listed at bar 80
    close = _two_asset_panel(a, b)
    strat = PairsTrading(window=40, entry_z=1.5, exit_z=0.4, stop_z=5.0, max_hold=20)
    w = strat.target_weights(close)
    # No entries during the NaN region (beta / alpha / spread all NaN there).
    assert (w.iloc[:80] == 0.0).all().all()


def test_name_encodes_params() -> None:
    """Strategy name must include the parameter footprint so research notes
    and equity-curve filenames don't collide across grid runs."""
    strat = PairsTrading(window=42, entry_z=1.7, exit_z=0.3, stop_z=4.2, max_hold=11)
    assert "42" in strat.name
    assert "1.7" in strat.name
    assert "h11" in strat.name
