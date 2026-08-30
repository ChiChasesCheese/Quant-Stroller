"""Fundamental *event* signals: seasonal SUE and its point-in-time daily panel.

The cross-sectional factors in :mod:`quant.alpha.cross_section` read a price panel; this module is
their fundamental twin — it turns a long-format fundamentals record frame
(:data:`quant.data.fundamentals.base.RECORD_COLS`, from the EDGAR bulk path) into an *event*
stream and then a strictly-causal (date x ticker) panel a cross-sectional book can trade.

The one signal here is the Foster-Olsen-Shevlin (1984) **seasonal-random-walk SUE** — the
post-earnings-announcement-drift surprise that needs *no* analyst forecast: the naive expectation
for this quarter's earnings is the same quarter a year ago, and the standardized surprise is
``(NI_q - NI_{q-4}) / std(last N seasonal surprises)``. It is computed on the FIRST public print
of each period (``pit.first_announced``) and anchored to that print's ``filed_date`` — a
restatement is a new row and never rewrites history.

These functions used to live inline in ``research/edgar_bulk_pead.py``; promoting them here gives a
zero-network unit-test surface for the two things that are easy to get wrong (the seasonal
difference / standardization, and the PIT visibility-from-``filed_date`` + staleness expiry) and
lets more than one experiment reuse the exact same SUE construction.
"""

from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.pit import first_announced, select_duration

# NetIncome is the flow concept the SUE is built from (EDGAR bulk canonical concept name).
NETINCOME = "NetIncome"


def seasonal_sue(
    records: pd.DataFrame,
    tickers: list[str] | None = None,
    *,
    concept: str = NETINCOME,
    min_days: int = 80,
    max_days: int = 100,
    seasonal_days: int = 365,
    tolerance_days: int = 50,
    std_window: int = 8,
    std_min_periods: int = 4,
) -> pd.DataFrame:
    """First-print quarterly ``concept`` -> standardized unexpected earnings, one row per event.

    For each ticker the quarterly (``[min_days, max_days]`` duration) first prints are ordered by
    period; the naive seasonal expectation for a period is the value of the period ~``seasonal_days``
    earlier (matched with ``merge_asof`` nearest, within ``tolerance_days``). The surprise
    ``value - expectation`` is standardized by the trailing rolling std of the last ``std_window``
    surprises (``std_min_periods`` minimum) — so big and small filers are comparable. Returns
    columns ``[ticker, filed_date, sue]`` (NaN surprises / std dropped), anchored to the first
    print's ``filed_date`` (the PIT instant).
    """
    empty = pd.DataFrame(columns=["ticker", "filed_date", "sue"])
    ni = records[records["concept"] == concept]
    if tickers is not None:
        ni = ni[ni["ticker"].isin(set(tickers))]
    if ni.empty:
        return empty
    quarterly = first_announced(select_duration(ni, min_days=min_days, max_days=max_days))
    frames: list[pd.DataFrame] = []
    for _ticker, g in quarterly.groupby("ticker"):
        g = g.sort_values("period_end").reset_index(drop=True)
        prior = g[["period_end", "value"]].rename(columns={"period_end": "pe", "value": "v_prior"})
        prior["key"] = prior["pe"] + pd.Timedelta(days=seasonal_days)
        m = pd.merge_asof(
            g,
            prior.sort_values("key")[["key", "v_prior"]],
            left_on="period_end",
            right_on="key",
            direction="nearest",
            tolerance=pd.Timedelta(days=tolerance_days),
        )
        surprise = m["value"] - m["v_prior"]
        m["sue"] = surprise / surprise.rolling(std_window, min_periods=std_min_periods).std()
        frames.append(m[["ticker", "filed_date", "sue"]].dropna())
    if not frames:
        return pd.DataFrame(columns=["ticker", "filed_date", "sue"])
    return pd.concat(frames, ignore_index=True)


def pit_event_panel(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    value_col: str = "sue",
    stale_days: int = 120,
) -> pd.DataFrame:
    """(date x ticker) PIT panel: each event visible from its ``filed_date``, expiring when stale.

    The death line: an event dated ``d`` becomes visible from ``d`` (forward-filled) and no earlier,
    so no future filing can leak into an earlier date. A name whose most recent filing is older than
    ``stale_days`` reads NaN — a delisted / stopped-reporting company's stale earnings surprise is
    not a live signal. ``events`` has columns ``[ticker, filed_date, <value_col>]``.
    """
    cols: dict[str, pd.Series] = {}
    for ticker, g in events.groupby("ticker"):
        s = pd.Series(g[value_col].to_numpy(), index=pd.DatetimeIndex(g["filed_date"]))
        s = s[~s.index.duplicated(keep="last")].sort_index()
        filed = pd.Series(s.index, index=s.index)
        idx = s.index.union(dates)
        val = s.reindex(idx).ffill().reindex(dates)
        last_filed = filed.reindex(idx).ffill().reindex(dates)
        age = (pd.Series(dates, index=dates) - last_filed).dt.days
        cols[str(ticker)] = val.where(age <= stale_days)
    if not cols:
        return pd.DataFrame(index=dates)
    return pd.DataFrame(cols, index=dates)[sorted(cols)]


def monthly_freeze(panel: pd.DataFrame) -> pd.DataFrame:
    """Freeze ``panel`` at each month's first trading day, held (ffill) within the month.

    A monthly-rebalanced book only acts on month starts; freezing the daily PIT panel to the first
    trading day of the month means an intra-month filing is not traded until the next rebalance —
    matching the trading cadence and removing intra-month look-ahead ambiguity."""
    idx = panel.index
    # to_period on a tz-aware index warns (drops tz); strip tz for the month grouping only.
    naive = idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx
    first_days = idx[~naive.to_period("M").duplicated()]  # first trading day of each month
    return panel.reindex(first_days).reindex(panel.index).ffill()
