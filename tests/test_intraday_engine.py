"""IntradaySessionEngine: don't bridge non-trading gaps; else mirror VectorEngine."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.intraday_engine import IntradaySessionEngine, session_returns


def test_session_returns_masks_overnight_gap() -> None:
    # two 3-minute "sessions" with an overnight gap between them
    idx = pd.to_datetime(
        [
            "2024-06-25 13:30",
            "2024-06-25 13:31",
            "2024-06-25 13:32",  # session 1
            "2024-06-26 13:30",
            "2024-06-26 13:31",
            "2024-06-26 13:32",  # session 2 (next day)
        ],
        utc=True,
    )
    close = pd.DataFrame({"X": [100.0, 101.0, 102.0, 110.0, 111.0, 112.0]}, index=idx)
    r = session_returns(close)["X"].tolist()
    # intra-session returns kept; the 102 -> 110 overnight jump is masked to 0
    assert r[1] != 0 and r[2] != 0 and r[4] != 0 and r[5] != 0
    assert r[3] == 0.0  # cross-session return zeroed
    assert r[0] == 0.0  # first bar has no prior return


def test_session_returns_continuous_no_mask() -> None:
    idx = pd.date_range("2024-06-25 00:00", periods=100, freq="1min", tz="UTC")
    close = pd.DataFrame({"X": 100 + np.arange(100, dtype=float)}, index=idx)
    r = session_returns(close)
    naive = close.pct_change(fill_method=None).fillna(0.0)
    # continuous index -> nothing masked beyond the first NaN
    pd.testing.assert_frame_equal(r, naive)


def _signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return (c.pct_change(fill_method=None) < 0).astype(float)  # naive 1-bar reversal


def test_engine_matches_vector_when_no_gaps() -> None:
    idx = pd.date_range("2024-06-25 00:00", periods=400, freq="1min", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        {
            "A": 100 + np.cumsum(rng.normal(0, 0.1, 400)),
            "B": 100 + np.cumsum(rng.normal(0, 0.1, 400)),
        },
        index=idx,
    )
    bundle = {"close": close}
    vec, _, _ = VectorEngine().oos_returns(_signal, bundle, n_folds=4, embargo=5, fee=0.0)
    intr, _, _ = IntradaySessionEngine().oos_returns(_signal, bundle, n_folds=4, embargo=5, fee=0.0)
    pd.testing.assert_series_equal(vec, intr)


def test_engine_differs_from_vector_across_gap() -> None:
    # build a series with a big overnight jump; the naive engine books it, the
    # session engine masks it -> different OOS returns.
    n = 200
    idx = pd.DatetimeIndex(
        list(pd.date_range("2024-06-25 13:30", periods=n // 2, freq="1min", tz="UTC"))
        + list(pd.date_range("2024-06-26 13:30", periods=n // 2, freq="1min", tz="UTC"))
    )
    rng = np.random.default_rng(1)
    base = 100 + np.cumsum(rng.normal(0, 0.05, n))
    base[n // 2 :] += 20.0  # overnight jump up
    close = pd.DataFrame({"A": base, "B": base[::-1].copy()}, index=idx)
    bundle = {"close": close}
    vec, _, _ = VectorEngine().oos_returns(_signal, bundle, n_folds=4, embargo=5, fee=0.0)
    intr, _, _ = IntradaySessionEngine().oos_returns(_signal, bundle, n_folds=4, embargo=5, fee=0.0)
    assert not np.allclose(vec.to_numpy(), intr.to_numpy())
