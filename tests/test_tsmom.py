"""Unit tests for TSMomSignal / RealizedVol factors and TimeSeriesMomentum
strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: the weight at bar t never depends on close after t
  - against a hand-constructed price path, the signal value and the
    long-only weight match what the TSMOM definition predicts
  - sanity-checks against literature (vol scaling halves position when
    realized vol doubles, etc.)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.tsmom import RealizedVol, TSMomSignal
from quant.strategy.tsmom import TimeSeriesMomentum


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _close_panel(closes: dict[str, np.ndarray]) -> pd.DataFrame:
    """Build a wide (ts by asset) close panel from a dict of arrays."""
    n = max(len(v) for v in closes.values())
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    out: dict[str, pd.Series] = {}
    for name, arr in closes.items():
        if len(arr) < n:
            arr = np.r_[np.full(n - len(arr), np.nan), arr]
        out[name] = pd.Series(arr.astype(float), index=idx)
    return pd.DataFrame(out)


# -----------------------------  Factor tests  -----------------------------


def test_tsmomsignal_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomSignal(lookback=1)
    with pytest.raises(ValueError):
        TSMomSignal(skip=-1)
    with pytest.raises(ValueError):
        TSMomSignal(lookback=20, skip=20)


def test_tsmomsignal_constant_price_zero_return() -> None:
    """Flat series → 12-1 return is exactly zero, never NaN past warmup."""
    f = TSMomSignal(lookback=50, skip=5)
    s = f(_flat_bars(200))
    assert s.name == "tsmom_50_5"
    # First (lookback) bars are NaN by ``shift(lookback)``.
    assert s.iloc[:50].isna().all()
    # Past warmup, all values exactly zero.
    np.testing.assert_allclose(s.iloc[60:].to_numpy(), 0.0)


def test_tsmomsignal_matches_hand_calc() -> None:
    """For a known price path, the returned cumulative return matches.

    With ``lookback=20, skip=0``, the signal at bar t equals
    ``close[t] / close[t-20] - 1``.
    """
    rng = np.random.default_rng(0)
    n = 60
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    s = TSMomSignal(lookback=20, skip=0)(bars)
    for t in range(20, n):
        expected = close[t] / close[t - 20] - 1.0
        assert s.iloc[t] == pytest.approx(expected, rel=1e-12, abs=1e-12)


def test_tsmomsignal_skip_offsets_window() -> None:
    """With ``skip > 0`` the numerator is ``close[t-skip]``, not ``close[t]``.

    Construct a sharp jump at the last bar that does NOT enter the signal
    when skip == 1, but DOES enter when skip == 0.
    """
    close = np.full(80, 100.0)
    close[-1] = 200.0  # huge end-of-window spike
    bars = _bars_from_close(close)
    no_skip = TSMomSignal(lookback=30, skip=0)(bars).iloc[-1]
    with_skip = TSMomSignal(lookback=30, skip=1)(bars).iloc[-1]
    assert no_skip == pytest.approx(1.0, abs=1e-12)  # 200/100 - 1
    assert with_skip == pytest.approx(0.0, abs=1e-12)  # 100/100 - 1


def test_realizedvol_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        RealizedVol(window=2)
    with pytest.raises(ValueError):
        RealizedVol(periods_per_year=0)


def test_realizedvol_flat_series_is_zero() -> None:
    f = RealizedVol(window=20)
    s = f(_flat_bars(60))
    assert s.name == "rvol_20"
    # First 20 bars NaN (rolling warmup + one for pct_change)
    assert s.iloc[:20].isna().all()
    np.testing.assert_allclose(s.iloc[20:].to_numpy(), 0.0)


def test_realizedvol_scales_with_sqrt_periods() -> None:
    """Doubling periods_per_year scales the output by sqrt(2)."""
    rng = np.random.default_rng(1)
    close = 100 + np.cumsum(rng.normal(0, 1, 200))
    bars = _bars_from_close(close)
    v_252 = RealizedVol(window=30, periods_per_year=252)(bars).iloc[-1]
    v_504 = RealizedVol(window=30, periods_per_year=504)(bars).iloc[-1]
    assert v_504 / v_252 == pytest.approx(np.sqrt(2.0), rel=1e-9)


# ----------------------------  Strategy tests  ----------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TimeSeriesMomentum(lookback=1)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(skip=-1)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(lookback=20, skip=20)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(vol_window=2)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(target_vol=0.0)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(max_leverage=0.0)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(periods_per_year=0)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(rebalance_days=0)


def test_tsmom_short_input_zero_weights() -> None:
    """Series shorter than lookback: weights should be all-zero, same shape."""
    close = _close_panel({"X": np.linspace(100, 110, 30)})
    w = TimeSeriesMomentum(lookback=50, skip=5).target_weights(close)
    assert w.shape == close.shape
    np.testing.assert_allclose(w.to_numpy(), 0.0)


def test_tsmom_long_when_uptrend_flat_when_downtrend() -> None:
    """Sign of weight tracks sign of past 12-1 return."""
    # Build a clean uptrend then a clean downtrend, each long enough for
    # signal warmup.
    up = np.linspace(100, 200, 400)
    down = np.linspace(200, 50, 400)
    close = _close_panel({"X": np.r_[up, down]})
    strat = TimeSeriesMomentum(
        lookback=126, skip=21, vol_window=60, target_vol=0.15, max_leverage=1.0
    )
    w = strat.target_weights(close)["X"]
    # During the well-established uptrend (≈ bar 200): long.
    assert (w.iloc[200:380] > 0).mean() > 0.95
    # Deep into the downtrend (≈ bar 700) after warmup: flat.
    assert (w.iloc[700:800] == 0).mean() > 0.95


def test_tsmom_no_vol_scaling_when_disabled() -> None:
    """With vol_window=None the weight is 0 or 1 (single-asset, long-only)."""
    up = np.linspace(100, 200, 400)
    close = _close_panel({"X": up})
    strat = TimeSeriesMomentum(lookback=100, skip=10, vol_window=None)
    w = strat.target_weights(close)["X"]
    # Past warmup, sign is always positive → weight is exactly 1.
    np.testing.assert_allclose(w.iloc[150:].to_numpy(), 1.0)


def test_tsmom_vol_scaling_halves_position_when_vol_doubles() -> None:
    """If realized vol doubles, position should approximately halve.

    Construct two series with the same SIGN of past return but different
    realized vols, and verify the vol-scaled weight is roughly inversely
    proportional.
    """
    rng = np.random.default_rng(2)
    n = 400
    # Both end with about the same cumulative drift sign (positive),
    # but second has 2x daily return noise → ~2x realized vol.
    base = rng.normal(0.001, 0.005, n)
    s1 = 100 * np.exp(np.cumsum(base))
    s2 = 100 * np.exp(np.cumsum(np.r_[base[: n // 2], base[n // 2 :] * 2.0]))
    close = _close_panel({"A": s1, "B": s2})
    strat = TimeSeriesMomentum(
        lookback=100, skip=10, vol_window=30, target_vol=0.20, max_leverage=10.0
    )
    w = strat.target_weights(close)
    # Look at the LAST bars where both have a positive signal.
    sig_a = w["A"].iloc[-30:]
    sig_b = w["B"].iloc[-30:]
    assert (sig_a > 0).all()
    assert (sig_b > 0).all()
    # B's vol is about 2x A's, so B's per-asset scale before the equal-risk
    # divisor should be about A's / 2. After equal-risk (divide by 2 active
    # assets) the ratio is preserved.
    ratio = float(sig_b.mean() / sig_a.mean())
    assert 0.3 < ratio < 0.8


def test_tsmom_max_leverage_caps_row_sum() -> None:
    """Row weights never exceed max_leverage even with very low vol."""
    # Very stable + drifting up → very low realized vol, strong positive
    # signal → scale wants to blow up.
    close = _close_panel({"X": 100 * np.exp(np.linspace(0, 0.3, 800) / 800)})
    strat = TimeSeriesMomentum(
        lookback=200, skip=20, vol_window=60, target_vol=0.30, max_leverage=1.0
    )
    w = strat.target_weights(close)
    row_sum = w.sum(axis=1)
    assert (row_sum <= 1.0 + 1e-9).all()


def test_tsmom_handles_leading_nan_assets() -> None:
    """Assets that begin part-way through (leading NaNs) must not crash and
    must not contribute weight during their NaN region."""
    rng = np.random.default_rng(3)
    n = 600
    # Asset A: full history
    a = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n)))
    # Asset B: starts 200 bars in
    b = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n - 200)))
    close = _close_panel({"A": a, "B": b})
    strat = TimeSeriesMomentum(lookback=126, skip=21, vol_window=60)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    # B's weight is exactly zero where close[B] is NaN.
    assert (w["B"].iloc[:200] == 0).all()


def test_tsmom_no_lookahead_truncation_invariance() -> None:
    """Causality: weights at any bar t are invariant to data after t."""
    rng = np.random.default_rng(4)
    n = 800
    close_arr = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n)))
    close_full = _close_panel({"X": close_arr})
    close_short = close_full.iloc[:600]

    strat = TimeSeriesMomentum(lookback=126, skip=21, vol_window=60)
    w_full = strat.target_weights(close_full)
    w_short = strat.target_weights(close_short)

    pd.testing.assert_series_equal(
        w_full["X"].iloc[:600].reset_index(drop=True),
        w_short["X"].reset_index(drop=True),
        check_names=False,
    )


def test_tsmom_equal_risk_across_active_longs() -> None:
    """Two assets both long with identical vol → equal weights summing to <=1."""
    n = 600
    rng = np.random.default_rng(5)
    # Two assets, both up-trending, statistically the same noise.
    drift = 0.0005
    sig = 0.01
    a = 100 * np.exp(np.cumsum(rng.normal(drift, sig, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(drift, sig, n)))
    close = _close_panel({"A": a, "B": b})
    strat = TimeSeriesMomentum(
        lookback=126, skip=21, vol_window=60, target_vol=0.10, max_leverage=1.0
    )
    w = strat.target_weights(close)
    # In the second half, both should have positive signals most of the time.
    longs_a = (w["A"].iloc[300:] > 0).sum()
    longs_b = (w["B"].iloc[300:] > 0).sum()
    assert longs_a > 100 and longs_b > 100
    # When both are long, weights should be roughly equal (within 25%) per
    # asset because the noise is iid → ~equal vol → ~equal scale.
    both_long = (w["A"] > 0) & (w["B"] > 0)
    a_mean = float(w.loc[both_long, "A"].mean())
    b_mean = float(w.loc[both_long, "B"].mean())
    assert 0.75 < a_mean / b_mean < 1.33


def test_tsmom_rebalance_days_keeps_weights_constant() -> None:
    """With rebalance_days > 1, weights between rebalance dates are constant
    (ffill semantics)."""
    rng = np.random.default_rng(6)
    n = 400
    close_arr = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n)))
    close = _close_panel({"X": close_arr})
    strat = TimeSeriesMomentum(
        lookback=100, skip=10, vol_window=30, target_vol=0.15, rebalance_days=21
    )
    w = strat.target_weights(close)["X"]
    # Pick a window past warmup and check it's piecewise-constant within
    # each 21-bar block.
    block = w.iloc[200:221]
    unique = block.dropna().unique()
    # Allow up to two distinct values per block (the rebalance bar may be
    # exactly the block boundary depending on alignment).
    assert len(unique) <= 2


def test_tsmom_runs_under_portfolio_engine() -> None:
    """Smoke test through the full multi-asset backtest pipeline."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(7)
    n = 800
    a = 100 * np.exp(np.cumsum(rng.normal(0.0006, 0.012, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.020, n)))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    strat = TimeSeriesMomentum(
        lookback=126, skip=21, vol_window=60, target_vol=0.15, rebalance_days=5
    )
    weights = strat.target_weights(close)
    engine = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252)
    res = engine.run(close, weights)
    assert len(res.equity) == n
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in res.summary()
        assert np.isfinite(res.summary()[key])
