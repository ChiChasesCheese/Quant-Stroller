"""quant.alpha.expiry_day - US monthly options expiry calendar + close-window signal.

Hermetic (no network). Pins: (1) third-Friday calendar; (2) cost wall gross>=2xspread;
(3) signal only on expiry session close window; (4) no lookahead / truncation invariance.
Family: ``expiry_day_flow`` (distinct from rejected ``intraday_reversal_*``).
"""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from quant.alpha.expiry_day import (
    FAMILY,
    ExpiryDayCloseFlow,
    expiry_close_window_mask,
    expiry_day_signal,
    expiry_day_weights,
    is_monthly_expiry,
    is_quarterly_expiry,
    meets_cost_wall,
    monthly_expiry_dates,
    monthly_option_expiry,
)
from quant.data.quality import Severity
from quant.experiment.gates import truncation_invariance_gate

# --------------------------------------------------------------------------- calendar


def test_monthly_option_expiry_is_third_friday() -> None:
    # Known US equity monthly expiries (third Friday).
    assert monthly_option_expiry(2024, 1) == date(2024, 1, 19)
    assert monthly_option_expiry(2024, 3) == date(2024, 3, 15)  # triple witching
    assert monthly_option_expiry(2025, 6) == date(2025, 6, 20)
    assert monthly_option_expiry(2026, 7) == date(2026, 7, 17)


def test_is_monthly_expiry_and_quarterly() -> None:
    assert is_monthly_expiry(date(2024, 1, 19)) is True
    assert is_monthly_expiry(date(2024, 1, 18)) is False  # Thursday before
    assert is_monthly_expiry(date(2024, 1, 26)) is False  # fourth Friday

    assert is_quarterly_expiry(date(2024, 3, 15)) is True
    assert is_quarterly_expiry(date(2024, 1, 19)) is False  # monthly but not Mar/Jun/Sep/Dec


def test_monthly_expiry_dates_range_inclusive() -> None:
    dates = monthly_expiry_dates(date(2024, 1, 1), date(2024, 4, 30))
    assert dates == [
        date(2024, 1, 19),
        date(2024, 2, 16),
        date(2024, 3, 15),
        date(2024, 4, 19),
    ]
    q_only = monthly_expiry_dates(date(2024, 1, 1), date(2024, 12, 31), quarterly_only=True)
    assert q_only == [
        date(2024, 3, 15),
        date(2024, 6, 21),
        date(2024, 9, 20),
        date(2024, 12, 20),
    ]


# --------------------------------------------------------------------------- cost wall


def test_cost_wall_requires_gross_at_least_2x_spread() -> None:
    assert meets_cost_wall(20.0, one_way_spread_bps=10.0) is True
    assert meets_cost_wall(19.9, one_way_spread_bps=10.0) is False
    with pytest.raises(ValueError):
        meets_cost_wall(-1.0, one_way_spread_bps=10.0)


# --------------------------------------------------------------------------- signal / window


def _et_5m_session(day: date) -> pd.DatetimeIndex:
    """RTH 09:30-16:00 America/New_York as UTC 5m bars (exclusive of 16:00)."""
    start = pd.Timestamp(datetime(day.year, day.month, day.day, 9, 30), tz="America/New_York")
    end = pd.Timestamp(datetime(day.year, day.month, day.day, 16, 0), tz="America/New_York")
    idx = pd.date_range(start, end, freq="5min", inclusive="left")
    return idx.tz_convert("UTC")


def _bars_flat(days: list[date], seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    pieces: list[pd.DatetimeIndex] = [_et_5m_session(d) for d in days]
    idx = pieces[0].append(pieces[1:]) if len(pieces) > 1 else pieces[0]
    n = len(idx)
    close = 100.0 * np.cumprod(1.0 + rng.normal(0.0, 1e-4, size=n))
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": np.maximum(open_, close),
            "low": np.minimum(open_, close),
            "close": close,
            "volume": 1.0,
        },
        index=idx,
    )


def test_close_window_mask_only_on_expiry_final_hour() -> None:
    # 2024-01-19 is monthly expiry; 2024-01-18 is not.
    days = [date(2024, 1, 18), date(2024, 1, 19)]
    bars = _bars_flat(days)
    mask = expiry_close_window_mask(bars.index)
    # Non-expiry Friday: no True.
    non = bars.index.tz_convert("America/New_York").date == date(2024, 1, 18)
    assert not bool(mask.loc[non].any())
    # Expiry: only bars with ET hour >= 15 and < 16.
    exp = bars.index.tz_convert("America/New_York")
    on_exp = pd.Series(exp.date == date(2024, 1, 19), index=bars.index)
    in_window = (exp.hour >= 15) & (exp.hour < 16)
    expected = on_exp & in_window
    pd.testing.assert_series_equal(mask.astype(bool), expected.astype(bool), check_names=False)


def test_expiry_day_signal_zero_outside_window_and_family_name() -> None:
    bars = _bars_flat([date(2024, 1, 19)])
    sig = expiry_day_signal(bars)
    assert FAMILY == "expiry_day_flow"
    assert (sig.loc[~expiry_close_window_mask(bars.index)] == 0.0).all()
    assert (sig.loc[expiry_close_window_mask(bars.index)] == 1.0).all()

    factor = ExpiryDayCloseFlow()
    assert factor.name.startswith(FAMILY)
    pd.testing.assert_series_equal(factor.compute(bars), sig, check_names=False)


def test_expiry_day_weights_equal_weight_on_window() -> None:
    days = [date(2024, 1, 19)]
    bars = _bars_flat(days)
    close = pd.DataFrame({"SPY": bars["close"], "QQQ": bars["close"] * 1.01}, index=bars.index)
    w = expiry_day_weights(close)
    assert list(w.columns) == ["SPY", "QQQ"]
    on = expiry_close_window_mask(close.index)
    assert np.allclose(w.loc[on].sum(axis=1), 1.0)
    assert (w.loc[~on] == 0.0).all().all()


def test_signal_truncation_invariance() -> None:
    bars = _bars_flat([date(2024, 1, 18), date(2024, 1, 19)])
    close = bars["close"].to_frame("SPY")
    bundle = {"close": close}

    clean = truncation_invariance_gate(
        lambda b: expiry_day_weights(b["close"]), bundle, truncate=30
    )
    assert clean.severity is Severity.OK

    def _leaky(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        return c.pct_change(fill_method=None).shift(-1).fillna(0.0)

    leaky = truncation_invariance_gate(_leaky, bundle, truncate=30)
    assert leaky.severity is Severity.FAIL


def test_invalid_month_raises() -> None:
    with pytest.raises(ValueError):
        monthly_option_expiry(2024, 0)
    with pytest.raises(ValueError):
        monthly_option_expiry(2024, 13)
