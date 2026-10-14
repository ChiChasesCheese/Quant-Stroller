"""Pod AC shared data + signal layer: per-market equity/bond legs and the podZ drift signal.

Used by ``correlation_study.py`` (the admission step) and ``eval.py`` (the gate run). One place
builds the legs, the calendars and the drift, so the study and the gate cannot disagree about
what "the signal" is.

The signal is podZ's (qs-2ytu.5), applied per market on that market's own exchange calendar:

* ``drift_m = [ln EQ - ln BOND](close of k = 6) - [same](last close of month m-1)``, where
  ``k`` = sessions of the month still to come on the market's calendar (0 = month end);
* weight rows ``k = 5..1``: ``w[EQ] = -sign(drift)``, ``w[BOND] = +sign(drift)``; the engine's
  one-bar lag makes the book earn the returns of sessions ``k = 4..0``.

The pre-registered CONTROL replaces ``drift`` with the equity-only month-to-date log return.

Legs (fornax raw SOT, data layer only; see README "Data"):

========  ==========================================  =======================================
market    equity (local currency, total return)       bond (constant-maturity TR from yield)
========  ==========================================  =======================================
US        ``INDX/SP500TR``                            FRED ``DGS10`` (10y; podZ's exact leg)
UK        ``US/EWU`` (adjusted) x ``FOREX/USDGBP``    ``GBOND/UK5Y`` (5y)
CA        ``INDX/TRGSPTSE`` (S&P/TSX TR)              ``GBOND/CA5Y`` (5y)
DE        ``INDX/GDAXI`` (DAX, a performance index)   ``GBOND/DE5Y`` (5y)
JP        ``US/EWJ`` (adjusted) x ``FOREX/USDJPY``    ``GBOND/JP10Y`` (study-only, 2007+)
========  ==========================================  =======================================

5y is the only intl tenor with continuous daily prints from 1996 in all three of UK/CA/DE:
UK10Y/CA10Y/DE10Y start 2006-2010, and UK30Y has a 1,560-day hole (2012-2017).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import exchange_calendars as xcals
import numpy as np
import pandas as pd

SIGNAL_K = 6  # drift read at the close of the 7th-to-last session of the month
HOLD_K = (5, 1)  # weight rows k = 5..1 -> after the engine's 1-bar lag: returns of k = 4..0
CAL_START = "1994-01-01"


@dataclass(frozen=True)
class MarketSpec:
    name: str
    calendar: str
    eq: tuple[str, str]  # (exchange, code) in the raw eod zone
    fx: tuple[str, str] | None  # local-currency units per USD; None = equity already local
    bond: tuple[str, str]  # ("FRED", series) or ("GBOND", code)
    maturity_years: float


MARKETS: dict[str, MarketSpec] = {
    "US": MarketSpec("US", "XNYS", ("INDX", "SP500TR"), None, ("FRED", "DGS10"), 10.0),
    "UK": MarketSpec("UK", "XLON", ("US", "EWU"), ("FOREX", "USDGBP"), ("GBOND", "UK5Y"), 5.0),
    "CA": MarketSpec("CA", "XTSE", ("INDX", "TRGSPTSE"), None, ("GBOND", "CA5Y"), 5.0),
    "DE": MarketSpec("DE", "XETR", ("INDX", "GDAXI"), None, ("GBOND", "DE5Y"), 5.0),
    "JP": MarketSpec("JP", "XTKS", ("US", "EWJ"), ("FOREX", "USDJPY"), ("GBOND", "JP10Y"), 10.0),
}
PRIMARY = ("US", "UK", "CA", "DE")


def eq_col(m: str) -> str:
    return f"{m}_EQ"


def bond_col(m: str) -> str:
    return f"{m}_BOND"


# ============================================================================== calendars ==
@lru_cache(maxsize=8)
def calendar_sessions(cal: str) -> pd.DatetimeIndex:
    start = "1997-01-01" if cal == "XTKS" else CAL_START  # XTKS is not defined before 1997
    c = xcals.get_calendar(cal, start=start)
    return pd.DatetimeIndex(c.sessions).tz_localize(None).normalize()


def _naive(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return (index.tz_convert(None) if index.tz is not None else index).normalize()


def sessions_from_month_end(index: pd.DatetimeIndex, cal: str) -> pd.Series:
    """Sessions of ``cal`` still to come in each date's month (0 = month end); NaN off-calendar.

    Read off the exchange calendar (scheduled in advance), never off the data index, so a
    date's position in its month does not depend on future bars (truncation-invariant).
    """
    sess = calendar_sessions(cal)
    k = pd.Series(1, index=sess).groupby(sess.to_period("M")).cumcount(ascending=False)
    vals = k.reindex(_naive(index)).to_numpy(dtype=float)
    return pd.Series(vals, index=index, dtype=float)


# ================================================================================= signal ==
def month_to_date_move(level: pd.Series, cal: str) -> pd.Series:
    """Per month: ``ln level`` change from the prior month's last close to the k=6 close.

    ``level`` is indexed by the market's own sessions. Indexed by ``Period[M]``; a gap month
    leaves NaN (never a stale start)."""
    idx = pd.DatetimeIndex(level.index)
    k = sessions_from_month_end(idx, cal)
    month = _naive(idx).to_period("M")
    lv = pd.Series(np.log(level.to_numpy(dtype=float)), index=month)
    month_end = lv.groupby(level=0).last()
    sig_px = lv[(k >= SIGNAL_K).to_numpy()].groupby(level=0).last()
    full = pd.period_range(month_end.index.min(), month_end.index.max(), freq="M")
    start_px = month_end.reindex(full).shift(1).reindex(sig_px.index)
    return sig_px - start_px


def market_sessions_frame(close: pd.DataFrame, m: str) -> pd.DataFrame:
    """The market's two legs restricted to its own calendar sessions present in ``close``."""
    cal = MARKETS[m].calendar
    sub = close[[eq_col(m), bond_col(m)]]
    k = sessions_from_month_end(pd.DatetimeIndex(sub.index), cal)
    return sub[k.notna().to_numpy()].dropna()


