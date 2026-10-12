"""IBKR raw-zone reader — the ``ib`` vendor backend of the raw → bars → panel pipeline.

Same contract as :mod:`quant.data.raw` (EODHD): the raw is vendor-verbatim parquet under
``<root>/raw/ib/…``, written by ``research/ib_archive.py`` and mirrored to the fornax raw root
(:func:`quant.data.raw.raw_root`); bars are derived here on read. Only the forex tier is
archived so far — IDEALPRO cash pairs, ``forex/<PAIR>/<1d|1h>/<MIDPOINT|BID|ASK>.parquet``,
21 years daily + hourly, three quote fields (2026-08-17 archive; depth measured per pair in
``forex/manifest.json``).

Two vendor facts a reader must not paper over:

* FX has no trades. IB returns ``volume=-1`` / ``barCount=-1`` / ``wap=-1`` for cash pairs;
  bars carry ``volume=0.0`` because ``-1`` is a sentinel, not a quantity, and the bars contract
  says ``[ts, open, high, low, close, volume]`` with a real number in the last slot.
* IB labels intraday bars with the bar **start** (measured 2026-08-19: USDSEK's first hourly
  ``ts`` equals its ``reqHeadTimeStamp`` exactly — a close label would sit one bar later). The
  repo convention (``quant.data.base``, ``test_bar_timestamp_convention``) is ``ts`` = bar
  CLOSE, so hourly bars are shifted **+1h on read**; the raw parquet stays vendor-verbatim.
  Daily bars keep the vendor's date stamp (midnight UTC of the trading day), same as the
  EODHD/raw daily adapters.
* ``MIDPOINT`` is the research series; ``BID``/``ASK`` exist so the spread can be measured
  (:func:`ib_forex_spread`) — the cost input the FX cost profile has been missing.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd

from quant.core.clock import to_utc
from quant.data.base import empty_bars
from quant.data.raw import raw_root

Timeframe = Literal["1d", "1h"]
Field = Literal["MIDPOINT", "BID", "ASK"]
_COLS = ["ts", "open", "high", "low", "close", "volume"]


def ib_forex_root(root: Path | str | None = None) -> Path:
    """``<raw root>/raw/ib/forex``."""
    return raw_root(root) / "raw" / "ib" / "forex"


def ib_forex_pairs(*, root: Path | str | None = None) -> list[str]:
    """Every pair this host has archived (directory listing; empty off-host)."""
    base = ib_forex_root(root)
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and len(p.name) == 6)


def _path(pair: str, timeframe: Timeframe, field: Field, root: Path | str | None) -> Path:
    return ib_forex_root(root) / pair.upper() / timeframe / f"{field}.parquet"


def ib_forex_bars(
    pair: str,
    *,
    timeframe: Timeframe = "1d",
    field: Field = "MIDPOINT",
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """Canonical bars for one IDEALPRO pair from the IB raw (empty frame if not archived)."""
    path = _path(pair, timeframe, field, root)
    if not path.is_file():
        return empty_bars()
    raw = pd.read_parquet(path)
    if raw.empty:
        return empty_bars()
    ts = pd.to_datetime(raw["ts"], utc=True)
    if timeframe == "1h":
        ts = ts + pd.Timedelta(hours=1)  # vendor start-label -> repo close-label (see module doc)
    out = pd.DataFrame({"ts": ts})
    for col in ("open", "high", "low", "close"):
        out[col] = pd.to_numeric(raw[col], errors="coerce")
    vol = pd.to_numeric(raw.get("volume", 0.0), errors="coerce").astype("float64")
    out["volume"] = vol.where(vol >= 0, 0.0).fillna(0.0)
    out = out.dropna(subset=["close"]).drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    if start is not None:
        out = out[out["ts"] >= to_utc(start)]
    if end is not None:
        out = out[out["ts"] <= to_utc(end)]
    return out[_COLS].reset_index(drop=True)


def ib_forex_spread(
    pair: str,
    *,
    timeframe: Timeframe = "1d",
    root: Path | str | None = None,
) -> pd.DataFrame:
    """Per-bar close-to-close spread from the BID and ASK archives: ``[ts, bid, ask, spread_bps]``.

    ``spread_bps = (ask - bid) / mid * 1e4`` on the bar closes; rows present in only one of the
    two archives are dropped rather than filled. Empty frame if either side is missing.
    """
    bid = ib_forex_bars(pair, timeframe=timeframe, field="BID", root=root)
    ask = ib_forex_bars(pair, timeframe=timeframe, field="ASK", root=root)
    if bid.empty or ask.empty:
        return pd.DataFrame(columns=["ts", "bid", "ask", "spread_bps"])
    m = bid[["ts", "close"]].merge(ask[["ts", "close"]], on="ts", suffixes=("_bid", "_ask"))
    mid = (m["close_bid"] + m["close_ask"]) / 2.0
    return pd.DataFrame(
        {
            "ts": m["ts"],
            "bid": m["close_bid"],
            "ask": m["close_ask"],
            "spread_bps": (m["close_ask"] - m["close_bid"]) / mid * 1e4,
        }
    )
