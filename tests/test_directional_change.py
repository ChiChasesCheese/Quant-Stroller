from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.directional_change import dc_events, dc_trend, overshoot_ratio


def _series(vals: list[float]) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=len(vals), freq="D", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def test_downturn_event_confirmed_after_theta_drop_from_high() -> None:
    # rises to 110, then drops > 5% from the 110 high -> one confirmed downturn
    p = _series([100, 105, 110, 108, 104, 103])  # 104 = 110*(1-0.0545) crosses 5% at 104.5
    ev = dc_events(p, 0.05)
    assert len(ev) == 1
    e = ev.iloc[0]
    assert e["new_trend"] == -1
    assert e["extreme_price"] == 110.0  # the high before the confirmed reversal
    assert e["confirm_time"] == p.index[4]  # 104 is the first bar < 104.5


def test_alternating_up_down_events() -> None:
    p = _series([100, 110, 104, 100, 96, 106])  # up-high 110, down-low 96, up again
    ev = dc_events(p, 0.05)
    assert list(ev["new_trend"]) == [-1, 1]  # downturn then upturn


def test_dc_trend_is_causal_changes_only_at_confirmation_not_extreme() -> None:
    p = _series([100, 105, 110, 108, 104, 103])
    pos = dc_trend(p, 0.05)
    # before the confirmation bar (index 4) the down-trend is NOT known yet
    assert pos.iloc[2] == 0.0  # at the 110 high, no confirmed reversal -> flat (no lookahead)
    assert pos.iloc[4] == -1.0  # short only once the downturn is confirmed
    assert pos.iloc[5] == -1.0


def test_dc_trend_truncation_invariance() -> None:
    rng = np.random.default_rng(0)
    p = _series(list(100 * np.cumprod(1 + rng.normal(0, 0.01, 300))))
    full = dc_trend(p, 0.02)
    trunc = dc_trend(p.iloc[:200], 0.02)
    # values on shared dates must match — DC trend depends only on the past (causal)
    pd.testing.assert_series_equal(full.iloc[:200], trunc)


def test_overshoot_ratio_is_positive_and_finite() -> None:
    rng = np.random.default_rng(1)
    p = _series(list(100 * np.cumprod(1 + rng.normal(0.0002, 0.01, 2000))))
    r = overshoot_ratio(p, 0.01)
    assert np.isfinite(r) and r > 0
