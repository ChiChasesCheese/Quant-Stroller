"""Shared helpers for pod AP (dividend-month premium): calendar, dividend events, causal signal.

Imported by ``data_gate.py`` (0-trial data gate) and ``eval.py`` (the one pre-registered trial).
Everything here reads through the data layer (``quant.data.raw`` readers, ``ohlcv_panels``);
no vendor path is built in this pod.
"""

from __future__ import annotations

from functools import lru_cache

import exchange_calendars as xcals
import numpy as np
import pandas as pd

# EODHD ``period`` values treated as NON-recurring (special / irregular) cash distributions.
# Fixed from the data gate's period census (results_data_gate.json), before any return is seen.
SPECIAL_PERIODS = frozenset({"Other"})


# ======================================================================== calendar ==
@lru_cache(maxsize=1)
def xnys_sessions() -> pd.DatetimeIndex:
    cal = xcals.get_calendar("XNYS", start="1990-01-01")
    return pd.DatetimeIndex(cal.sessions).tz_localize(None).normalize()


def _naive(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return index.tz_convert(None) if index.tz is not None else index


def sessions_from_month_end(index: pd.DatetimeIndex) -> pd.Series:
    """Sessions of the date's month still to come (0 = last XNYS session of the month).

    Read off the exchange calendar (scheduled in advance), never off the data index, so a row's
    month position does not depend on future bars (truncation-invariant). Non-sessions -> NaN.
    """
    sess = xnys_sessions()
    k = pd.Series(1, index=sess).groupby(sess.to_period("M")).cumcount(ascending=False)
    vals = k.reindex(_naive(index).normalize()).to_numpy(dtype=float)
    return pd.Series(vals, index=index, dtype=float)


def target_month(index: pd.DatetimeIndex) -> pd.PeriodIndex:
    """The month whose book a weight row belongs to.

    The engine lags weights one bar, so the row on the LAST session of month M carries the book
    that earns month M+1's first session; every other row of M carries month M's book.
    """
    k = sessions_from_month_end(index).to_numpy()
    month = _naive(index).to_period("M")
    shift = np.where(k == 0, 1, 0)
    return pd.PeriodIndex([m + int(s) for m, s in zip(month, shift, strict=True)], freq="M")


# ================================================================ dividend events ==
def regular_events(divs: pd.DataFrame) -> pd.DataFrame:
    """Drop the vendor's flagged non-recurring distributions (``SPECIAL_PERIODS``)."""
    if divs.empty:
        return divs
    period = divs["period"].astype("object")
    return divs[~period.isin(SPECIAL_PERIODS)]


def to_sessions(ts: pd.Series, sessions: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Map ex-dates onto the first panel session >= the ex-date (ex-dates are sessions in
    practice; a weekend/holiday stamp rolls forward, never back)."""
    naive = _naive(sessions)
    pos = naive.searchsorted(_naive(pd.DatetimeIndex(ts)).normalize(), side="left")
    pos = pos[pos < len(sessions)]
    return sessions[pos]


def exdiv_panel(
    events: dict[str, pd.DataFrame], index: pd.DatetimeIndex, columns: list[str]
) -> pd.DataFrame:
    """(session x code) count of REGULAR ex-dividend events stamped on that session.

    NOT membership-masked: a dividend paid before a name joined the index is public, PIT-valid
    information (it is knowable at its ex-date, the observation stamp of ``raw_dividends``).
    """
    out = pd.DataFrame(0.0, index=index, columns=columns)
    for code in columns:
        ev = events.get(code)
        if ev is None or ev.empty:
            continue
        ev = regular_events(ev)
        if ev.empty:
            continue
        stamps = to_sessions(ev["ts"], index)
        if len(stamps):
            counts = pd.Series(1.0, index=stamps).groupby(level=0).sum()
            out.loc[counts.index, code] = counts.to_numpy()
    return out


# ======================================================================== signal ==
def monthly_flags(exdiv: pd.DataFrame, months: pd.PeriodIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per TARGET month M: ``predicted`` (a regular ex-date in month M-12) and ``payer`` (>= 1
    regular ex-date in months M-12..M-1). Both use only ex-dates strictly before month M.

    ``months`` are the target months needed; history before the panel start counts as no event
    and ``payer`` needs 12 full months of panel history (NaN before).
    """
    month_of_row = _naive(pd.DatetimeIndex(exdiv.index)).to_period("M")
    mcount = exdiv.groupby(month_of_row).sum()
    full = pd.period_range(mcount.index.min(), max(mcount.index.max(), months.max()), freq="M")
    mcount = mcount.reindex(full).fillna(0.0)
    pred = mcount.shift(12)
    payer = mcount.rolling(12, min_periods=12).sum().shift(1)
    return pred, payer


def book_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """THE pre-registered book (README): dollar-neutral, equal-weight within each leg.

    On the last session of month M-1 (the decision row), among PIT S&P 500 members priced that
    day that are dividend PAYERS (a regular ex-date in the trailing 12 months M-12..M-1):
    long (+0.5 gross) the payers whose predicted ex-month is M (a regular ex-date in M-12),
    short (-0.5 gross) the payers not in their predicted month. The book is fixed at the
    decision row and held through month M; a name that stops printing (left the index /
    delisted) goes to cash for the rest of the month, never re-normalised intra-month.
    """
    close = bundle["close"]
    idx = pd.DatetimeIndex(close.index)
    ex = bundle["exdiv"].reindex(index=idx, columns=close.columns).fillna(0.0)
    k = sessions_from_month_end(idx)
    decision = (k == 0).to_numpy()
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    if decision.any():
        tmon = target_month(idx)
        pred, payer = monthly_flags(ex, tmon)
        d_idx = idx[decision]
        d_t = tmon[decision]
        live = close.loc[d_idx].notna().to_numpy()
        p = pred.reindex(d_t).to_numpy() > 0
        pay = payer.reindex(d_t).to_numpy() > 0  # NaN (no 12m history) -> False
        long = live & pay & p
        short = live & pay & ~p
        n_l = long.sum(axis=1, keepdims=True)
        n_s = short.sum(axis=1, keepdims=True)
        ok = (n_l >= 10) & (n_s >= 10)  # stand down on a thin cross-section
        with np.errstate(invalid="ignore", divide="ignore"):
            wd = np.where(long, 0.5 / n_l, 0.0) - np.where(short, 0.5 / n_s, 0.0)
        wd = np.where(ok, wd, 0.0)
        w.loc[d_idx] = wd
    w = w.ffill().fillna(0.0)
    return w.where(close.notna(), 0.0)