def market_drift(close: pd.DataFrame, m: str, *, control: bool = False) -> pd.Series:
    """Per-month signal input: equity-minus-bond drift (or, ``control``, equity-only MTD)."""
    sub = market_sessions_frame(close, m)
    cal = MARKETS[m].calendar
    if control:
        return month_to_date_move(sub[eq_col(m)], cal).rename(f"{m}_eq_mtd")
    rel = sub[eq_col(m)] / sub[bond_col(m)]
    return month_to_date_move(rel, cal).rename(f"{m}_drift")


def market_weights(close: pd.DataFrame, m: str, *, control: bool = False) -> pd.DataFrame:
    """Weights for one market on its own sessions, ffilled onto the panel's index.

    On panel dates where this market is closed the position is simply held (its prices are
    carried, so it books 0); no turnover is generated by another market's holiday."""
    sub = market_sessions_frame(close, m)
    cal = MARKETS[m].calendar
    idx = pd.DatetimeIndex(sub.index)
    k = sessions_from_month_end(idx, cal)
    drift = market_drift(close, m, control=control)
    month = _naive(idx).to_period("M")
    d = pd.Series(drift.reindex(month).to_numpy(), index=idx)
    active = (k >= HOLD_K[1]) & (k <= HOLD_K[0])
    s = -np.sign(d).where(active, 0.0).fillna(0.0)
    w = pd.DataFrame({eq_col(m): s, bond_col(m): -s}, index=idx)
    return w.reindex(close.index).ffill().fillna(0.0)


def pooled_weights(
    close: pd.DataFrame, markets: tuple[str, ...], *, control: bool = False
) -> pd.DataFrame:
    """Equal-notional pool: each market's spread book scaled by ``1/len(markets)``."""
    n = len(markets)
    parts = [market_weights(close, m, control=control) / n for m in markets]
    w = pd.concat(parts, axis=1).reindex(columns=close.columns).fillna(0.0)
    return w


