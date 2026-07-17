"""Contract + causality + edge-case tests for the overnight-anomaly stack.

Two layers:
    - Factor (``OvernightMomentum`` / ``IntradayReturn``): construction,
      shape/dtype, aligns with input, respects window, handles NaN.
    - Strategy (``OvernightAnomaly``): signal shape, truncation-invariance
      (no future data leaks through), extremes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import IntradayReturn, OvernightMomentum
from quant.strategy.overnight_anomaly import OvernightAnomaly


def _bars(
    n: int = 60,
    *,
    overnight_daily: float = 0.001,
    intraday_daily: float = 0.0,
) -> pd.DataFrame:
    """Synthetic OHLC frame with a *known* overnight/intraday decomposition.

    close_t = close_{t-1} * (1 + overnight_daily) * (1 + intraday_daily)
    open_t  = close_{t-1} * (1 + overnight_daily)
    """
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = np.empty(n)
    open_ = np.empty(n)
    close[0] = 100.0
    open_[0] = 100.0
    for i in range(1, n):
        open_[i] = close[i - 1] * (1.0 + overnight_daily)
        close[i] = open_[i] * (1.0 + intraday_daily)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": np.maximum(open_, close),
            "low": np.minimum(open_, close),
            "close": close,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


# ---------------- OvernightMomentum ----------------


def test_overnight_momentum_positive_when_overnight_is_positive() -> None:
    f = OvernightMomentum(window=10)
    s = f(_bars(60, overnight_daily=0.002, intraday_daily=0.0))
    tail = s.dropna().iloc[-1]
    assert tail > 0.0
    # exact: 10 overnight periods of +0.002 sum to ~ 0.02
    assert tail == pytest.approx(0.02, rel=0.05)


def test_overnight_momentum_negative_when_overnight_is_negative() -> None:
    f = OvernightMomentum(window=10)
    s = f(_bars(60, overnight_daily=-0.001, intraday_daily=0.005))
    assert s.dropna().iloc[-1] < 0.0


def test_overnight_momentum_name_and_length() -> None:
    f = OvernightMomentum(window=15)
    bars = _bars(50)
    s = f(bars)
    assert s.name == "overnight_mom_15"
    assert len(s) == len(bars)


def test_overnight_momentum_window_validation() -> None:
    with pytest.raises(ValueError):
        OvernightMomentum(window=0)


def test_overnight_momentum_handles_empty_frame() -> None:
    f = OvernightMomentum(window=10)
    empty = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    s = f(empty)
    assert len(s) == 0


def test_overnight_momentum_nan_first_row() -> None:
    """First row of overnight return is NaN (no prior close)."""
    f = OvernightMomentum(window=5)
    s = f(_bars(20))
    assert pd.isna(s.iloc[0])
    # First non-NaN cannot appear before index 5 (need 5 valid overnight rets,
    # and overnight_ret at index 0 is NaN, so first valid is at index >= 5).
    first_valid = s.first_valid_index()
    assert first_valid is not None and first_valid >= 5


# ---------------- IntradayReturn ----------------


def test_intraday_return_sign_matches_intraday_move() -> None:
    f = IntradayReturn(window=10)
    up = f(_bars(60, overnight_daily=0.0, intraday_daily=0.003))
    down = f(_bars(60, overnight_daily=0.0, intraday_daily=-0.003))
    assert up.dropna().iloc[-1] > 0.0
    assert down.dropna().iloc[-1] < 0.0


def test_intraday_return_zero_when_intraday_flat() -> None:
    f = IntradayReturn(window=10)
    s = f(_bars(60, overnight_daily=0.002, intraday_daily=0.0))
    assert s.dropna().iloc[-1] == pytest.approx(0.0, abs=1e-9)


# ---------------- OvernightAnomaly strategy ----------------


def test_overnight_anomaly_long_when_overnight_persistently_positive() -> None:
    """With uniformly-positive overnight, the strategy should be LONG throughout
    the second half of the series (once the window has filled)."""
    s = OvernightAnomaly(window=10)
    bars = _bars(50, overnight_daily=0.002)
    sig = s.signals(bars)
    # Total long_entries and long_exits should reflect a single long state:
    # one entry (once mom becomes positive) and no exit (mom stays > 0).
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0


def test_overnight_anomaly_flat_when_overnight_persistently_negative() -> None:
    s = OvernightAnomaly(window=10)
    bars = _bars(50, overnight_daily=-0.001, intraday_daily=0.005)
    sig = s.signals(bars)
    # Never enters
    assert sig.long_entries.sum() == 0
    assert sig.long_exits.sum() == 0


def test_overnight_anomaly_signal_dtype_and_shape() -> None:
    s = OvernightAnomaly(window=20)
    bars = _bars(100)
    sig = s.signals(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)


def test_overnight_anomaly_lookahead_truncation_invariance() -> None:
    """Adding more *future* rows must not change the signal at any past bar.

    This is the fundamental no-lookahead invariant. If any downstream stat
    (rolling sum, shift, etc.) accidentally reached forward, we would see the
    signal at time t change when we appended new data.
    """
    long_bars = _bars(80, overnight_daily=0.001, intraday_daily=0.002)
    short_bars = long_bars.iloc[:50].reset_index(drop=True)

    s = OvernightAnomaly(window=15)
    sig_long = s.signals(long_bars)
    sig_short = s.signals(short_bars)

    # First 50 entries must be identical.
    assert (sig_long.long_entries.iloc[:50] == sig_short.long_entries).all()
    assert (sig_long.long_exits.iloc[:50] == sig_short.long_exits).all()


def test_overnight_anomaly_window_validation() -> None:
    with pytest.raises(ValueError):
        OvernightAnomaly(window=1)


def test_overnight_anomaly_positive_frac_validation() -> None:
    with pytest.raises(ValueError):
        OvernightAnomaly(window=20, min_positive_frac=-0.1)
    with pytest.raises(ValueError):
        OvernightAnomaly(window=20, min_positive_frac=1.1)


def test_overnight_anomaly_positive_frac_stricter_than_sum() -> None:
    """A tightened min_positive_frac gate must produce a subset of the base entries."""
    bars = _bars(60, overnight_daily=0.001, intraday_daily=0.0)

    base = OvernightAnomaly(window=15).signals(bars)
    strict = OvernightAnomaly(window=15, min_positive_frac=0.9).signals(bars)

    # Every entry of the strict variant is either an entry of the base OR the
    # base was already in a long state — in either case, base must have been
    # long (or entering) whenever strict is entering. Simpler: base's total
    # long footprint dominates strict's.
    # We express this as: at every bar where strict is entering, base is also
    # either entering or has been long (no exit fired since last entry).
    strict_entries = strict.long_entries.to_numpy()
    base_states = np.zeros(len(bars), dtype=bool)
    st = False
    for i in range(len(bars)):
        if base.long_entries.iloc[i]:
            st = True
        elif base.long_exits.iloc[i]:
            st = False
        base_states[i] = st
    # Where strict enters, base must currently hold or enter on the same bar.
    for i in np.where(strict_entries)[0]:
        assert base_states[i] or bool(base.long_entries.iloc[i])
