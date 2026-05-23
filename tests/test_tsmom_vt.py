"""Unit tests for TSMOMVolTargeted.

Test contract (per CLAUDE.md):
  - constructor validates parameter ranges
  - dtype / shape / NaN tolerance
  - causality: weight at bar t depends only on close[:t+1]
  - against hand-constructed price paths, weights match the analytic rule.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom_vt import TSMOMVolTargeted

# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------


def _idx(n: int, freq: str = "D") -> pd.DatetimeIndex:
    return pd.date_range("2018-01-01", periods=n, freq=freq, tz="UTC")


def _const_close(n: int, level: float = 100.0, cols: tuple[str, ...] = ("A",)) -> pd.DataFrame:
    """Constant-price panel; useful for dead-market / zero-vol coverage."""
    return pd.DataFrame({c: level for c in cols}, index=_idx(n), dtype=float)


def _geometric_close(
    n: int, daily_drift: float = 0.0005, daily_vol: float = 0.01, seed: int = 0
) -> pd.DataFrame:
    """One-column geometric random walk with controllable drift / vol."""
    rng = np.random.default_rng(seed)
    log_ret = rng.normal(daily_drift - 0.5 * daily_vol**2, daily_vol, size=n)
    log_ret[0] = 0.0
    close = 100.0 * np.exp(np.cumsum(log_ret))
    return pd.DataFrame({"A": close}, index=_idx(n))


# ---------------------------------------------------------------------------
# constructor validation
# ---------------------------------------------------------------------------


def test_init_rejects_bad_mom_lookback() -> None:
    with pytest.raises(ValueError, match="mom_lookback"):
        TSMOMVolTargeted(mom_lookback=1)


def test_init_rejects_bad_vol_window() -> None:
    with pytest.raises(ValueError, match="vol_window"):
        TSMOMVolTargeted(vol_window=1)


def test_init_rejects_nonpositive_target_vol() -> None:
    with pytest.raises(ValueError, match="target_vol"):
        TSMOMVolTargeted(target_vol=0.0)


def test_init_rejects_nonpositive_max_total_weight() -> None:
    with pytest.raises(ValueError, match="max_total_weight"):
        TSMOMVolTargeted(max_total_weight=0.0)


def test_init_rejects_nonpositive_max_asset_weight() -> None:
    with pytest.raises(ValueError, match="max_asset_weight"):
        TSMOMVolTargeted(max_asset_weight=0.0)


def test_init_rejects_zero_periods_per_year() -> None:
    with pytest.raises(ValueError, match="periods_per_year"):
        TSMOMVolTargeted(periods_per_year=0)


def test_init_sets_a_descriptive_name() -> None:
    s = TSMOMVolTargeted(mom_lookback=126, vol_window=30, target_vol=0.15)
    assert "tsmom_vt" in s.name
    assert "126" in s.name
    assert "30" in s.name


# ---------------------------------------------------------------------------
# output shape / dtype / sanity
# ---------------------------------------------------------------------------


def test_output_shape_matches_input() -> None:
    close = _geometric_close(400)
    w = TSMOMVolTargeted(mom_lookback=20, vol_window=10).target_weights(close)
    assert w.shape == close.shape
    assert (w.columns == close.columns).all()
    assert w.index.equals(close.index)


def test_output_is_float() -> None:
    close = _geometric_close(400)
    w = TSMOMVolTargeted(mom_lookback=20, vol_window=10).target_weights(close)
    assert w.dtypes.unique().tolist() == [np.dtype("float64")]


def test_output_in_long_only_unit_box() -> None:
    """Every cell ∈ [0, max_asset_weight]; every row sum ≤ max_total_weight + eps."""
    close = _geometric_close(400, daily_vol=0.005)
    s = TSMOMVolTargeted(mom_lookback=20, vol_window=10, target_vol=0.10, max_total_weight=1.0)
    w = s.target_weights(close)
    eps = 1e-9
    assert (w >= -eps).all().all()
    assert (w <= 1.0 + eps).all().all()
    assert (w.sum(axis=1) <= 1.0 + eps).all()


def test_warmup_is_all_zeros() -> None:
    """Before mom_lookback bars of history, no momentum signal can fire."""
    close = _geometric_close(400)
    s = TSMOMVolTargeted(mom_lookback=60, vol_window=20)
    w = s.target_weights(close)
    # First mom_lookback bars: signal undefined → weight must be 0.
    assert (w.iloc[:60] == 0.0).all().all()


# ---------------------------------------------------------------------------
# NaN / dead-market tolerance
# ---------------------------------------------------------------------------


def test_constant_price_gives_zero_weights() -> None:
    """sigma = 0 across the whole window → no defined target size → weight = 0."""
    close = _const_close(300)
    w = TSMOMVolTargeted(mom_lookback=20, vol_window=10).target_weights(close)
    assert (w == 0.0).all().all()


def test_leading_nans_do_not_crash() -> None:
    """Mimic a newly-listed asset: first 50 bars are NaN, then a normal series."""
    close = _geometric_close(400, seed=2)
    close.iloc[:50, 0] = np.nan
    w = TSMOMVolTargeted(mom_lookback=20, vol_window=10).target_weights(close)
    # The leading-NaN region must produce zero weight (no position before listing).
    assert (w.iloc[:50] == 0.0).all().all()
    # The tail must be finite (no propagated NaN).
    assert np.isfinite(w.iloc[100:].to_numpy()).all()


def test_two_assets_one_dead_one_live() -> None:
    """Multi-asset panel: a flat asset gets w=0; a normal asset still trades."""
    n = 400
    rng = np.random.default_rng(42)
    log_ret = rng.normal(0.0006, 0.015, n)
    log_ret[0] = 0.0
    live = 100.0 * np.exp(np.cumsum(log_ret))
    close = pd.DataFrame({"DEAD": 100.0, "LIVE": live}, index=_idx(n))
    w = TSMOMVolTargeted(mom_lookback=60, vol_window=20).target_weights(close)
    assert (w["DEAD"] == 0.0).all()
    # Live asset must have *some* non-zero bars after warmup (almost surely
    # given seed; the trailing return is positive somewhere).
    assert (w["LIVE"].iloc[100:] > 0).sum() > 0


# ---------------------------------------------------------------------------
# Causality (lookahead) — truncation invariance
# ---------------------------------------------------------------------------


def test_truncation_invariance() -> None:
    """Weights up to bar T must be identical whether we feed bars[0:T+1] or
    bars[0:N] for any T < N. If they differ, the strategy is using future bars."""
    close = _geometric_close(500, seed=7)
    s = TSMOMVolTargeted(mom_lookback=60, vol_window=20)
    full = s.target_weights(close)
    for cut in (100, 200, 350, 480):
        partial = s.target_weights(close.iloc[:cut])
        pd.testing.assert_frame_equal(
            partial,
            full.iloc[:cut],
            check_exact=False,
            atol=1e-12,
            rtol=1e-12,
        )


def test_future_perturbation_does_not_change_past() -> None:
    """Mutating close[T:] must leave weights[:T] unchanged."""
    close_a = _geometric_close(400, seed=11).copy()
    close_b = close_a.copy()
    close_b.iloc[300:, 0] *= 1.5  # huge perturbation in the future
    s = TSMOMVolTargeted(mom_lookback=60, vol_window=20)
    wa = s.target_weights(close_a)
    wb = s.target_weights(close_b)
    pd.testing.assert_frame_equal(wa.iloc[:300], wb.iloc[:300], check_exact=False, atol=1e-12)


# ---------------------------------------------------------------------------
# Known-result tests against the analytic rule
# ---------------------------------------------------------------------------


def test_strict_uptrend_signal_is_one() -> None:
    """Monotonic uptrend ⇒ trailing return > 0 ⇒ sign signal = 1 after warmup."""
    n = 200
    close = pd.DataFrame({"A": 100 * (1.001 ** np.arange(n))}, index=_idx(n))
    s = TSMOMVolTargeted(mom_lookback=50, vol_window=20, target_vol=0.10)
    w = s.target_weights(close)
    # After warmup (max of both windows), signal is +1 and weight > 0.
    warmup = max(s.mom_lookback, s.vol_window) + 1
    assert (w["A"].iloc[warmup:] > 0).all()


def test_strict_downtrend_zero_weight() -> None:
    """Monotonic downtrend ⇒ trailing return < 0 ⇒ sign signal = 0."""
    n = 200
    close = pd.DataFrame({"A": 100 * (0.999 ** np.arange(n))}, index=_idx(n))
    s = TSMOMVolTargeted(mom_lookback=50, vol_window=20, target_vol=0.10)
    w = s.target_weights(close)
    warmup = max(s.mom_lookback, s.vol_window) + 1
    assert (w["A"].iloc[warmup:] == 0.0).all()


def test_low_vol_asset_gets_higher_weight_than_high_vol() -> None:
    """Two uptrending assets with same drift; the lower-vol one gets more weight."""
    n = 600
    rng = np.random.default_rng(123)
    low_v = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.005, n)))
    high_v = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.020, n)))
    close = pd.DataFrame({"LO": low_v, "HI": high_v}, index=_idx(n))
    s = TSMOMVolTargeted(
        mom_lookback=60, vol_window=30, target_vol=0.10, max_total_weight=10.0
    )  # high total cap so per-asset doesn't bind
    w = s.target_weights(close)
    warmup = 100
    # Average across bars where both signals are +1 (uptrending) for an
    # apples-to-apples comparison.
    both_on = (w["LO"].iloc[warmup:] > 0) & (w["HI"].iloc[warmup:] > 0)
    assert both_on.sum() > 50  # need enough bars
    mean_lo = w["LO"].iloc[warmup:][both_on].mean()
    mean_hi = w["HI"].iloc[warmup:][both_on].mean()
    # 4* vol ratio → ~4* weight ratio (target_vol / sigma).
    assert mean_lo > 3 * mean_hi


def test_total_weight_cap_binds() -> None:
    """Two strongly uptrending low-vol assets together exceed the budget; the
    rescaling must clamp the row sum to exactly max_total_weight."""
    n = 400
    # Two very-low-vol assets each at target_vol/sigma ≈ 0.10/0.04 = 2.5;
    # combined raw weight ≈ 5, must be clipped to 1.0.
    rng = np.random.default_rng(0)
    a = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.003, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.003, n) + 0.0001))
    close = pd.DataFrame({"A": a, "B": b}, index=_idx(n))
    s = TSMOMVolTargeted(mom_lookback=60, vol_window=30, target_vol=0.20, max_total_weight=1.0)
    w = s.target_weights(close)
    warmup = 100
    both_on_rows = w.iloc[warmup:].sum(axis=1) > 0.5
    # When the cap binds, the row should equal exactly 1.0.
    saturated = w.iloc[warmup:][both_on_rows].sum(axis=1)
    assert saturated.max() <= 1.0 + 1e-9
    # And there must be *at least one* such saturated row given the strong
    # vol scaling.
    assert (saturated > 0.999).any()


def test_target_weights_match_analytic_formula_on_uptrend() -> None:
    """Numerical check: weight = target_vol / realized_vol on bars where the
    sign signal is +1 and no cap binds."""
    n = 500
    rng = np.random.default_rng(7)
    # Slight positive drift so trailing return is mostly positive.
    log_ret = rng.normal(0.0008, 0.012, n)
    log_ret[0] = 0.0
    close = pd.DataFrame({"A": 100 * np.exp(np.cumsum(log_ret))}, index=_idx(n))

    mom_lookback, vol_window, target_vol = 60, 30, 0.10
    s = TSMOMVolTargeted(
        mom_lookback=mom_lookback,
        vol_window=vol_window,
        target_vol=target_vol,
        max_total_weight=10.0,  # generous so we observe the unclipped weight
    )
    w = s.target_weights(close)

    log_close = np.log(close)
    log_ret_full = log_close.diff()
    expected_vol = log_ret_full.rolling(vol_window, min_periods=vol_window).std(ddof=0) * np.sqrt(
        252
    )
    sign = ((log_close - log_close.shift(mom_lookback)) > 0).astype(float)
    expected = (sign * target_vol / expected_vol).fillna(0.0)
    expected = expected.where(expected_vol > 0, 0.0)

    warmup = max(mom_lookback, vol_window) + 1
    pd.testing.assert_series_equal(
        w["A"].iloc[warmup:].reset_index(drop=True),
        expected["A"].iloc[warmup:].reset_index(drop=True),
        check_names=False,
        atol=1e-10,
    )