def window_events(close: pd.DataFrame, m: str) -> pd.DataFrame:
    """Per-month gross events for one market: window spread x (returns of k=4..0), the drift,
    the equity-only MTD, and both signs. Indexed by ``Period[M]``."""
    sub = market_sessions_frame(close, m)
    cal = MARKETS[m].calendar
    idx = pd.DatetimeIndex(sub.index)
    k = sessions_from_month_end(idx, cal)
    rets = sub.pct_change(fill_method=None)
    month = _naive(idx).to_period("M")
    in_win = ((k >= 0) & (k <= HOLD_K[0] - 1)).to_numpy()
    spread = pd.Series((rets[eq_col(m)] - rets[bond_col(m)]).to_numpy(), index=month)[in_win]
    eq = pd.Series(rets[eq_col(m)].to_numpy(), index=month)[in_win]
    bd = pd.Series(rets[bond_col(m)].to_numpy(), index=month)[in_win]
    out = pd.DataFrame(
        {
            "x": spread.groupby(level=0).sum(min_count=1),
            "x_eq": eq.groupby(level=0).sum(min_count=1),
            "x_bond": bd.groupby(level=0).sum(min_count=1),
        }
    )
    out["drift"] = market_drift(close, m)
    out["eq_mtd"] = market_drift(close, m, control=True)
    out["s"] = -np.sign(out["drift"])
    out["s_ctrl"] = -np.sign(out["eq_mtd"])
    return out.dropna()


# ============================================================================ data loaders ==
def clean_yields(y: pd.Series) -> tuple[pd.Series, dict[str, Any]]:
    """Drop GBOND bad prints (data-only rule, fixed before any signal was computed).

    1. weekend rows (vendor duplicates; no market prints a Saturday yield);
    2. runs of exactly-0.000 prints whose last non-zero print before AND first non-zero print
       after are both ``|y| > 0.10pp``
       (holiday filler — e.g. CA5Y on Canadian holidays; a genuine near-zero yield, as in
       JP/DE 2015-2021, has near-zero neighbours and is kept);
    3. one-day spike-reversals: ``|dy_t| > 0.5pp`` and ``|dy_t+1| > 0.5pp`` with opposite signs
       and ``|y_t+1 - y_t-1| < 0.25pp`` (a print that leaves and returns), applied until none.
    """
    y = y.dropna().astype(float).sort_index()
    n0 = len(y)
    wk = y.index.dayofweek >= 5
    y = y[~wk]
    is0 = y == 0.0
    nz = y.where(~is0)
    zero = is0 & (nz.ffill().abs() > 0.10) & (nz.bfill().abs() > 0.10)
    y = y[~zero]
    spikes: list[str] = []
    while True:
        d = y.diff()
        nxt = d.shift(-1)
        span = (y.shift(-1) - y.shift(1)).abs()
        bad = (d.abs() > 0.5) & (nxt.abs() > 0.5) & (np.sign(d) != np.sign(nxt)) & (span < 0.25)
        if not bool(bad.any()):
            break
        spikes += [str(t.date()) for t in y.index[bad.to_numpy()]]
        y = y[~bad]
    return y, {
        "rows_in": n0,
        "weekend_dropped": int(wk.sum()),
        "exact_zero_dropped": int(zero.sum()),
        "spike_reversals_dropped": spikes,
        "rows_out": len(y),
        "largest_abs_dy_after_pp": {
            str(t.date()): round(float(v), 3) for t, v in y.diff().abs().nlargest(3).items()
        },
    }


def _level_on_sessions(level: pd.Series, sessions: pd.DatetimeIndex) -> pd.Series:
    lv = level.copy()
    lv.index = _naive(pd.DatetimeIndex(lv.index))
    lv = lv[~lv.index.duplicated(keep="last")]
    return lv.reindex(lv.index.union(sessions)).ffill().reindex(sessions)


