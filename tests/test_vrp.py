"""Tests for the Variance Risk Premium factor + timing strategy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import VRPFactor
from quant.strategy.vrp_timing import VRPTimingStrategy

# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------


def _synthetic_bars(
    n: int = 500,
    seed: int = 7,
    vix_mean: float = 18.0,
    vix_amp: float = 6.0,
) -> pd.DataFrame:
    """Make a deterministic synthetic OHLCV+VIX frame for tests."""
    rng = np.random.default_rng(seed)
    # Lognormal-ish price walk so VRP signs are non-degenerate.
    daily_logret = rng.normal(loc=0.0003, scale=0.011, size=n)
    close = 100.0 * np.exp(np.cumsum(daily_logret))
    # VIX oscillates so RV and IV decouple over time.
    t = np.arange(n)
    vix = vix_mean + vix_amp * np.sin(2 * np.pi * t / 90) + rng.normal(0, 1.0, n)
    vix = np.clip(vix, 8.0, 80.0)
    ts = pd.date_range("2000-01-03", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": ts,
            "open": close,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": rng.integers(1_000_000, 5_000_000, size=n).astype(float),
            "vix_close": vix,
        }
    )


# ----------------------------------------------------------------------
# VRPFactor
# ----------------------------------------------------------------------


def test_vrp_factor_construction_validates_args() -> None:
    with pytest.raises(ValueError):
        VRPFactor(rv_window=1)
    with pytest.raises(ValueError):
        VRPFactor(periods_per_year=0)
    with pytest.raises(ValueError):
        VRPFactor(vix_column="")


def test_vrp_factor_requires_vix_column() -> None:
    bars = _synthetic_bars(60).drop(columns=["vix_close"])
    f = VRPFactor()
    with pytest.raises(KeyError):
        f.compute(bars)


def test_vrp_factor_shape_and_dtype() -> None:
    bars = _synthetic_bars(120)
    series = VRPFactor(rv_window=21)(bars)
    assert isinstance(series, pd.Series)
    assert len(series) == len(bars)
    assert series.dtype == np.float64
    # First ``rv_window`` bars must be NaN (need rv_window log-returns).
    assert series.iloc[:21].isna().all()
    assert series.iloc[25:].notna().any()


def test_vrp_factor_name_includes_window() -> None:
    f = VRPFactor(rv_window=10)
    assert "10" in f.name


def test_vrp_factor_empty_input() -> None:
    cols = ["ts", "open", "high", "low", "close", "volume", "vix_close"]
    empty = pd.DataFrame({c: pd.Series(dtype=float) for c in cols})
    series = VRPFactor()(empty)
    assert len(series) == 0


def test_vrp_factor_nan_robust() -> None:
    bars = _synthetic_bars(60)
    bars.loc[5:8, "close"] = np.nan
    series = VRPFactor(rv_window=5)(bars)
    # Surrounding NaNs in close should propagate to NaN VRP but not throw.
    assert series.iloc[10:].isna().any()
    assert series.iloc[40:].notna().any()


def test_vrp_factor_math_matches_hand_compute() -> None:
    """Hand-roll VRP for a tiny case and compare."""
    n = 30
    rv_window = 5
    rng = np.random.default_rng(123)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    vix = np.full(n, 20.0)
    bars = pd.DataFrame(
        {
            "ts": pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC"),
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.ones(n),
            "vix_close": vix,
        }
    )

    got = VRPFactor(rv_window=rv_window, periods_per_year=252)(bars)

    logret = np.log(pd.Series(close) / pd.Series(close).shift(1))
    expected_rv = logret.rolling(rv_window).var(ddof=0) * 252
    expected = (20.0 / 100.0) ** 2 - expected_rv

    pd.testing.assert_series_equal(
        got.reset_index(drop=True),
        expected.rename("vrp_5").reset_index(drop=True),
        check_exact=False,
        atol=1e-12,
    )


def test_vrp_factor_no_lookahead_truncation_invariance() -> None:
    """A causal factor cannot let future bars change its early output."""
    full = _synthetic_bars(300)
    truncated = full.iloc[:150].copy()

    f = VRPFactor(rv_window=21)
    full_out = f(full).iloc[:150].reset_index(drop=True)
    trunc_out = f(truncated).reset_index(drop=True)

    pd.testing.assert_series_equal(full_out, trunc_out, check_exact=False, atol=1e-12)


# ----------------------------------------------------------------------
# VRPTimingStrategy
# ----------------------------------------------------------------------


def test_vrp_strategy_construction_validates_args() -> None:
    with pytest.raises(ValueError):
        VRPTimingStrategy(threshold_mode="bogus")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        VRPTimingStrategy(threshold_mode="quantile", quantile_threshold=-0.1)
    with pytest.raises(ValueError):
        VRPTimingStrategy(threshold_mode="quantile", quantile_threshold=1.5)
    with pytest.raises(ValueError):
        VRPTimingStrategy(threshold_window=2)


def test_vrp_strategy_quantile_signal_shape() -> None:
    bars = _synthetic_bars(800)
    strat = VRPTimingStrategy(
        rv_window=21,
        threshold_mode="quantile",
        quantile_threshold=0.25,
        threshold_window=126,
    )
    sig = strat.signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    # At least one entry and at least one exit across this window.
    assert sig.long_entries.sum() >= 1
    assert sig.long_exits.sum() >= 1
    # Entry / exit booleans cannot both be True on the same bar.
    assert not (sig.long_entries & sig.long_exits).any()


def test_vrp_strategy_raw_threshold_zero_alternates() -> None:
    """Raw threshold = 0 should produce *some* alternation between long & flat."""
    bars = _synthetic_bars(500, vix_amp=10.0)
    strat = VRPTimingStrategy(
        rv_window=10,
        threshold_mode="raw",
        raw_threshold=0.0,
    )
    sig = strat.signals(bars)
    n_entries = int(sig.long_entries.sum())
    n_exits = int(sig.long_exits.sum())
    assert n_entries >= 2
    assert n_exits >= 2


def test_vrp_strategy_flat_during_warmup() -> None:
    """No entries should fire while the factor is in its NaN warm-up."""
    bars = _synthetic_bars(500)
    strat = VRPTimingStrategy(
        rv_window=21,
        threshold_mode="quantile",
        quantile_threshold=0.25,
        threshold_window=252,
    )
    sig = strat.signals(bars)
    # Need rv_window + 1 (shift) + threshold_window for the first valid bar.
    warmup_end = 21 + 1 + 252
    assert not sig.long_entries.iloc[: warmup_end - 1].any()


def test_vrp_strategy_no_lookahead_truncation_invariance() -> None:
    """Truncating future bars must not change earlier entry/exit booleans."""
    full = _synthetic_bars(600)
    truncated = full.iloc[:400].copy()

    strat = VRPTimingStrategy(
        rv_window=21,
        threshold_mode="quantile",
        quantile_threshold=0.25,
        threshold_window=126,
    )

    full_sig = strat.signals(full)
    trunc_sig = strat.signals(truncated)

    pd.testing.assert_series_equal(
        full_sig.long_entries.iloc[:400].reset_index(drop=True),
        trunc_sig.long_entries.reset_index(drop=True),
    )
    pd.testing.assert_series_equal(
        full_sig.long_exits.iloc[:400].reset_index(drop=True),
        trunc_sig.long_exits.reset_index(drop=True),
    )
