"""Quote-driven bars — build bars from a book, and *measure* the spread instead of assuming it.

``aggregate.py`` turns a **trade** tape into bars. Some markets have no consolidated tape:
spot FX has no exchange, and a retail/ECN feed publishes bid/ask quotes with no size. For
those, the honest bar is built from the *mid* and carries the *measured* spread alongside,
so a backtest's cost input comes from the same file as its price input.

That coupling is the point. A cost assumption stored in a YAML three directories away drifts
away from the data silently; a ``spread_bps_median`` column next to ``close`` cannot. This
is the same move ``qs-cob4`` made for Deribit options (spread measured off the real chain);
this module is its market-agnostic form, and works for any L1 source — the FX quote feed
here, a crypto book snapshot, anything emitting ``LOB_COLS``.

Two rules carried over from ``aggregate.py``, for the same reasons:

1. **A forming bar is not a bar** — ``drop_partial`` withholds an interval the data does not
   cover to its end.
2. **No synthetic bars** — an interval with no quotes yields no row. In FX this is load
   bearing: the weekend is genuinely closed, and fabricating flat weekend bars is precisely
   how the EODHD archive grew the stale prints that break its autocorrelation structure.

Bars are stamped at their **close** (``(start, end]``), matching ``BAR_COLS`` everywhere else.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from quant.data.tick.aggregate import BAR_COLS, BarFreq

#: Bars plus the microstructure the book knows and a trade tape does not.
#:
#: ``crossed_share`` is not decoration. A crossed quote is dropped from the spread stats
#: (it is a defect, not a negative cost), which means a bar whose quotes are *all* crossed
#: still has perfectly good OHLC and a silently NaN spread. That combination — prices fine,
#: cost gone — is invisible to every downstream consumer that looks at prices. Carrying the
#: rate in the bar makes the hole countable. Found the hard way: HistData's 2007 EURUSD tick
#: files have their bid/ask columns reversed, so 100% of that era read as crossed and an
#: entire decade of measured cost evaporated into NaN without a single error.
QUOTE_BAR_COLS = [
    *BAR_COLS,
    "spread_bps_mean",
    "spread_bps_median",
    "spread_bps_p95",
    "n_quotes",
    "crossed_share",
]

__all__ = ["QUOTE_BAR_COLS", "measured_spread_bps", "quote_bars", "spread_bps"]


def spread_bps(lob: pd.DataFrame) -> pd.Series:
    """Per-quote relative spread in bps of the mid. Crossed/degenerate quotes → NaN."""
    bid = lob["bid_px"].astype(float)
    ask = lob["ask_px"].astype(float)
    mid = (bid + ask) / 2.0
    out = (ask - bid) / mid * 1e4
    # A crossed book (ask < bid) is a feed defect, not a negative cost — drop, don't clip,
    # so it shows up as missing coverage rather than as a suspiciously cheap regime.
    return out.where((out >= 0) & np.isfinite(out))


def quote_bars(
    lob: pd.DataFrame,
    freq: BarFreq = "1min",
    *,
    drop_partial: bool = True,
    price: Literal["mid", "bid", "ask"] = "mid",
) -> pd.DataFrame:
    """Aggregate an L1 quote stream into OHLC bars carrying measured spread stats.

    ``price`` selects the series the OHLC is cut from. ``mid`` is the research default;
    ``bid``/``ask`` exist so an execution study can cut the *side it would actually pay*
    rather than applying a symmetric cost to a mid series — the two are not equivalent when
    the spread itself is time-varying, which is exactly when cost matters most.

    ``volume`` is always 0.0: an L1 quote stream carries no traded size, and the column is
    kept only so these bars are schema-identical to every other bar in the system.
    """
    if lob.empty:
        return _empty()
    q = lob.loc[:, ["ts", "bid_px", "ask_px"]].copy()
    q["ts"] = pd.to_datetime(q["ts"], utc=True)
    q = q.sort_values("ts", kind="stable")
    bid = q["bid_px"].astype(float)
    ask = q["ask_px"].astype(float)
    q["px"] = {"mid": (bid + ask) / 2.0, "bid": bid, "ask": ask}[price]
    q["spr"] = spread_bps(q)
    q["bad"] = q["spr"].isna().astype(float)
    q = q.dropna(subset=["px"])
    if q.empty:
        return _empty()

    delta = pd.Timedelta(freq)
    grouped = q.groupby(q["ts"].dt.floor(delta), sort=True)
    out = pd.DataFrame(
        {
            "open": grouped["px"].first(),
            "high": grouped["px"].max(),
            "low": grouped["px"].min(),
            "close": grouped["px"].last(),
            "volume": 0.0,
            "spread_bps_mean": grouped["spr"].mean(),
            "spread_bps_median": grouped["spr"].median(),
            "spread_bps_p95": grouped["spr"].quantile(0.95),
            "n_quotes": grouped["px"].size().astype("int64"),
            "crossed_share": grouped["bad"].mean(),
        }
    )
    # ts = bucket CLOSE, not its start (repo-wide bar convention).
    out.index = out.index + delta
    out = out.rename_axis("ts").reset_index()
    if drop_partial and len(out):
        last_close = out["ts"].iloc[-1]
        if q["ts"].iloc[-1] < last_close - pd.Timedelta(1, "ns"):
            out = out.iloc[:-1]
    return out.loc[:, QUOTE_BAR_COLS].reset_index(drop=True)


def resample_quote_bars(bars: pd.DataFrame, freq: BarFreq) -> pd.DataFrame:
    """Coarsen quote bars to a wider interval, carrying the spread stats correctly.

    Prices roll up the usual way. The spread does **not**: a plain mean over sub-bars
    weights a quiet minute holding 3 quotes the same as an active one holding 800, which
    systematically understates the cost of trading in liquid conditions and overstates it in
    thin ones. We weight by ``n_quotes``. The p95 cannot be pooled from sub-bar p95s at all,
    so it is reported as the max of them — an upper bound, labelled as such by being the
    only conservative direction available without the raw ticks.
    """
    if bars.empty:
        return _empty()
    b = bars.copy()
    b["ts"] = pd.to_datetime(b["ts"], utc=True)
    delta = pd.Timedelta(freq)
    # Bars are close-stamped, so bucket by the bar's OPEN instant (ts - its own width) to
    # avoid a bar that closes exactly on a boundary landing in the following bucket.
    width = b["ts"].diff().median()
    key = (b["ts"] - width).dt.floor(delta)
    b["_w"] = b["spread_bps_mean"] * b["n_quotes"]
    b["_wm"] = b["spread_bps_median"] * b["n_quotes"]
    b["_wc"] = b.get("crossed_share", 0.0) * b["n_quotes"]
    g = b.groupby(key, sort=True)
    n = g["n_quotes"].sum()
    out = pd.DataFrame(
        {
            "open": g["open"].first(),
            "high": g["high"].max(),
            "low": g["low"].min(),
            "close": g["close"].last(),
            "volume": 0.0,
            "spread_bps_mean": g["_w"].sum() / n,
            "spread_bps_median": g["_wm"].sum() / n,
            "spread_bps_p95": g["spread_bps_p95"].max(),
            "n_quotes": n.astype("int64"),
            "crossed_share": g["_wc"].sum() / n,
        }
    )
    out.index = out.index + delta
    return out.rename_axis("ts").reset_index().loc[:, QUOTE_BAR_COLS]


def measured_spread_bps(
    lob: pd.DataFrame,
    *,
    by: Literal["year", "month", "hour", "dayofweek", "all"] = "year",
) -> pd.DataFrame:
    """Realized spread distribution, grouped — the input to a cost scenario.

    Returns median/mean/p95/p99 bps and quote counts per group. ``hour`` (UTC) is the
    grouping that matters most for FX: the spread during the Tokyo-London gap is multiples
    of the London/New York overlap, so a strategy that trades at a fixed clock time must be
    costed at *that* hour's spread, not at the day's average.
    """
    if lob.empty:
        return pd.DataFrame(
            columns=["group", "n_quotes", "median_bps", "mean_bps", "p95_bps", "p99_bps"]
        )
    ts = pd.to_datetime(lob["ts"], utc=True)
    spr = spread_bps(lob)
    keys = {
        "year": ts.dt.year,
        "month": ts.dt.strftime("%Y-%m"),
        "hour": ts.dt.hour,
        "dayofweek": ts.dt.dayofweek,
        "all": pd.Series(["all"] * len(ts), index=ts.index),
    }[by]
    g = spr.groupby(keys)
    out = pd.DataFrame(
        {
            "n_quotes": g.size().astype("int64"),
            "median_bps": g.median(),
            "mean_bps": g.mean(),
            "p95_bps": g.quantile(0.95),
            "p99_bps": g.quantile(0.99),
        }
    )
    return out.rename_axis("group").reset_index()


def _empty() -> pd.DataFrame:
    out = pd.DataFrame(columns=QUOTE_BAR_COLS)
    return out.astype({"ts": "datetime64[ns, UTC]", "n_quotes": "int64"})
