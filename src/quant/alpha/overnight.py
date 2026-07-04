"""Overnight / intraday return decomposition — a distinct information channel.

Kelly-Lustig-VanNieuwerburgh 2020 / Bogousslavsky 2021 / Lou-Polk-Skouras 2019 all point at
the same structural fact: the calendar day return splits into two systematically different legs.

    r_overnight_t = open_t / close_{t-1} - 1     # information arriving while the market is closed
    r_intraday_t  = close_t / open_t     - 1     # activity of the regular trading session

The two legs carry different economic signal (announcements/news vs institutional flow) and are
not just noise around one common mean; empirically they have opposite unconditional means for
US stocks (overnight positive, intraday flat/negative) and predict subsequent returns with
opposite signs at short horizons.

This module exposes both series as :class:`~quant.alpha.base.Factor` implementations and the
canonical trailing-window "overnight momentum" / "intraday momentum" cumulants used as signals
in the cross-section. The single-symbol :class:`Factor` seam keeps the same contract used by
:mod:`quant.alpha.price_vol` — a panel-level cross-sectional research script just calls the
underlying return functions column by column and cumulates."""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor


def overnight_return(bars: pd.DataFrame) -> pd.Series:
    """Overnight return series: ``open_t / close_{t-1} - 1``.

    The first bar's overnight return is undefined (there is no prior close), so it is NaN.
    A ``close_{t-1}`` that is <= 0 is treated as missing (NaN) rather than producing a
    poisoned infinity, so a bad prior-close print can't leak into a downstream cumsum."""
    close = bars["close"].astype(float)
    open_ = bars["open"].astype(float)
    prev_close = close.shift(1)
    prev_close = prev_close.where(prev_close > 0)
    return (open_ / prev_close - 1.0).rename("overnight_return")


def intraday_return(bars: pd.DataFrame) -> pd.Series:
    """Intraday session return series: ``close_t / open_t - 1``.

    An ``open_t`` <= 0 (bad print) yields NaN rather than infinity — the same guard as
    :func:`overnight_return`."""
    close = bars["close"].astype(float)
    open_ = bars["open"].astype(float)
    open_pos = open_.where(open_ > 0)
    return (close / open_pos - 1.0).rename("intraday_return")


class OvernightReturn(Factor):
    """Per-bar overnight return exposed as a :class:`Factor` (window-less)."""

    name = "overnight_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return overnight_return(bars)


class IntradayReturn(Factor):
    """Per-bar intraday session return exposed as a :class:`Factor` (window-less)."""

    name = "intraday_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return intraday_return(bars)


class OvernightMomentum(Factor):
    """Trailing sum of overnight returns over ``lookback`` bars.

    A positive value means the symbol has been drifting positively while the market is
    closed — the cross-sectional score used in Kelly-Lustig-VanNieuwerburgh 2020 style
    tests. Strictly backward-looking (rolling sum on the causal ``overnight_return``
    series), so the truncation-invariance gate is satisfied.

    ``min_periods`` defaults to ``lookback`` (the classical strict-window rolling sum);
    passing a smaller value produces earlier — but noisier — starting values."""

    def __init__(self, lookback: int = 20, min_periods: int | None = None) -> None:
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        self.lookback = int(lookback)
        self.min_periods = int(min_periods) if min_periods is not None else self.lookback
        self.name = f"overnight_mom_{self.lookback}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        s = overnight_return(bars)
        return s.rolling(self.lookback, min_periods=self.min_periods).sum()


class IntradayMomentum(Factor):
    """Trailing sum of intraday returns over ``lookback`` bars — the negative control for
    overnight momentum. If overnight and intraday returns carry different information
    (the Kelly-Lustig thesis), this should behave differently, in sign and/or strength,
    as a cross-sectional predictor."""

    def __init__(self, lookback: int = 20, min_periods: int | None = None) -> None:
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        self.lookback = int(lookback)
        self.min_periods = int(min_periods) if min_periods is not None else self.lookback
        self.name = f"intraday_mom_{self.lookback}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        s = intraday_return(bars)
        return s.rolling(self.lookback, min_periods=self.min_periods).sum()


def panel_overnight_returns(open_px: pd.DataFrame, close_px: pd.DataFrame) -> pd.DataFrame:
    """Vectorized panel version of :func:`overnight_return`.

    Both inputs are (date x asset) DataFrames aligned on index and columns. The output has
    the same shape; the first row (no prior close) is NaN. A non-positive prior close is
    masked to NaN so a bad print in one column can't produce an infinity that then leaks
    into a rolling sum on that column."""
    if not open_px.index.equals(close_px.index):
        raise ValueError("open and close panels must share the same index")
    if list(open_px.columns) != list(close_px.columns):
        raise ValueError("open and close panels must share the same columns")
    prev_close = close_px.shift(1)
    prev_close = prev_close.where(prev_close > 0)
    return open_px.astype(float) / prev_close.astype(float) - 1.0


def panel_intraday_returns(open_px: pd.DataFrame, close_px: pd.DataFrame) -> pd.DataFrame:
    """Vectorized panel version of :func:`intraday_return`. Same shape/alignment contract
    as :func:`panel_overnight_returns`."""
    if not open_px.index.equals(close_px.index):
        raise ValueError("open and close panels must share the same index")
    if list(open_px.columns) != list(close_px.columns):
        raise ValueError("open and close panels must share the same columns")
    open_pos = open_px.where(open_px > 0)
    return close_px.astype(float) / open_pos.astype(float) - 1.0


def panel_overnight_momentum(
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    *,
    lookback: int = 20,
    min_periods: int | None = None,
) -> pd.DataFrame:
    """Trailing sum of overnight returns for each column of a (date x asset) panel — the
    cross-sectional score used in overnight-momentum cross-sectional strategies."""
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    mp = int(min_periods) if min_periods is not None else lookback
    r = panel_overnight_returns(open_px, close_px)
    return r.rolling(lookback, min_periods=mp).sum()


def panel_intraday_momentum(
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    *,
    lookback: int = 20,
    min_periods: int | None = None,
) -> pd.DataFrame:
    """Trailing sum of intraday returns per column — the intraday counterpart of
    :func:`panel_overnight_momentum`, kept for negative-control research."""
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    mp = int(min_periods) if min_periods is not None else lookback
    r = panel_intraday_returns(open_px, close_px)
    return r.rolling(lookback, min_periods=mp).sum()


__all__ = [
    "IntradayMomentum",
    "IntradayReturn",
    "OvernightMomentum",
    "OvernightReturn",
    "intraday_return",
    "overnight_return",
    "panel_intraday_momentum",
    "panel_intraday_returns",
    "panel_overnight_momentum",
    "panel_overnight_returns",
]
