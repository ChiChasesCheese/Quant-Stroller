"""Contract + causality + edge-case tests for the overnight-anomaly Factor pair.

Covers ``OvernightMomentum`` / ``IntradayReturn``: construction, shape/dtype, aligns with
input, respects window, handles NaN.

The ``OvernightAnomaly`` Strategy that used to live alongside these Factors moved to
``research/strategies/overnight_anomaly.py`` (qs-6yyk.14, 0 production callers) -- research
code is untested by convention, so its tests moved with it (deleted here, not mirrored).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import IntradayReturn, OvernightMomentum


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
