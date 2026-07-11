"""Contract + causality + edge-case tests for the vol_carry_ts stack.

Two layers:
    - Factors (``VixTermStructureSlope`` / ``VixRollYield``): construction,
      shape, sign convention, contango/backwardation semantics, NaN safety.
    - Strategy (``VolCarryTS``): shape, filter semantics, truncation-invariance
      (no future data leaks through), extremes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vol_carry import VixRollYield, VixTermStructureSlope
from quant.strategy.vol_carry_ts import VolCarryTS


def _bars(
    n: int = 60,
    *,
    vix: float | np.ndarray = 15.0,
    vix3m: float | np.ndarray = 18.0,
) -> pd.DataFrame:
    """Synthetic bar frame with prescribed VIX / VIX3M level series.

    Both scalars are broadcast to length ``n``; arrays must have length ``n``.
    A trivial constant ``close`` column is included (the strategy doesn't
    look at it, but the harness expects it downstream).
    """
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    vix_arr = np.broadcast_to(np.asarray(vix, dtype=float), (n,)).copy()
    vix3m_arr = np.broadcast_to(np.asarray(vix3m, dtype=float), (n,)).copy()
    return pd.DataFrame(
        {
            "ts": idx,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1.0,
            "vix": vix_arr,
            "vix3m": vix3m_arr,
        }
    ).reset_index(drop=True)


# ---------------- VixTermStructureSlope ----------------


def test_ts_slope_contango_greater_than_one() -> None:
    f = VixTermStructureSlope()
    s = f(_bars(30, vix=15.0, vix3m=18.0))
    assert (s.dropna() > 1.0).all()
    assert s.dropna().iloc[-1] == pytest.approx(18.0 / 15.0)


def test_ts_slope_backwardation_less_than_one() -> None:
    f = VixTermStructureSlope()
    s = f(_bars(30, vix=40.0, vix3m=25.0))
    assert (s.dropna() < 1.0).all()


def test_ts_slope_name_and_length() -> None:
    f = VixTermStructureSlope()
    bars = _bars(50)
    s = f(bars)
    assert s.name == "vix_ts_slope"
    assert len(s) == len(bars)


def test_ts_slope_handles_zero_vix_without_inf() -> None:
    bars = _bars(20)
    bars.loc[5, "vix"] = 0.0
    s = VixTermStructureSlope()(bars)
    assert not np.isinf(s).any()
    assert pd.isna(s.iloc[5])


def test_ts_slope_missing_column_raises() -> None:
    bars = _bars(10).drop(columns=["vix3m"])
    with pytest.raises(KeyError):
        VixTermStructureSlope()(bars)


# ---------------- VixRollYield ----------------


def test_roll_yield_negative_under_contango() -> None:
    f = VixRollYield()
    s = f(_bars(30, vix=15.0, vix3m=18.0))
    assert (s.dropna() < 0.0).all()
    # exact: log(15/18) ≈ -0.1823
    assert s.dropna().iloc[-1] == pytest.approx(np.log(15.0 / 18.0))


def test_roll_yield_positive_under_backwardation() -> None:
    f = VixRollYield()
    s = f(_bars(30, vix=40.0, vix3m=25.0))
    assert (s.dropna() > 0.0).all()


def test_roll_yield_name() -> None:
    assert VixRollYield()(_bars(10)).name == "vix_roll_yield"


# ---------------- VolCarryTS strategy ----------------


def test_vol_carry_enters_under_calm_contango() -> None:
    # slope 18/15 = 1.2 > 1.0 (contango), vix 15 < 20 (calm) → should enter once
    s = VolCarryTS(slope_threshold=1.0, vix_max=20.0)
    bars = _bars(40, vix=15.0, vix3m=18.0)
    sig = s.signals(bars)
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0


def test_vol_carry_flat_under_backwardation() -> None:
    # slope 25/40 = 0.625 < 1 → never contango → never enter
    s = VolCarryTS(slope_threshold=1.0, vix_max=20.0)
    bars = _bars(40, vix=40.0, vix3m=25.0)
    sig = s.signals(bars)
    assert sig.long_entries.sum() == 0
    assert sig.long_exits.sum() == 0


def test_vol_carry_flat_under_vol_shock_even_if_contango() -> None:
    # slope 45/40 = 1.125 > 1 (contango), but vix 40 >= vix_max 20 → filter blocks entry.
    s = VolCarryTS(slope_threshold=1.0, vix_max=20.0)
    bars = _bars(40, vix=40.0, vix3m=45.0)
    sig = s.signals(bars)
    assert sig.long_entries.sum() == 0


def test_vol_carry_exits_when_slope_flips() -> None:
    n = 60
    vix = np.full(n, 15.0)
    vix3m = np.full(n, 18.0)
    # Halfway through, term structure inverts (backwardation)
    vix[30:] = 30.0
    vix3m[30:] = 20.0
    bars = _bars(n)
    bars["vix"] = vix
    bars["vix3m"] = vix3m

    sig = VolCarryTS(slope_threshold=1.0, vix_max=25.0).signals(bars)
    # exactly one entry (at start) and exactly one exit (at the flip).
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 1
    # exit happens after the flip (shifted by 1)
    exit_idx = int(sig.long_exits[sig.long_exits].index[0])
    assert exit_idx >= 30


def test_vol_carry_lookahead_truncation_invariance() -> None:
    """Adding future rows must not change the signal at any past bar."""
    rng = np.random.default_rng(0)
    n_long = 120
    vix = 15.0 + rng.normal(0, 2, size=n_long).cumsum() * 0.05
    vix3m = vix + 3.0 + rng.normal(0, 0.5, size=n_long)
    long_bars = _bars(n_long)
    long_bars["vix"] = np.clip(vix, 5.0, 80.0)
    long_bars["vix3m"] = np.clip(vix3m, 5.0, 80.0)

    short_bars = long_bars.iloc[:80].reset_index(drop=True)

    s = VolCarryTS(slope_threshold=1.02, vix_max=25.0)
    sig_long = s.signals(long_bars)
    sig_short = s.signals(short_bars)

    assert (sig_long.long_entries.iloc[:80] == sig_short.long_entries).all()
    assert (sig_long.long_exits.iloc[:80] == sig_short.long_exits).all()


def test_vol_carry_signal_dtype_and_shape() -> None:
    s = VolCarryTS()
    bars = _bars(80)
    sig = s.signals(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)


def test_vol_carry_empty_frame() -> None:
    empty = pd.DataFrame(
        {
            "ts": pd.Series([], dtype="datetime64[ns, UTC]"),
            "open": pd.Series([], dtype=float),
            "high": pd.Series([], dtype=float),
            "low": pd.Series([], dtype=float),
            "close": pd.Series([], dtype=float),
            "volume": pd.Series([], dtype=float),
            "vix": pd.Series([], dtype=float),
            "vix3m": pd.Series([], dtype=float),
        }
    )
    sig = VolCarryTS().signals(empty)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_vol_carry_nan_row_does_not_enter() -> None:
    bars = _bars(20, vix=15.0, vix3m=18.0)
    bars.loc[5, "vix"] = np.nan
    sig = VolCarryTS(slope_threshold=1.0, vix_max=20.0).signals(bars)
    # signal on the NaN bar cannot be True (NaN comparisons return False).
    # Because the shift is 1, that NaN blocks entry at index 6, not 5. Just
    # verify no bogus entry lands on the row-after-NaN.
    assert not bool(sig.long_entries.iloc[6])


def test_vol_carry_vix_max_inf_is_no_op() -> None:
    """With vix_max = +inf, the vol filter is disabled and the strategy runs on slope alone."""
    bars = _bars(30, vix=40.0, vix3m=45.0)
    # vix_max = 20 blocks entry; vix_max = inf allows it.
    sig_blocked = VolCarryTS(slope_threshold=1.0, vix_max=20.0).signals(bars)
    sig_free = VolCarryTS(slope_threshold=1.0, vix_max=float("inf")).signals(bars)
    assert sig_blocked.long_entries.sum() == 0
    assert sig_free.long_entries.sum() == 1


def test_vol_carry_threshold_validation() -> None:
    with pytest.raises(ValueError):
        VolCarryTS(slope_threshold=0.0)
    with pytest.raises(ValueError):
        VolCarryTS(slope_threshold=-1.0)
    with pytest.raises(ValueError):
        VolCarryTS(slope_threshold=float("nan"))
    with pytest.raises(ValueError):
        VolCarryTS(vix_max=0.0)
    with pytest.raises(ValueError):
        VolCarryTS(vix_max=-5.0)


def test_vol_carry_missing_columns_raises() -> None:
    bars = _bars(10).drop(columns=["vix3m"])
    with pytest.raises(KeyError):
        VolCarryTS().signals(bars)
