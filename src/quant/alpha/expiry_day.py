"""Expiry-day close-window flow - US equity monthly options calendar alpha.

Pre-registered hypothesis (qs-16q / Jane Street-migratable kernel): on US equity
**monthly options expiry Fridays** (third Friday), liquid ETFs exhibit a
systematic **close-window** (15:00-16:00 America/New_York) flow / pin effect.
The tradeable claim here is a unit-gross long held only inside that window on
expiry sessions - not a generic intraday reversal.

Family: ``expiry_day_flow``. Distinct from rejected ``intraday_reversal_*``
(which bets open→mark mean-reversion every session). Calendar is pure function
of the date (third Friday); signal uses bar timestamps only - no lookahead.

Live research needs EODHD / fornax 5m bars; without them unit tests + synthetic
eval are the acceptance path (see ``research/pods/podE_expiry_day/``).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

import numpy as np
import pandas as pd

from quant.alpha.base import Factor

FAMILY = "expiry_day_flow"
_ET = "America/New_York"
_QUARTERLY_MONTHS = frozenset({3, 6, 9, 12})


def monthly_option_expiry(year: int, month: int) -> date:
    """US equity / ETF standard monthly options expiry: third Friday of ``month``."""
    if month < 1 or month > 12:
        raise ValueError(f"month must be in 1..12, got {month}")
    # First day of month; walk to first Friday, then +14 days → third Friday.
    d = date(year, month, 1)
    # Monday=0 … Sunday=6; Friday=4
    days_until_friday = (4 - d.weekday()) % 7
    first_friday = d + timedelta(days=days_until_friday)
    return first_friday + timedelta(days=14)


def is_monthly_expiry(d: date) -> bool:
    """True iff ``d`` is that month's standard monthly options expiry Friday."""
    return d == monthly_option_expiry(d.year, d.month)


def is_quarterly_expiry(d: date) -> bool:
    """True iff ``d`` is a quarterly (triple-witching) monthly expiry Friday."""
    return is_monthly_expiry(d) and d.month in _QUARTERLY_MONTHS


def monthly_expiry_dates(
    start: date,
    end: date,
    *,
    quarterly_only: bool = False,
) -> list[date]:
    """Inclusive list of monthly (or quarterly-only) expiry Fridays in ``[start, end]``."""
    if end < start:
        return []
    out: list[date] = []
    y, m = start.year, start.month
    while True:
        exp = monthly_option_expiry(y, m)
        if exp > end:
            break
        if exp >= start and (not quarterly_only or exp.month in _QUARTERLY_MONTHS):
            out.append(exp)
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
        # Safety: stop if we walked past end's month without hitting.
        if date(y, m, 1) > end + timedelta(days=31):
            break
    return out


def meets_cost_wall(expected_gross_bps: float, *, one_way_spread_bps: float) -> bool:
    """Single-trade cost wall: expected gross edge must be >= 2x one-way spread.

    Intraday expiry edges are thin; never relax ``cost_profile`` for small capital.
    """
    if expected_gross_bps < 0 or one_way_spread_bps < 0:
        raise ValueError("bps inputs must be non-negative")
    return float(expected_gross_bps) >= 2.0 * float(one_way_spread_bps)


def _as_utc_index(ts: pd.DatetimeIndex | pd.Series | pd.Index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(ts)
    return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")


def expiry_close_window_mask(
    ts: pd.DatetimeIndex | pd.Series | pd.Index,
    *,
    window_start_hour_et: int = 15,
    window_end_hour_et: int = 16,
) -> pd.Series:
    """Boolean mask: bar sits in the ET close window **and** on a monthly expiry Friday.

    Default window is ``[15:00, 16:00)`` America/New_York (RTH final hour).
    Uses wall-clock fields + calendar only - no prices.
    """
    if not (0 <= window_start_hour_et < window_end_hour_et <= 24):
        raise ValueError("require 0 <= window_start_hour_et < window_end_hour_et <= 24")
    idx = _as_utc_index(ts)
    et = idx.tz_convert(_ET)
    # .date on DatetimeIndex yields ndarray of datetime.date
    dates = et.date
    on_expiry = np.fromiter((is_monthly_expiry(d) for d in dates), dtype=bool, count=len(et))
    in_window = (et.hour >= window_start_hour_et) & (et.hour < window_end_hour_et)
    return pd.Series(on_expiry & in_window, index=idx, name="expiry_close_window")


def expiry_day_signal(
    bars: pd.DataFrame,
    *,
    long_in_window: bool = True,
    window_start_hour_et: int = 15,
    window_end_hour_et: int = 16,
) -> pd.Series:
    """+1 (or -1) inside the expiry close window; 0 elsewhere.

    ``bars`` has columns ``[ts, open, high, low, close, volume]`` or a DatetimeIndex.
    """
    if "ts" in bars.columns:
        ts = pd.DatetimeIndex(bars["ts"])
        index = bars.index
    else:
        ts = pd.DatetimeIndex(bars.index)
        index = bars.index
    mask = expiry_close_window_mask(
        ts,
        window_start_hour_et=window_start_hour_et,
        window_end_hour_et=window_end_hour_et,
    )
    level = 1.0 if long_in_window else -1.0
    values = np.where(mask.to_numpy(), level, 0.0)
    return pd.Series(values, index=index, dtype=np.float64, name=f"{FAMILY}_close")


def expiry_day_weights(
    close: pd.DataFrame,
    *,
    long_in_window: bool = True,
    window_start_hour_et: int = 15,
    window_end_hour_et: int = 16,
) -> pd.DataFrame:
    """(date x asset) equal-weight unit gross on expiry close-window rows; else 0."""
    if close.empty:
        return close.astype(float)
    mask = expiry_close_window_mask(
        close.index,
        window_start_hour_et=window_start_hour_et,
        window_end_hour_et=window_end_hour_et,
    )
    n_assets = close.shape[1]
    if n_assets == 0:
        return close.astype(float)
    level = 1.0 if long_in_window else -1.0
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=np.float64)
    if bool(mask.any()):
        per = level / float(n_assets)
        w.loc[mask.to_numpy()] = per
    return w.where(close.notna(), 0.0)


class ExpiryDayCloseFlow(Factor):
    """Factor ABC wrapper around :func:`expiry_day_signal`."""

    def __init__(
        self,
        *,
        long_in_window: bool = True,
        window_start_hour_et: int = 15,
        window_end_hour_et: int = 16,
    ) -> None:
        self.long_in_window = bool(long_in_window)
        self.window_start_hour_et = int(window_start_hour_et)
        self.window_end_hour_et = int(window_end_hour_et)
        self.name = f"{FAMILY}_close"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return expiry_day_signal(
            bars,
            long_in_window=self.long_in_window,
            window_start_hour_et=self.window_start_hour_et,
            window_end_hour_et=self.window_end_hour_et,
        )


def iter_expiry_fridays(years: Iterable[int], *, quarterly_only: bool = False) -> list[date]:
    """Convenience: all monthly/quarterly expiries across whole calendar years."""
    years = list(years)
    if not years:
        return []
    return monthly_expiry_dates(
        date(min(years), 1, 1),
        date(max(years), 12, 31),
        quarterly_only=quarterly_only,
    )
