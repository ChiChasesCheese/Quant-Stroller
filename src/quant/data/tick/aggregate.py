"""tick → bar aggregation (qs-lve.11): time / tick / volume bars.

The frequency ladder (`docs/architecture/live-and-event-driven.md` §4) needs
minute/second bars built from the tick seam, in the SAME shape as historical bars
(``[ts, open, high, low, close, volume]``, UTC, ascending) so ``session_aware``
research and the event-driven live path consume one schema, not two.

Two honesty rules, both encoded as tests:

1. **A forming bar is not a bar.** ``drop_partial=True`` (default) withholds the
   final bucket unless it actually completed (its time interval elapsed / its tick
   or volume threshold was met). Emitting an in-progress bar as complete is the
   live-path equivalent of lookahead.
2. **No synthetic bars.** An interval with no trades produces no row — we never
   fabricate a flat bar to make the index regular. Downstream that needs a regular
   grid reindexes explicitly (and thereby states the assumption).

Bars are **left-labelled** (``ts`` = start of the bucket), matching the historical
bars convention; a bar is only actionable once the next one starts.
"""

from __future__ import annotations

import pandas as pd

# The canonical bars contract (``quant.data.base.DataSource.fetch_bars``).
BAR_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _empty_bars() -> pd.DataFrame:
    out = pd.DataFrame(columns=BAR_COLS)
    return out.astype({"ts": "datetime64[ns, UTC]"})


def _prepared(ticks: pd.DataFrame) -> pd.DataFrame:
    """Ascending, UTC-normalized copy with just the columns aggregation needs."""
    t = ticks.loc[:, ["ts", "price", "size"]].copy()
    t["ts"] = pd.to_datetime(t["ts"], utc=True)
    t["price"] = t["price"].astype(float)
    t["size"] = t["size"].astype(float)
    return t.sort_values("ts", kind="stable").reset_index(drop=True)


def _ohlcv(group: pd.DataFrame, ts: pd.Timestamp) -> dict[str, float | pd.Timestamp]:
    px = group["price"]
    return {
        "ts": ts,
        "open": float(px.iloc[0]),
        "high": float(px.max()),
        "low": float(px.min()),
        "close": float(px.iloc[-1]),
        "volume": float(group["size"].sum()),
    }


def time_bars(
    ticks: pd.DataFrame, freq: str = "1min", *, drop_partial: bool = True
) -> pd.DataFrame:
    """Aggregate trade prints into fixed-interval OHLCV bars.

    ``freq`` is any pandas offset alias (``"1min"``, ``"1s"``, ``"5min"``…).
    Intervals with no trades are omitted. With ``drop_partial`` the last bucket is
    kept only when the ticks reached its end (i.e. the interval fully elapsed).
    """
    if ticks.empty:
        return _empty_bars()
    t = _prepared(ticks)
    delta = pd.Timedelta(freq)
    buckets = t["ts"].dt.floor(freq)
    rows = [_ohlcv(g, ts) for ts, g in t.groupby(buckets, sort=True)]
    if drop_partial and rows:
        # The final interval is still forming unless a tick landed at/after its end.
        last_start = rows[-1]["ts"]
        assert isinstance(last_start, pd.Timestamp)
        if t["ts"].iloc[-1] < last_start + delta - pd.Timedelta(1, "ns"):
            rows.pop()
    return pd.DataFrame(rows, columns=BAR_COLS) if rows else _empty_bars()


def tick_bars(ticks: pd.DataFrame, n: int, *, drop_partial: bool = True) -> pd.DataFrame:
    """Aggregate every ``n`` trade prints into one bar (activity-clocked sampling)."""
    if n <= 0:
        raise ValueError(f"n must be positive, got {n}")
    if ticks.empty:
        return _empty_bars()
    t = _prepared(ticks)
    rows: list[dict[str, float | pd.Timestamp]] = []
    for start in range(0, len(t), n):
        g = t.iloc[start : start + n]
        if drop_partial and len(g) < n:
            break
        rows.append(_ohlcv(g, g["ts"].iloc[0]))
    return pd.DataFrame(rows, columns=BAR_COLS) if rows else _empty_bars()


def volume_bars(
    ticks: pd.DataFrame, threshold: float, *, drop_partial: bool = True
) -> pd.DataFrame:
    """Close a bar once cumulative traded size reaches ``threshold``.

    Volume-clocked sampling (López de Prado): bars carry more equal information
    content than wall-clock bars when activity is bursty.
    """
    if threshold <= 0:
        raise ValueError(f"threshold must be positive, got {threshold}")
    if ticks.empty:
        return _empty_bars()
    t = _prepared(ticks)
    rows: list[dict[str, float | pd.Timestamp]] = []
    start = 0
    cum = 0.0
    for i, size in enumerate(t["size"].to_numpy()):
        cum += float(size)
        if cum >= threshold:
            g = t.iloc[start : i + 1]
            rows.append(_ohlcv(g, g["ts"].iloc[0]))
            start = i + 1
            cum = 0.0
    if not drop_partial and start < len(t):
        g = t.iloc[start:]
        rows.append(_ohlcv(g, g["ts"].iloc[0]))
    return pd.DataFrame(rows, columns=BAR_COLS) if rows else _empty_bars()