def load_market(m: str, start: str, end: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """One market's equity + bond TR levels on its own calendar sessions (naive dates)."""
    from quant.data.raw import raw_bars
    from quant.data.raw_carry import cmt_total_return, fred_daily

    spec = MARKETS[m]
    eq = raw_bars(*spec.eq, basis="adjusted")
    if eq.empty:
        raise FileNotFoundError(f"{spec.eq} not in the raw zone — run on fornax")
    eq_s = eq.set_index("ts")["close"].astype(float)
    eq_s = eq_s[eq_s.index.dayofweek < 5]
    diag: dict[str, Any] = {"equity": "/".join(spec.eq), "bond": "/".join(spec.bond)}
    if spec.fx is not None:
        fx = raw_bars(*spec.fx, basis="raw").set_index("ts")["close"].astype(float)
        fx = fx[(fx.index.dayofweek < 5) & (fx > 0)]
        fx_on = fx.reindex(fx.index.union(eq_s.index)).ffill().reindex(eq_s.index)
        eq_s = (eq_s * fx_on).dropna()
        diag["fx"] = "/".join(spec.fx)
    if spec.bond[0] == "FRED":
        y = fred_daily(spec.bond[1])
        clean = {"rows_in": len(y), "note": "FRED H.15, no cleaning needed (podZ)"}
    else:
        y_raw = raw_bars(*spec.bond, basis="raw").set_index("ts")["close"].astype(float)
        y, clean = clean_yields(y_raw)
    if y.empty:
        raise FileNotFoundError(f"{spec.bond} yields missing")
    diag["yield_cleaning"] = clean
    bond_ret = cmt_total_return(y, maturity_years=spec.maturity_years)
    bond_lvl = (1.0 + bond_ret.fillna(0.0)).cumprod()

    sess = calendar_sessions(spec.calendar)
    eq_naive = _naive(pd.DatetimeIndex(eq_s.index))
    bd_naive = _naive(pd.DatetimeIndex(bond_lvl.index))
    lo = max(pd.Timestamp(start), eq_naive.min(), bd_naive.min())
    hi = min(eq_naive.max(), bd_naive.max())
    if end is not None:
        hi = min(hi, pd.Timestamp(end))
    sess = sess[(sess >= lo) & (sess <= hi)]
    frame = pd.DataFrame(
        {
            eq_col(m): _level_on_sessions(eq_s, sess),
            bond_col(m): _level_on_sessions(bond_lvl, sess),
        },
        index=sess,
    ).dropna()
    diag.update(
        {
            "calendar": spec.calendar,
            "span": [str(frame.index.min().date()), str(frame.index.max().date())],
            "n_sessions": len(frame),
            "sessions_without_equity_print": int((~frame.index.isin(eq_naive)).sum()),
            "sessions_without_bond_print": int((~frame.index.isin(bd_naive)).sum()),
        }
    )
    return frame, diag


def build_panel(
    markets: tuple[str, ...], start: str, end: str | None = None
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Union-of-calendars close panel (UTC index); each market's levels carried on its holidays.

    The panel starts at the latest market start so every market is live from row one."""
    frames: dict[str, pd.DataFrame] = {}
    diags: dict[str, Any] = {}
    for m in markets:
        frames[m], diags[m] = load_market(m, start, end)
    close = union_panel(frames)
    diags["panel"] = {
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "n_rows": len(close),
        "years": round((close.index.max() - close.index.min()).days / 365.25, 2),
    }
    return close, diags


def union_panel(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Union-of-calendars panel from per-market frames on their own (naive) sessions.

    Starts at the latest market start and ends at the earliest market end, so every market is
    live on every row; a market's levels are carried on its holidays (it books 0 there)."""
    lo = max(f.index.min() for f in frames.values())
    hi = min(f.index.max() for f in frames.values())
    union = pd.DatetimeIndex(sorted(set().union(*[set(f.index) for f in frames.values()])))
    union = union[(union >= lo) & (union <= hi)]
    cols = [f.reindex(f.index.union(union)).ffill().reindex(union) for f in frames.values()]
    close = pd.concat(cols, axis=1).dropna()
    close.index = pd.DatetimeIndex(close.index).tz_localize("UTC")
    return close
