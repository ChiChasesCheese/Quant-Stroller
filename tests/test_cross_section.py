"""Market-agnostic cross-sectional factors — write once, run on any UniversePanel's close."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import (
    idiosyncratic_vol,
    low_ivol_long,
    low_vol_long,
)


def test_low_vol_long_holds_the_calmest_long_only() -> None:
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    a = 100 * (1.001 ** np.arange(40))  # steady drift -> low vol
    b = 100 * (1 + 0.05 * ((-1.0) ** np.arange(40)))  # zig-zag -> high vol
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    w = low_vol_long(close, lookback=10, frac=0.5)
    assert (w.to_numpy() >= 0).all()  # long-only, no shorts
    assert w.iloc[-1].sum() == pytest.approx(1.0)  # fully invested
    assert w.iloc[-1]["A"] > w.iloc[-1]["B"]  # the calm name is held over the volatile one


def test_idiosyncratic_vol_shape_and_dtypes() -> None:
    idx = pd.date_range("2024-01-01", periods=80, freq="D", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100.0 * np.cumprod(1 + 0.01 * rng.standard_normal((80, 4)), axis=0),
        index=idx,
        columns=list("ABCD"),
    )
    ivol = idiosyncratic_vol(close, lookback=20)
    assert ivol.shape == close.shape
    assert list(ivol.columns) == list(close.columns)
    # first ``lookback`` rows are NaN by construction (rolling with min_periods)
    assert ivol.iloc[:20].isna().all().all()
    # all subsequent values are non-negative floats
    valid = ivol.iloc[21:]
    assert (valid.to_numpy() >= 0).all()
    assert ivol.dtypes.eq("float64").all()


def test_idiosyncratic_vol_pure_market_move_is_zero() -> None:
    # When every name IS the market (same return series), the residual after
    # regressing on the market is identically zero, so IVOL must be zero too.
    idx = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
    r = 0.01 * np.sin(np.linspace(0, 6, 60))
    px = 100.0 * np.cumprod(1 + r)
    close = pd.DataFrame({"A": px, "B": px, "C": px}, index=idx)
    ivol = idiosyncratic_vol(close, lookback=20).iloc[30:]
    assert (ivol.abs() < 1e-9).all().all()


def test_idiosyncratic_vol_isolates_idio_from_beta() -> None:
    # Build a two-name panel where B moves EXACTLY 2x A. B's total vol is 2x A's,
    # but its return is entirely explained by market beta -> IVOL should be zero
    # for B (as with A, since they're linearly dependent). This distinguishes
    # IVOL from raw total-vol.
    idx = pd.date_range("2024-01-01", periods=80, freq="D", tz="UTC")
    rng = np.random.default_rng(1)
    ra = 0.01 * rng.standard_normal(80)
    rb = 2.0 * ra
    a = 100 * np.cumprod(1 + ra)
    b = 100 * np.cumprod(1 + rb)
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    total_vol = close.pct_change(fill_method=None).rolling(30).std().iloc[40:]
    ivol = idiosyncratic_vol(close, lookback=30).iloc[40:]
    # sanity: raw total vols DIFFER (B is 2x A)
    assert (total_vol["B"] > 1.5 * total_vol["A"]).all()
    # but idiosyncratic vols are ~0 for both (residual is pure noise)
    assert (ivol.abs().to_numpy() < 1e-6).all()


def test_idiosyncratic_vol_no_lookahead() -> None:
    # Truncating the future must not shift a past IVOL value — the property the
    # truncation-invariance gate checks. Compute on the full series and on the
    # series truncated at day 50, then compare the overlap.
    idx = pd.date_range("2024-01-01", periods=80, freq="D", tz="UTC")
    rng = np.random.default_rng(2)
    close = pd.DataFrame(
        100.0 * np.cumprod(1 + 0.01 * rng.standard_normal((80, 3)), axis=0),
        index=idx,
        columns=list("ABC"),
    )
    full = idiosyncratic_vol(close, lookback=20)
    truncated = idiosyncratic_vol(close.iloc[:50], lookback=20)
    common = full.iloc[:50]
    # NaN placement must match, and finite values must match bit-for-bit
    assert common.isna().equals(truncated.isna())
    finite = ~common.isna()
    np.testing.assert_allclose(
        common[finite].to_numpy(dtype=float),
        truncated[finite].to_numpy(dtype=float),
        rtol=0,
        atol=0,
    )


def test_low_ivol_long_prefers_low_idio_and_ignores_pure_beta() -> None:
    # A: steady drift (pure alpha), B: SAME return as the market basket (beta=1,
    # zero idio), C: high-idio noise on top. Expect the ordering to prefer A/B
    # (low IVOL) over C.
    idx = pd.date_range("2024-01-01", periods=80, freq="D", tz="UTC")
    rng = np.random.default_rng(3)
    market_r = 0.005 * rng.standard_normal(80)
    ra = 0.0005 * np.ones(80)  # near-constant drift, tiny idio
    rb = market_r  # pure market
    rc = market_r + 0.03 * rng.standard_normal(80)  # market + huge idio noise
    close = pd.DataFrame(
        {
            "A": 100 * np.cumprod(1 + ra),
            "B": 100 * np.cumprod(1 + rb),
            "C": 100 * np.cumprod(1 + rc),
        },
        index=idx,
    )
    w = low_ivol_long(close, lookback=30, frac=1.0 / 3.0)
    last = w.iloc[-1]
    assert (last >= 0).all()  # long-only
    assert last.sum() == pytest.approx(1.0)  # fully invested
    # C (high-idio) is NEVER the pick — the top-quantile holds A or B
    assert last["C"] == 0.0


def test_low_ivol_long_is_causal_monthly() -> None:
    # A monthly rebalanced long-only holding never uses future info: truncating
    # the panel at day t must not change any weight at date <= t.
    idx = pd.date_range("2024-01-01", periods=120, freq="D", tz="UTC")
    rng = np.random.default_rng(4)
    close = pd.DataFrame(
        100.0 * np.cumprod(1 + 0.01 * rng.standard_normal((120, 5)), axis=0),
        index=idx,
        columns=list("ABCDE"),
    )
    full = low_ivol_long(close, lookback=20, frac=0.4)
    trunc = low_ivol_long(close.iloc[:90], lookback=20, frac=0.4)
    overlap = full.iloc[:90]
    np.testing.assert_allclose(
        overlap.to_numpy(dtype=float),
        trunc.to_numpy(dtype=float),
        rtol=0,
        atol=0,
    )


def test_idiosyncratic_vol_empty_and_all_nan() -> None:
    # Empty panel returns an empty result of the same shape.
    empty = pd.DataFrame({}, index=pd.DatetimeIndex([], tz="UTC"))
    out = idiosyncratic_vol(empty, lookback=10)
    assert out.shape == (0, 0)
    # All-NaN closes propagate to all-NaN ivol (no crashes on divisions).
    idx = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
    nan_close = pd.DataFrame(np.nan, index=idx, columns=["A", "B"])
    out2 = idiosyncratic_vol(nan_close, lookback=10)
    assert out2.isna().all().all()
