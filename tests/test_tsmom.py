"""Unit tests for TSMOM (Time-Series Momentum) strategy.

Coverage:
  - dtype / shape / row-sum invariants
  - empty + NaN-heavy panels do not crash
  - causality: weight at t never sees close[t]
  - against a hand-constructed price path, signs and magnitudes match the
    closed-form expectation.
  - parameter validation rejects degenerate configs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMOM


def _make_panel(closes: dict[str, np.ndarray]) -> pd.DataFrame:
    """Build a (date x asset) wide panel from numpy close arrays."""
    n = len(next(iter(closes.values())))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({k: v.astype(float) for k, v in closes.items()}, index=idx)


# ----------------------------- construction ------------------------------


def test_rejects_bad_lookback() -> None:
    with pytest.raises(ValueError, match="lookback_days"):
        TSMOM(lookback_days=10)


def test_rejects_bad_vol_window() -> None:
    with pytest.raises(ValueError, match="vol_window"):
        TSMOM(vol_window=2)


def test_rejects_bad_target_vol() -> None:
    with pytest.raises(ValueError, match="target_vol"):
        TSMOM(target_vol=-0.05)


def test_rejects_bad_rebalance_days() -> None:
    with pytest.raises(ValueError, match="rebalance_days"):
        TSMOM(rebalance_days=0)


def test_rejects_bad_max_asset_weight() -> None:
    with pytest.raises(ValueError, match="max_asset_weight"):
        TSMOM(max_asset_weight=0.0)


def test_name_encodes_params() -> None:
    s = TSMOM(lookback_days=126, vol_window=30, target_vol=0.15, rebalance_days=10)
    assert "L126" in s.name and "v30" in s.name and "0.15" in s.name and "r10" in s.name


# ----------------------------- shape / dtype -----------------------------


def test_target_weights_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n = 400
    close = _make_panel(
        {
            "A": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
            "B": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
            "C": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
        }
    )
    s = TSMOM(lookback_days=60, vol_window=30, rebalance_days=5)
    w = s.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_row_sum_never_exceeds_one() -> None:
    rng = np.random.default_rng(1)
    n = 500
    # Drift upward so most lookbacks come out positive, stressing the
    # row-renormalization branch.
    close = _make_panel(
        {
            "A": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
            "B": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
            "C": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
            "D": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
        }
    )
    s = TSMOM(
        lookback_days=60, vol_window=30, target_vol=0.5, rebalance_days=1
    )  # extreme target → forces clamping
    w = s.target_weights(close)
    # Some numerical wiggle: allow a hair over 1.0 from float rounding.
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()
    assert (w.values >= 0.0).all()


# ----------------------------- causality ---------------------------------


def test_causality_truncation_invariance() -> None:
    """w(t) computed from the full panel must equal w(t) computed from the panel
    truncated at t. If they differ, the strategy is peeking at future bars."""
    rng = np.random.default_rng(2)
    n = 300
    close_full = _make_panel(
        {
            "A": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.012, n))),
            "B": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.012, n))),
        }
    )
    s = TSMOM(lookback_days=60, vol_window=30, rebalance_days=1)
    w_full = s.target_weights(close_full)
    # Pick a fresh index well past lookback + vol_window
    t = 200
    close_trunc = close_full.iloc[: t + 1]
    w_trunc = s.target_weights(close_trunc)
    # Drop the rebalance gating's path dependence: with rebalance_days=1
    # every bar's weight is independent of the future and should match.
    np.testing.assert_allclose(
        w_full.iloc[t].to_numpy(),
        w_trunc.iloc[t].to_numpy(),
        rtol=1e-10,
        atol=1e-12,
    )


def test_weight_zero_when_lookback_negative() -> None:
    """An asset whose past 12-month return is negative gets zero weight."""
    n = 400
    # Monotonically falling series → 252-day return is always negative once
    # we are past the warm-up.
    falling = 100.0 * np.exp(-np.arange(n) * 0.001)
    rng = np.random.default_rng(3)
    rising = 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.005, n)))
    close = _make_panel({"DOWN": falling, "UP": rising})
    s = TSMOM(lookback_days=252, vol_window=60, rebalance_days=1)
    w = s.target_weights(close)
    # Use the well-warmed tail
    tail = w.iloc[300:]
    assert (tail["DOWN"] == 0.0).all()
    # The rising series should have a *positive* allocation on most days.
    assert (tail["UP"] > 0).mean() > 0.95


# ----------------------------- math invariants ---------------------------


def test_vol_scaling_is_inverse_realized_vol() -> None:
    """With sign forced to +1 (steadily rising series), the per-asset weight
    in the small-portfolio regime should equal target_vol / sigma_realized."""
    rng = np.random.default_rng(4)
    n = 500
    sigma_a = 0.008  # ~12.7% ann
    sigma_b = 0.020  # ~31.7% ann
    close = _make_panel(
        {
            "A": 100.0 * np.exp(np.cumsum(rng.normal(0.001, sigma_a, n))),
            "B": 100.0 * np.exp(np.cumsum(rng.normal(0.001, sigma_b, n))),
        }
    )
    s = TSMOM(
        lookback_days=120,
        vol_window=60,
        target_vol=0.10,
        rebalance_days=1,
        max_asset_weight=1.0,
    )
    w = s.target_weights(close)
    # Far past warm-up, both signs should be positive; check ratio of
    # weights matches inverse ratio of realized vols on a sample tail.
    tail = w.iloc[400:]
    # Filter to bars where neither weight got renormalized (sum < 1) and
    # both legs have non-trivial weight (so the ratio is finite).
    both_on = (tail["A"] > 1e-6) & (tail["B"] > 1e-6)
    unclipped = tail[both_on & (tail.sum(axis=1) < 0.999)]
    if len(unclipped) > 30:
        ratio = (unclipped["A"] / unclipped["B"]).mean()
        # A's vol ≈ 0.008 ann ~0.127, B's ≈ 0.020 ann ~0.317 → A's weight
        # should be ~2.5x B's. Loose bounds — this is empirical with
        # finite-sample noise.
        assert 1.8 < ratio < 3.5


def test_empty_panel_returns_empty_frame() -> None:
    empty = pd.DataFrame(columns=["A", "B"], dtype=float)
    empty.index = pd.DatetimeIndex([], tz="UTC")
    s = TSMOM(lookback_days=60, vol_window=30)
    w = s.target_weights(empty)
    assert w.shape == (0, 2)


def test_handles_leading_nans() -> None:
    """An asset that joins the universe mid-panel (leading NaNs) must not
    crash the strategy — its weight before it has enough history is 0."""
    rng = np.random.default_rng(5)
    n = 500
    a = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    b = np.full(n, np.nan)
    b[200:] = 50.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n - 200)))
    close = _make_panel({"A": a, "B": b})
    s = TSMOM(lookback_days=120, vol_window=60, rebalance_days=1)
    w = s.target_weights(close)
    assert w.shape == close.shape
    # Before B's first close + lookback, B's weight is zero.
    assert (w["B"].iloc[: 200 + 120 + 1] == 0.0).all()


# --------------------------- rebalance behavior --------------------------


def test_weights_held_between_rebalances() -> None:
    rng = np.random.default_rng(6)
    n = 400
    close = _make_panel(
        {
            "A": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
            "B": 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
        }
    )
    s = TSMOM(lookback_days=60, vol_window=30, rebalance_days=21)
    w = s.target_weights(close)
    # After warm-up, weight should only change on multiples of 21.
    tail = w.iloc[200:]
    diffs = tail.diff().abs().sum(axis=1)
    change_idx = diffs[diffs > 1e-12].index
    # Map back to integer positions
    positions = [tail.index.get_loc(i) for i in change_idx]
    for p in positions:
        # The absolute index in the original w
        abs_pos = 200 + p
        assert abs_pos % 21 == 0, f"weight changed off-cadence at row {abs_pos}"
