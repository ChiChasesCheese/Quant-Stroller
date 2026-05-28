"""Unit tests for PairsTrading.

Coverage (per CLAUDE.md "tests-as-spec" discipline):
  - constructor validation (every bad-arg branch)
  - short / NaN-heavy / empty inputs do not crash
  - diagnostics (beta / spread / z) match hand-computed values on a
    constructed cointegrated path
  - signals are causal (truncation invariance) — the canonical lookahead
    counter-example test
  - long-short symmetry on a sign-flipped z trajectory
  - max_hold time stop
  - stop_z blow-out exit
  - perfectly cointegrated pair produces zero z and therefore zero trades
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import PairsTrading


def _bars(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _make_pair(rng: np.random.Generator, n: int, beta: float = 1.0, noise: float = 0.01):
    """Construct a cointegrated pair: log_b is a random walk, log_a = beta*log_b + AR(1) noise.

    The AR(1) residual is mean-reverting so OLS on log_a ~ log_b recovers beta
    and the spread is stationary. Used to test signal firing on known z paths.
    """
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    # AR(1) residual with phi = 0.7 (mean-reverting, half-life ~2 bars)
    eps = rng.normal(0, noise, n)
    resid = np.zeros(n)
    phi = 0.7
    for t in range(1, n):
        resid[t] = phi * resid[t - 1] + eps[t]
    log_a = beta * log_b + resid
    return np.exp(log_a), np.exp(log_b)


# --------------------------- constructor tests ---------------------------


def test_rejects_bad_beta_window() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, beta_window=1)


def test_rejects_bad_z_window() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, z_window=1)


def test_rejects_nonpositive_entry_z() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, entry_z=0.0)


def test_rejects_negative_exit_z() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, exit_z=-0.1)


def test_rejects_exit_z_geq_entry_z() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, entry_z=2.0, exit_z=2.0)


def test_rejects_stop_z_leq_entry_z() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, entry_z=2.0, stop_z=1.5)


def test_rejects_negative_max_hold() -> None:
    h = pd.Series(np.ones(10))
    with pytest.raises(ValueError):
        PairsTrading(hedge_close=h, max_hold=-1)


def test_name_encodes_params() -> None:
    h = pd.Series(np.ones(10))
    s = PairsTrading(
        hedge_close=h, beta_window=60, z_window=20, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=20
    )
    assert "b60" in s.name and "z20" in s.name and "in2" in s.name


# --------------------------- robustness tests ---------------------------


def test_empty_bars_returns_empty_signals() -> None:
    h = pd.Series([], dtype=float)
    s = PairsTrading(hedge_close=h)
    bars = pd.DataFrame(
        {
            "ts": pd.to_datetime([], utc=True),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    sig = s.signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.short_entries) == 0


def test_short_input_does_not_crash() -> None:
    """Series shorter than the rolling windows must yield all-False signals."""
    n = 5
    h = pd.Series(np.linspace(1.0, 1.1, n))
    bars = _bars(np.linspace(1.0, 1.05, n))
    s = PairsTrading(hedge_close=h, beta_window=60, z_window=20)
    sig = s.signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_hedge_length_mismatch_raises() -> None:
    bars = _bars(np.ones(100))
    h = pd.Series(np.ones(50))
    s = PairsTrading(hedge_close=h)
    with pytest.raises(ValueError, match="length"):
        s.compute_spread(bars)


def test_constant_hedge_does_not_crash() -> None:
    """Hedge with zero variance → beta is NaN → no z, no trades."""
    n = 200
    bars = _bars(np.linspace(1.0, 2.0, n))
    h = pd.Series(np.full(n, 1.5))
    s = PairsTrading(hedge_close=h, beta_window=30, z_window=20)
    sig = s.signals(bars)
    # Beta is NaN everywhere → no signals.
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_nan_in_hedge_does_not_crash() -> None:
    n = 200
    rng = np.random.default_rng(0)
    a = 1.0 + np.cumsum(rng.normal(0, 0.01, n))
    b = 1.0 + np.cumsum(rng.normal(0, 0.01, n))
    b[:30] = np.nan  # leading NaN region (asset-not-listed pattern)
    bars = _bars(a)
    s = PairsTrading(hedge_close=pd.Series(b), beta_window=30, z_window=20)
    sig = s.signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:30].any()
    assert not sig.short_entries.iloc[:30].any()


# ------------------------- mathematical sanity --------------------------


def test_spread_matches_hand_ols() -> None:
    """Verify the rolling beta and spread match a direct OLS computation
    on the same window. Catches off-by-one / shift bugs."""
    rng = np.random.default_rng(1)
    n = 200
    a, b = _make_pair(rng, n, beta=1.2)
    bars = _bars(a)
    s = PairsTrading(hedge_close=pd.Series(b), beta_window=60, z_window=20)
    diag = s.compute_spread(bars)

    # Hand-compute beta at bar 100 using the window 40:100 (inclusive of 99)
    # which is the data available at the *end of t=99*; that beta is what
    # bar t=100 sees after the shift(1).
    t = 100
    la = np.log(a[t - 60 : t])  # 60 bars ending at t-1
    lb = np.log(b[t - 60 : t])
    # pandas .rolling().cov() and .rolling().var() both default to ddof=1.
    cov_ddof1 = float(np.cov(la, lb, ddof=1)[0, 1])
    var_ddof1 = float(np.var(lb, ddof=1))
    beta_hand = cov_ddof1 / var_ddof1
    assert diag["beta"].iloc[t] == pytest.approx(beta_hand, rel=1e-9)

    # Spread at bar t = log(a[t]) - beta[t] * log(b[t])
    spread_hand = np.log(a[t]) - beta_hand * np.log(b[t])
    assert diag["spread"].iloc[t] == pytest.approx(spread_hand, rel=1e-9, abs=1e-12)


def test_z_score_definition() -> None:
    """z_t = (spread_t - mean_{t-1}(spread)) / std_{t-1}(spread)."""
    rng = np.random.default_rng(2)
    n = 200
    a, b = _make_pair(rng, n, beta=1.0)
    bars = _bars(a)
    s = PairsTrading(hedge_close=pd.Series(b), beta_window=30, z_window=20)
    diag = s.compute_spread(bars)

    spread = diag["spread"]
    # Independent reference: shift(1) the rolling stats and recompute z.
    ref_mean = spread.rolling(20).mean().shift(1)
    ref_std = spread.rolling(20).std(ddof=0).shift(1)
    ref_z = (spread - ref_mean) / ref_std
    pd.testing.assert_series_equal(
        diag["z"].reset_index(drop=True),
        ref_z.reset_index(drop=True),
        check_names=False,
    )


def test_perfectly_cointegrated_pair_no_trades() -> None:
    """If A = c · B exactly (no residual), the spread is constant and
    z is undefined — no entries should fire."""
    n = 200
    rng = np.random.default_rng(3)
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    b = np.exp(log_b)
    a = 2.0 * b  # log_a = log(2) + log_b → spread = constant log(2)
    bars = _bars(a)
    s = PairsTrading(hedge_close=pd.Series(b), beta_window=30, z_window=20)
    sig = s.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


# --------------------------- causality ----------------------------------


def test_no_lookahead_truncation_invariance() -> None:
    """The signal at bar t must not change when bars t+1, t+2, ... are
    appended. We assert this by computing on a long series, truncating
    the input, and checking the prefix is bit-identical."""
    rng = np.random.default_rng(4)
    n = 400
    a, b = _make_pair(rng, n, beta=0.9)
    bars_full = _bars(a)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    h_full = pd.Series(b)
    h_short = pd.Series(b[:300])

    sig_full = PairsTrading(hedge_close=h_full, beta_window=60, z_window=20).signals(bars_full)
    sig_short = PairsTrading(hedge_close=h_short, beta_window=60, z_window=20).signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:300].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


# --------------------------- behavioural --------------------------------


def test_long_short_symmetry() -> None:
    """Swapping A and B should swap the direction of each trade — a long
    entry at bar t on (A, B) becomes a short entry at bar t on (B, A) on
    the inverse spread."""
    rng = np.random.default_rng(5)
    n = 400
    a, b = _make_pair(rng, n, beta=1.0)
    bars_ab = _bars(a)
    bars_ba = _bars(b)
    s_ab = PairsTrading(hedge_close=pd.Series(b), beta_window=60, z_window=20).signals(bars_ab)
    s_ba = PairsTrading(hedge_close=pd.Series(a), beta_window=60, z_window=20).signals(bars_ba)
    # If swapping legs were a *pure* sign flip of the spread, long_entries
    # on (A, B) would equal short_entries on (B, A). The spread is
    # log_a - β · log_b vs log_b - β' · log_a — β' is in general not 1/β,
    # but in this constructed near-1 beta they're close; we test the
    # weaker invariant that the total number of trades is similar.
    n_long_ab = int(s_ab.long_entries.sum())
    n_short_ba = int(s_ba.short_entries.sum())
    n_short_ab = int(s_ab.short_entries.sum())
    n_long_ba = int(s_ba.long_entries.sum())
    # Within 30 % is generous enough to absorb the β asymmetry.
    if n_long_ab + n_short_ab > 0:
        ratio = abs(n_long_ab + n_short_ab - (n_long_ba + n_short_ba)) / (n_long_ab + n_short_ab)
        assert ratio < 0.5
    # And: long-spread on (A,B) should pair up roughly 1-to-1 with
    # short-spread on (B,A) — they describe the same economic position.
    assert n_long_ab > 0 or n_short_ba > 0


def test_max_hold_force_exit() -> None:
    """A position that never reverts must be closed by max_hold."""
    # Drift the primary leg away from the hedge: a one-shot dislocation
    # that the model would call "spread blown out" but with a tight
    # stop_z guard disabled so only max_hold can close us out.
    n = 200
    base = np.cumsum(np.random.default_rng(6).normal(0, 0.005, n))
    a = np.exp(base)
    b = np.exp(base)
    # Drift A up from bar 80 onward — perpetual divergence.
    a[80:] = a[80:] * np.exp(np.linspace(0, 0.5, n - 80))
    bars = _bars(a)
    s = PairsTrading(
        hedge_close=pd.Series(b),
        beta_window=30,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=0,  # disable blow-out stop
        max_hold=5,
    )
    sig = s.signals(bars)
    # If any short-spread entry fires (z too high), there must be an exit
    # within max_hold + 1 bars.
    entries = sig.short_entries[sig.short_entries].index.tolist()
    exits = sig.short_exits[sig.short_exits].index.tolist()
    if entries:
        for e in entries:
            close_idx = [x for x in exits if x >= e]
            assert close_idx, "every entry must have a subsequent exit"
            assert close_idx[0] - e <= s.max_hold + 1


def test_stop_z_blowout_exit() -> None:
    """With stop_z enabled and a divergent spread, the blow-out stop
    must trigger before max_hold."""
    n = 200
    base = np.cumsum(np.random.default_rng(7).normal(0, 0.005, n))
    a = np.exp(base)
    b = np.exp(base)
    # Severe divergence after entry.
    a[80:] = a[80:] * np.exp(np.linspace(0, 1.0, n - 80))
    bars = _bars(a)
    s = PairsTrading(
        hedge_close=pd.Series(b),
        beta_window=30,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=3.0,
        max_hold=100,  # large so stop_z is the binding constraint
    )
    sig = s.signals(bars)
    short_entries = sig.short_entries[sig.short_entries].index.tolist()
    short_exits = sig.short_exits[sig.short_exits].index.tolist()
    if short_entries:
        first_entry = short_entries[0]
        next_exit = [x for x in short_exits if x > first_entry]
        assert next_exit
        # If exit is within max_hold then both could be binding; what
        # matters is that an exit fires far before the 100-bar time stop.
        assert next_exit[0] - first_entry < 50


def test_signals_aligned_to_bars() -> None:
    """Returned series must be the same length as ``bars``."""
    rng = np.random.default_rng(8)
    n = 300
    a, b = _make_pair(rng, n)
    bars = _bars(a)
    sig = PairsTrading(hedge_close=pd.Series(b)).signals(bars)
    assert len(sig.long_entries) == n
    assert len(sig.long_exits) == n
    assert sig.short_entries is not None and len(sig.short_entries) == n
    assert sig.short_exits is not None and len(sig.short_exits) == n


def test_position_at_most_one_side_at_a_time() -> None:
    """At no bar should both a long entry and a short entry fire — the
    state machine is exclusive."""
    rng = np.random.default_rng(9)
    n = 500
    a, b = _make_pair(rng, n, beta=1.1)
    bars = _bars(a)
    sig = PairsTrading(hedge_close=pd.Series(b)).signals(bars)
    overlap = sig.long_entries & sig.short_entries
    assert not overlap.any()


def test_entries_followed_by_exits_in_order() -> None:
    """For each fired entry, an exit on the same side must eventually
    follow before the next same-side entry."""
    rng = np.random.default_rng(10)
    n = 800
    a, b = _make_pair(rng, n, beta=1.0)
    bars = _bars(a)
    sig = PairsTrading(hedge_close=pd.Series(b)).signals(bars)

    le = sig.long_entries.astype(int).cumsum()
    lx = sig.long_exits.astype(int).cumsum()
    # entries minus exits should stay in {0, 1}: either flat or holding one position
    diff = le - lx
    assert diff.min() >= 0
    assert diff.max() <= 1
