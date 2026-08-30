"""Point-in-time primitives over the IPO calendar — event age, cohort masking, identity guard.

Everything a post-IPO study needs to turn *(listing events) x (price panel)* into a panel
whose visibility respects what was knowable on each date. Three ideas:

**Event age.** ``age[t, name] = 1`` on the first panel date strictly after the listing, 2 on
the next, and so on — counted in *trading dates of the panel's own index*, not calendar
days, so "one month post-IPO" means 21 bars for every cohort member regardless of holidays.
Age is derived from ``ipo_date`` rather than from the column's first non-null value, because
a panel sliced to a research window would otherwise assign age 1 to a company that listed
years earlier — the single most likely way to accidentally study "old stock, new window".

**Cohort masking.** :func:`cohort_close` blanks every observation outside ``1 <= age <=
max_age``, which is what makes the panel a *young-listings* cross-section instead of the
whole market. It masks generously (default 60 bars) and leaves the tradeable window to the
signal: a panel masked exactly at the exit age has no price on the day *after* the exit, so
the position's last return would silently vanish.

**Identity guard.** A bars vendor keyed by ticker will happily answer with whatever company
holds that ticker now. ``CYT`` returns Cytec Industries (2005-2015) though the 2021 IPO of
that ticker was Cyteir Therapeutics; ``TRON`` returns a 2023 issuer for a 2021 listing.
:func:`first_bar_matches_listing` requires the series to *begin* just after the listing date
and drops the rest. The check reads only bars up to ``ipo_date + tol_days``, i.e. only what
is known by the time the cohort member is first tradeable, so it adds no lookahead.

The selectors return **PIT columns only** — ``delisted`` is a property of the vendor's
snapshot today (see :mod:`quant.data.ipo.source`) and never leaves this seam.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PIT_COLS = ["symbol", "company", "ipo_date", "offer_price"]

#: How long after the listing date the first bar may appear before the series is judged to
#: belong to a different issuer. Two trading days of slack (a Friday listing whose vendor
#: history starts the following Monday is 3 calendar days) plus a holiday's room.
DEFAULT_TOL_DAYS = 6


def listings(records: pd.DataFrame, *, exclude_spacs: bool = True) -> pd.DataFrame:
    """PIT view of the calendar: listing-time columns only, one row per (symbol, ipo_date).

    ``exclude_spacs`` drops blank-check shells via :func:`quant.data.ipo.source.is_spac`
    (name AND $10.00 offer — both known at listing, so the split carries no lookahead).
    """
    from quant.data.ipo.source import is_spac

    if records.empty:
        return records.reindex(columns=PIT_COLS)
    out = records.copy()
    if exclude_spacs:
        out = out[~is_spac(out["company"], out["offer_price"])]
    out = out.sort_values(["ipo_date", "symbol"])
    # A ticker reused by two issuers keeps both rows here; the identity guard is what
    # decides which one (if either) a given price series belongs to.
    return out[PIT_COLS].reset_index(drop=True)


def event_age(index: pd.DatetimeIndex, ipo_dates: pd.Series) -> pd.DataFrame:
    """``(dates x names)`` trading-bar age since listing; NaN on and before the listing date.

    Age 1 = the first panel date strictly after ``ipo_date``. The vendor that serves this
    repo's post-IPO bars omits the listing day itself (see
    :mod:`quant.data.sources.stockanalysis_src`), so age 1 is in practice the first
    *observable* bar — but the definition is anchored on the calendar, not on data
    availability, so a vendor that does carry day 0 would place it at age... 0, and be
    excluded by the ``age >= 1`` masks rather than silently shifting every other age.
    """
    if len(ipo_dates) == 0 or len(index) == 0:
        return pd.DataFrame(index=index, columns=list(ipo_dates.index), dtype="float64")
    idx = pd.DatetimeIndex(index)
    starts = idx.searchsorted(pd.DatetimeIndex(ipo_dates.to_numpy()), side="right")
    positions = np.arange(len(idx), dtype="float64")[:, None]
    age = positions - starts[None, :].astype("float64") + 1.0
    age[age < 1.0] = np.nan
    return pd.DataFrame(age, index=idx, columns=list(ipo_dates.index))


def first_bar_matches_listing(
    close: pd.DataFrame, ipo_dates: pd.Series, *, tol_days: int = DEFAULT_TOL_DAYS
) -> pd.Series:
    """Per-name identity guard: does this price series actually start at that listing?

    True when the first non-null close falls in ``(ipo_date, ipo_date + tol_days]``. A
    series that starts *before* the listing is a previous holder of the ticker; one that
    starts well *after* it is the next holder (or a name whose early history the vendor
    lost — either way it is not the event we meant to study).
    """
    first = close.apply(lambda col: col.first_valid_index())
    first = pd.Series(
        pd.to_datetime(pd.Series(first, index=close.columns), utc=True), index=close.columns
    )
    ipo = pd.to_datetime(ipo_dates.reindex(close.columns), utc=True)
    lag = (first - ipo).dt.days
    return ((lag > 0) & (lag <= tol_days) & first.notna()).rename("identity_ok")


def cohort_close(
    close: pd.DataFrame,
    ipo_dates: pd.Series,
    *,
    max_age: int = 60,
    tol_days: int = DEFAULT_TOL_DAYS,
    apply_guard: bool = True,
) -> pd.DataFrame:
    """The young-listings cross-section: closes with ``1 <= age <= max_age``, else NaN.

    Names failing :func:`first_bar_matches_listing` are dropped entirely (not masked) when
    ``apply_guard`` — a wrong-issuer series has no correct age at all.
    """
    cols = [c for c in close.columns if c in ipo_dates.index]
    panel = close[cols]
    ipo = ipo_dates.reindex(cols)
    if apply_guard:
        keep = first_bar_matches_listing(panel, ipo, tol_days=tol_days)
        panel = panel.loc[:, keep[keep].index]
        ipo = ipo.reindex(panel.columns)
    age = event_age(pd.DatetimeIndex(panel.index), ipo)
    visible = age.notna() & (age <= float(max_age))
    return panel.where(visible)


def listing_intensity(
    ipo_dates: pd.Series, index: pd.DatetimeIndex, *, window_days: int = 90
) -> pd.Series:
    """``(dates,)`` count of listings priced in ``(t - window_days, t)`` — the IPO-window gauge.

    Strictly before ``t``, matching the issuance axis' death line
    (:func:`quant.data.issuance.pit.issuance_intensity`): a company that lists on ``t`` is
    not part of what a trader at ``t``'s close could have counted beforehand. Hot-issuance
    regimes are the classic conditioning variable for post-IPO underperformance, so this is
    the cheap market-state series to interact a cross-sectional signal with.
    """
    out = pd.Series(0.0, index=pd.DatetimeIndex(index), name="listing_intensity")
    if len(ipo_dates) == 0:
        return out
    dates = pd.DatetimeIndex(pd.to_datetime(ipo_dates.to_numpy(), utc=True)).sort_values()
    lo = dates.searchsorted(out.index - pd.Timedelta(days=window_days), side="right")
    hi = dates.searchsorted(out.index, side="left")  # strictly before t
    out.iloc[:] = (hi - lo).astype("float64")
    return out
