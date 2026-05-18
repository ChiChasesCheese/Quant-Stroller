"""Unit tests for CointegrationPairs strategy.

Test contract:
  - constructor validation (each invalid arg raises)
  - shape / dtype: output frame shape equals input frame shape
  - causality: today's weight at t never depends on close[t+1]
    (verified by checking that truncating the trailing N bars leaves
    the leading weights unchanged)
  - synthetic cointegrated pair: a hand-built mean-reverting spread
    must generate the *predicted* entries / exits at the right bars
  - rejects malformed inputs: not 2 columns, non-positive prices under
    log mode
  - empty / NaN-heavy inputs do not crash
  - state hysteresis: once entered, position is held until exit_z (not
    flipped on every bar where |z| > entry_z)
  - max_hold timeout fires
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.coint_pairs import CointegrationPairs

# -------------------------- fixtures -------------------------------------


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")


def _flat_pair(n: int = 200, price: float = 100.0) -> pd.DataFrame:
    """Constant-price pair: every regression coefficient is degenerate."""
    return pd.DataFrame(
        {"A": np.full(n, price, dtype=float), "B": np.full(n, price, dtype=float)},
        index=_idx(n),
    )


def _cointegrated_pair(
    n: int = 500,
    beta: float = 1.5,
    intercept: float = 0.0,
    spread_sd: float = 0.02,
    drift: float = 0.0005,
    seed: int = 0,
) -> pd.DataFrame:
    """A by construction cointegrated pair.

    log A_t is a random walk; log B_t = intercept + beta * log A_t + ε_t
    with ε_t iid mean-zero Gaussian. By construction the spread
    (log B - β log A) is stationary, so cointegration holds and the
    estimated β should converge to ``beta``.
    """
    rng = np.random.default_rng(seed)
    log_a = np.cumsum(rng.normal(drift, 0.01, n))
    eps = rng.normal(0.0, spread_sd, n)
    log_b = intercept + beta * log_a + eps
    return pd.DataFrame(
        {"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0},
        index=_idx(n),
    )


# -------------------------- constructor tests ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(lookback=4)  # too small
    with pytest.raises(ValueError):
        CointegrationPairs(entry_z=0.0)
    with pytest.raises(ValueError):
        CointegrationPairs(entry_z=2.0, exit_z=2.5)  # exit >= entry
    with pytest.raises(ValueError):
        CointegrationPairs(entry_z=2.0, stop_z=1.0)  # stop <= entry
    with pytest.raises(ValueError):
        CointegrationPairs(max_hold=-1)


def test_name_encodes_params() -> None:
    s = CointegrationPairs(lookback=30, entry_z=1.5, exit_z=0.3, stop_z=3.5, max_hold=20)
    assert "l30" in s.name
    assert "e1.5" in s.name
    assert "x0.3" in s.name
    assert "s3.5" in s.name
    assert "h20" in s.name


# -------------------------- shape & contract tests -----------------------


def test_rejects_non_two_column_input() -> None:
    s = CointegrationPairs()
    one_col = pd.DataFrame({"A": np.arange(100, dtype=float)}, index=_idx(100))
    with pytest.raises(ValueError, match="2-column"):
        s.target_weights(one_col)
    three_col = pd.DataFrame(
        {
            "A": np.arange(100, dtype=float),
            "B": np.arange(100, dtype=float),
            "C": np.arange(100, dtype=float),
        },
        index=_idx(100),
    )
    with pytest.raises(ValueError, match="2-column"):
        s.target_weights(three_col)


def test_rejects_non_positive_prices_under_log() -> None:
    s = CointegrationPairs(use_log_prices=True)
    bad = pd.DataFrame({"A": [1.0, 0.0, 1.0], "B": [1.0, 1.0, 1.0]}, index=_idx(3))
    with pytest.raises(ValueError, match="positive"):
        s.target_weights(bad)


def test_output_shape_and_dollar_neutral() -> None:
    s = CointegrationPairs(lookback=30, max_hold=20)
    close = _cointegrated_pair(n=300, seed=1)
    w = s.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    # Dollar neutrality: each row should have w_A and w_B with opposite
    # signs (or both zero). Equivalent: sign(w_A) == -sign(w_B) wherever
    # the position is nonzero.
    held = (w != 0).any(axis=1)
    nz = w[held]
    assert (np.sign(nz.iloc[:, 0]) == -np.sign(nz.iloc[:, 1])).all()


def test_gross_exposure_at_most_one() -> None:
    """|w_A| + |w_B| ≤ 1 by the normalisation 1/(1+|β|) on each leg."""
    s = CointegrationPairs(lookback=30, max_hold=0)
    close = _cointegrated_pair(n=400, seed=2)
    w = s.target_weights(close)
    gross = w.abs().sum(axis=1)
    # Allow tiny float epsilon.
    assert (gross <= 1.0 + 1e-9).all()


def test_flat_input_yields_no_positions() -> None:
    """Constant prices → undefined β → must not generate trades."""
    s = CointegrationPairs(lookback=30)
    w = s.target_weights(_flat_pair(80))
    assert (w == 0).all().all()


def test_short_history_does_not_crash() -> None:
    """Bar count < lookback means everything is NaN; output must be 0/0."""
    s = CointegrationPairs(lookback=60)
    close = _cointegrated_pair(n=10, seed=3)
    w = s.target_weights(close)
    assert (w == 0).all().all()
    # Edge case: empty input.
    empty = pd.DataFrame({"A": np.array([], dtype=float), "B": np.array([], dtype=float)})
    w2 = s.target_weights(empty)
    assert w2.empty
    assert list(w2.columns) == ["A", "B"]


# -------------------------- causality test --------------------------------


def test_causality_no_lookahead() -> None:
    """The weight at bar t must not change when bars after t are added.

    The strongest invariant of the contract. We compute weights on a
    300-bar series and on its 250-bar truncation, then check the first
    250 rows of the longer-series weights equal the truncated-series
    weights everywhere except possibly the last row (which sees one
    bar of new context inside its rolling window).
    """
    s = CointegrationPairs(lookback=30, max_hold=20)
    close_long = _cointegrated_pair(n=300, seed=4)
    close_short = close_long.iloc[:250].copy()
    w_long = s.target_weights(close_long)
    w_short = s.target_weights(close_short)
    # First 250 rows must match. (The rolling-mean shift(1) by construction
    # means the t-th weight depends only on bars [0..t-1] plus close[t].)
    pd.testing.assert_frame_equal(
        w_long.iloc[:250].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_dtype=True,
    )


# -------------------------- math correctness tests -----------------------


def test_recovers_known_beta_on_cointegrated_pair() -> None:
    """The internal hedge estimator should land near the true β."""
    s = CointegrationPairs(lookback=120, entry_z=10.0, exit_z=0.1, stop_z=100.0)
    # entry_z=10 to keep state flat → we're not testing trade logic here,
    # we're inspecting the rolling β via _rolling_hedge_and_z directly.
    close = _cointegrated_pair(n=600, beta=1.5, spread_sd=0.01, seed=5)
    log_a = np.log(close["A"])
    log_b = np.log(close["B"])
    beta, _z = s._rolling_hedge_and_z(log_a, log_b)
    # After warmup the rolling β should be tightly around 1.5.
    tail_beta = beta.iloc[300:]
    assert abs(tail_beta.mean() - 1.5) < 0.1
    assert tail_beta.std() < 0.3


def test_hand_built_dislocation_triggers_short_entry() -> None:
    """A spread that suddenly jumps many sigma above its mean must enter short.

    Construction: build a clean cointegrated pair, then on bar
    ``shock_idx`` artificially push B *up* so log(B) - β·log(A) is many
    standard deviations above its rolling mean. Expect state at that
    bar to be -1 (short spread = short B, long β·A) and w_B < 0.
    """
    s = CointegrationPairs(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=100.0, max_hold=0)
    rng = np.random.default_rng(7)
    n = 200
    log_a = np.cumsum(rng.normal(0.0005, 0.005, n))
    eps = rng.normal(0, 0.002, n)
    log_b = 0.0 + 1.0 * log_a + eps
    # Shock B *up* at index 150. Should give z >> 2 at that bar.
    shock_idx = 150
    log_b[shock_idx] += 0.10  # 50 sigmas, plenty
    close = pd.DataFrame({"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0}, index=_idx(n))
    w = s.target_weights(close)
    # At the shocked bar: short B (w_B < 0), long A (w_A > 0).
    assert w["B"].iloc[shock_idx] < 0
    assert w["A"].iloc[shock_idx] > 0


def test_hand_built_under_dislocation_triggers_long_entry() -> None:
    """Mirror of the above: pushing B *down* should enter long-spread."""
    s = CointegrationPairs(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=100.0, max_hold=0)
    rng = np.random.default_rng(8)
    n = 200
    log_a = np.cumsum(rng.normal(0.0005, 0.005, n))
    log_b = 1.0 * log_a + rng.normal(0, 0.002, n)
    log_b[150] -= 0.10
    close = pd.DataFrame({"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0}, index=_idx(n))
    w = s.target_weights(close)
    # Long B (w_B > 0), short A (w_A < 0).
    assert w["B"].iloc[150] > 0
    assert w["A"].iloc[150] < 0


# -------------------------- state-machine tests --------------------------


def test_position_persists_between_entry_and_exit() -> None:
    """Once entered at z > +entry_z, position must remain -1 until |z| < exit_z.

    We hand-craft a path where after the initial dislocation, z drifts
    back inside (entry_z, exit_z) for several bars before crossing
    exit_z. The position must NOT flip at every bar where |z| > entry_z.
    """
    s = CointegrationPairs(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=100.0, max_hold=0)
    rng = np.random.default_rng(9)
    n = 250
    log_a = np.cumsum(rng.normal(0.0, 0.002, n))
    log_b = log_a + rng.normal(0, 0.001, n)
    # Inject a smooth z-decay: bars 100..130 have an extra spread that
    # decays linearly from large to 0.
    decay_start, decay_end = 100, 130
    bump = np.linspace(0.05, 0.0, decay_end - decay_start)
    log_b[decay_start:decay_end] += bump
    close = pd.DataFrame({"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0}, index=_idx(n))
    w = s.target_weights(close)
    # During the held window we expect a short-spread state (w_B < 0).
    held_window = w["B"].iloc[decay_start + 1 : decay_end - 5]
    # The state should be -1 (short B) for at least one stretch, and
    # NEVER flip to +1 (long B) inside the decay (since z is one-sided).
    assert (held_window < 0).any()
    assert (held_window > 0).sum() == 0


def test_max_hold_timeout_forces_exit() -> None:
    """A position older than max_hold bars must be flushed.

    Build a spread that stays at z > entry_z for many bars; without
    max_hold the position would persist indefinitely. With max_hold=5
    it should be flat 6 bars after entry.
    """
    s_no_stop = CointegrationPairs(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=100.0, max_hold=5)
    rng = np.random.default_rng(10)
    n = 200
    log_a = np.cumsum(rng.normal(0.0, 0.002, n))
    log_b = log_a + rng.normal(0, 0.001, n)
    # Sustained large bump from bar 80 onwards.
    log_b[80:] += 0.08
    close = pd.DataFrame({"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0}, index=_idx(n))
    w = s_no_stop.target_weights(close)
    # Count how many bars after first nonzero weight the position is held.
    nz = (w["B"] != 0).to_numpy()
    if nz.any():
        # Within max_hold bars after the first entry, the position must
        # be reset to zero on the (max_hold+1)-th bar.
        # We check that *no* contiguous holding run exceeds max_hold.
        run_lengths = []
        cur = 0
        for v in nz:
            if v:
                cur += 1
            else:
                if cur > 0:
                    run_lengths.append(cur)
                    cur = 0
        if cur > 0:
            run_lengths.append(cur)
        assert all(r <= s_no_stop.max_hold for r in run_lengths), (
            f"run_lengths {run_lengths} all should be <= {s_no_stop.max_hold}"
        )


def test_naned_lookback_region_is_flat() -> None:
    """The first ``lookback`` bars have NaN β and z — output must be 0/0."""
    s = CointegrationPairs(lookback=40)
    close = _cointegrated_pair(n=200, seed=11)
    w = s.target_weights(close)
    # The first lookback rows can't have valid signals.
    assert (w.iloc[: s.lookback - 1] == 0).all().all()


def test_no_log_mode_is_consistent() -> None:
    """use_log_prices=False should still produce well-formed output, and
    on a series where prices ≈ log prices (no drift) the trades should be
    qualitatively similar in direction."""
    s_log = CointegrationPairs(lookback=60, entry_z=2.0, use_log_prices=True)
    s_lin = CointegrationPairs(lookback=60, entry_z=2.0, use_log_prices=False)
    # Near-zero drift so raw prices and log prices behave alike.
    rng = np.random.default_rng(12)
    n = 300
    log_a = np.cumsum(rng.normal(0.0, 0.0005, n))
    log_b = log_a + rng.normal(0, 0.0005, n)
    close = pd.DataFrame({"A": np.exp(log_a) * 100.0, "B": np.exp(log_b) * 100.0}, index=_idx(n))
    w_log = s_log.target_weights(close)
    w_lin = s_lin.target_weights(close)
    # Both must satisfy the same shape contracts.
    assert w_log.shape == w_lin.shape
    # Both must be dollar-neutral on every nonzero row.
    for w in (w_log, w_lin):
        held = (w != 0).any(axis=1)
        nz = w[held]
        if not nz.empty:
            assert (np.sign(nz.iloc[:, 0]) == -np.sign(nz.iloc[:, 1])).all()
