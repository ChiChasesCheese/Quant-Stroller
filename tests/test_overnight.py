"""Tests for :mod:`quant.alpha.overnight`.

Contract nailed down here: the two return legs must sum to the calendar-day return, the
first bar's overnight return is NaN, non-positive prior closes yield NaN (not infinity),
the rolling sums are strictly backward-looking (truncating future bars must not change
any past value), and the panel and per-symbol versions agree column by column."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import (
    IntradayMomentum,
    IntradayReturn,
    OvernightMomentum,
    OvernightReturn,
    intraday_return,
    overnight_return,
    panel_intraday_momentum,
    panel_intraday_returns,
    panel_overnight_momentum,
    panel_overnight_returns,
)


def _bars(n: int = 30, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, size=n)))
    # overnight ~ +1bp drift, intraday ~ 0 drift, so open sits between prev-close and today-close
    open_ = np.empty(n)
    open_[0] = close[0]
    open_[1:] = close[:-1] * (1.0 + rng.normal(1e-4, 5e-3, size=n - 1))
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0, 5e-3, size=n)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0, 5e-3, size=n)))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1_000_000.0,
        }
    )


# ---------------------- known-input math ----------------------


def test_overnight_return_known_values() -> None:
    """Hand-computed on a 3-bar example. First bar is NaN; subsequent bars equal
    ``open_t / close_{t-1} - 1`` exactly."""
    df = pd.DataFrame(
        {
            "ts": pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC"),
            "open": [100.0, 102.0, 99.0],
            "high": [100.0, 102.0, 99.0],
            "low": [100.0, 102.0, 99.0],
            "close": [101.0, 100.0, 105.0],
            "volume": [1.0, 1.0, 1.0],
        }
    )
    r = overnight_return(df)
    assert np.isnan(r.iloc[0])
    # bar 1: open=102, prev close=101 -> 102/101 - 1
    assert r.iloc[1] == pytest.approx(102.0 / 101.0 - 1.0)
    # bar 2: open=99,  prev close=100 -> 99/100 - 1 = -0.01
    assert r.iloc[2] == pytest.approx(-0.01)


def test_intraday_return_known_values() -> None:
    """``close_t / open_t - 1`` on the same hand example."""
    df = pd.DataFrame(
        {
            "ts": pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC"),
            "open": [100.0, 102.0, 99.0],
            "high": [102.0, 103.0, 106.0],
            "low": [99.0, 99.5, 98.0],
            "close": [101.0, 100.0, 105.0],
            "volume": [1.0, 1.0, 1.0],
        }
    )
    r = intraday_return(df)
    assert r.iloc[0] == pytest.approx(0.01)  # 101/100 - 1
    assert r.iloc[1] == pytest.approx(100.0 / 102.0 - 1.0)
    assert r.iloc[2] == pytest.approx(105.0 / 99.0 - 1.0)


def test_overnight_plus_intraday_equals_close_to_close() -> None:
    """The two legs are a partition of the calendar-day return: reconstructing them via
    ``(1 + o) * (1 + i) - 1`` must equal ``close_t / close_{t-1} - 1``."""
    df = _bars(50, seed=1)
    o = overnight_return(df)
    i = intraday_return(df)
    recon = (1.0 + o) * (1.0 + i) - 1.0
    c2c = df["close"].pct_change()
    # Drop first bar (overnight NaN) and compare — should be numerically identical (float64).
    ok = c2c.iloc[1:].reset_index(drop=True)
    tst = recon.iloc[1:].reset_index(drop=True)
    assert np.allclose(ok.to_numpy(), tst.to_numpy(), rtol=1e-12, atol=1e-14)


# ---------------------- guards and edge cases ----------------------


def test_non_positive_prior_close_yields_nan_not_infinity() -> None:
    """A bad ``close_{t-1}`` (0 or negative) is masked to NaN so it can't leak an infinity
    into a downstream cumsum. Same guard on ``open_t`` for the intraday leg."""
    df = pd.DataFrame(
        {
            "ts": pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC"),
            "open": [100.0, 0.0, 99.0, 101.0],  # bar 1 has bad open
            "high": [100.0, 0.0, 99.0, 101.0],
            "low": [100.0, 0.0, 99.0, 101.0],
            "close": [0.0, 100.0, 100.0, 102.0],  # bar 0 has bad close
            "volume": [1.0, 1.0, 1.0, 1.0],
        }
    )
    o = overnight_return(df)
    i = intraday_return(df)
    assert np.isnan(o.iloc[1])  # prior close is 0 -> masked
    assert np.isnan(i.iloc[1])  # open is 0 -> masked
    assert not np.isinf(o.to_numpy()).any()
    assert not np.isinf(i.to_numpy()).any()


def test_empty_bars_returns_empty_series() -> None:
    empty = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    o = overnight_return(empty)
    i = intraday_return(empty)
    assert len(o) == 0
    assert len(i) == 0


def test_all_nan_close_yields_all_nan() -> None:
    df = pd.DataFrame(
        {
            "ts": pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC"),
            "open": [np.nan] * 5,
            "high": [np.nan] * 5,
            "low": [np.nan] * 5,
            "close": [np.nan] * 5,
            "volume": [1.0] * 5,
        }
    )
    assert overnight_return(df).isna().all()
    assert intraday_return(df).isna().all()


# ---------------------- Factor wrappers ----------------------


def test_factor_wrappers_call_underlying_functions() -> None:
    df = _bars(20)
    assert OvernightReturn()(df).equals(overnight_return(df).rename("overnight_return"))
    assert IntradayReturn()(df).equals(intraday_return(df).rename("intraday_return"))


def test_overnight_momentum_name_and_shape() -> None:
    df = _bars(50, seed=2)
    f = OvernightMomentum(lookback=10)
    s = f(df)
    assert s.name == "overnight_mom_10"
    assert len(s) == len(df)
    # With min_periods == lookback, the first ``lookback-1`` values (after the first NaN
    # from overnight_return) are NaN, then values start to appear.
    non_nan = s.dropna()
    assert len(non_nan) > 0


def test_intraday_momentum_name() -> None:
    f = IntradayMomentum(lookback=15)
    assert f(_bars(50, seed=3)).name == "intraday_mom_15"


def test_momentum_rejects_bad_lookback() -> None:
    with pytest.raises(ValueError):
        OvernightMomentum(lookback=0)
    with pytest.raises(ValueError):
        IntradayMomentum(lookback=-3)


# ---------------------- lookahead / truncation invariance ----------------------


def test_overnight_momentum_is_causal_truncation_invariance() -> None:
    """The critical anti-lookahead property: chopping off future bars must not change any
    past value of the momentum series. If someone accidentally used a centered rolling
    or ``.max()`` over the whole panel, this would fail."""
    df = _bars(80, seed=4)
    f = OvernightMomentum(lookback=20)
    full = f(df).reset_index(drop=True)
    truncated_at = 45
    partial = f(df.iloc[:truncated_at]).reset_index(drop=True)
    # partial must match full on the overlapping prefix
    common = min(len(full), len(partial))
    a = full.iloc[:common].to_numpy()
    b = partial.iloc[:common].to_numpy()
    # NaN==NaN considered equal for this test
    both_nan = np.isnan(a) & np.isnan(b)
    both_ok = (a == b) | both_nan
    assert both_ok.all(), "OvernightMomentum leaked future information into past values"


def test_intraday_momentum_is_causal_truncation_invariance() -> None:
    df = _bars(80, seed=5)
    f = IntradayMomentum(lookback=15)
    full = f(df).reset_index(drop=True)
    partial = f(df.iloc[:40]).reset_index(drop=True)
    common = min(len(full), len(partial))
    a = full.iloc[:common].to_numpy()
    b = partial.iloc[:common].to_numpy()
    both_nan = np.isnan(a) & np.isnan(b)
    assert ((a == b) | both_nan).all()


# ---------------------- panel versions ----------------------


def _panels(n: int = 40, k: int = 4, seed: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(k)]
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, size=(n, k)), axis=0))
    open_ = close.copy()
    # open_t = close_{t-1} * (1 + noise); first bar reuses close as open (arbitrary)
    open_[1:] = close[:-1] * (1.0 + rng.normal(0, 5e-3, size=(n - 1, k)))
    return (
        pd.DataFrame(open_, index=idx, columns=cols),
        pd.DataFrame(close, index=idx, columns=cols),
    )


def test_panel_versions_match_per_symbol_versions() -> None:
    open_p, close_p = _panels(60, k=3, seed=7)
    r_over_panel = panel_overnight_returns(open_p, close_p)
    r_intra_panel = panel_intraday_returns(open_p, close_p)
    for col in open_p.columns:
        # rebuild a per-symbol bars frame that the single-symbol funcs expect
        bars = pd.DataFrame(
            {
                "ts": open_p.index,
                "open": open_p[col].to_numpy(),
                "high": close_p[col].to_numpy(),
                "low": open_p[col].to_numpy(),
                "close": close_p[col].to_numpy(),
                "volume": 1.0,
            }
        )
        r_over_symbol = overnight_return(bars).to_numpy()
        r_intra_symbol = intraday_return(bars).to_numpy()
        col_o = r_over_panel[col].to_numpy()
        col_i = r_intra_panel[col].to_numpy()
        # Compare (NaN==NaN OK)
        assert np.array_equal(col_o, r_over_symbol, equal_nan=True)
        assert np.array_equal(col_i, r_intra_symbol, equal_nan=True)


def test_panel_shape_mismatch_raises() -> None:
    o, c = _panels(20, k=3)
    with pytest.raises(ValueError):
        panel_overnight_returns(o, c.iloc[:-1])  # index mismatch
    with pytest.raises(ValueError):
        panel_overnight_returns(o, c[["S0", "S1"]])  # column mismatch
    with pytest.raises(ValueError):
        panel_intraday_returns(o, c.iloc[:-1])
    with pytest.raises(ValueError):
        panel_intraday_returns(o, c[["S0"]])


def test_panel_momentum_matches_symbol_momentum() -> None:
    open_p, close_p = _panels(80, k=3, seed=8)
    lb = 15
    m_over_panel = panel_overnight_momentum(open_p, close_p, lookback=lb)
    m_intra_panel = panel_intraday_momentum(open_p, close_p, lookback=lb)
    for col in open_p.columns:
        bars = pd.DataFrame(
            {
                "ts": open_p.index,
                "open": open_p[col].to_numpy(),
                "high": close_p[col].to_numpy(),
                "low": open_p[col].to_numpy(),
                "close": close_p[col].to_numpy(),
                "volume": 1.0,
            }
        )
        m_over = OvernightMomentum(lookback=lb)(bars).to_numpy()
        m_intra = IntradayMomentum(lookback=lb)(bars).to_numpy()
        assert np.array_equal(m_over_panel[col].to_numpy(), m_over, equal_nan=True)
        assert np.array_equal(m_intra_panel[col].to_numpy(), m_intra, equal_nan=True)


def test_panel_momentum_causal_truncation_invariance() -> None:
    """Same invariance as the per-symbol version, but applied to the panel path used by
    the cross-sectional research script."""
    open_p, close_p = _panels(80, k=3, seed=9)
    lb = 10
    full = panel_overnight_momentum(open_p, close_p, lookback=lb)
    truncated_at = 50
    partial = panel_overnight_momentum(
        open_p.iloc[:truncated_at], close_p.iloc[:truncated_at], lookback=lb
    )
    a = full.iloc[:truncated_at].to_numpy()
    b = partial.to_numpy()
    both_nan = np.isnan(a) & np.isnan(b)
    assert ((a == b) | both_nan).all()


def test_panel_momentum_rejects_bad_lookback() -> None:
    o, c = _panels(20, k=2)
    with pytest.raises(ValueError):
        panel_overnight_momentum(o, c, lookback=0)
    with pytest.raises(ValueError):
        panel_intraday_momentum(o, c, lookback=-1)
