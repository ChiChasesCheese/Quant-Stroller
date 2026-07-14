"""SplicedCnSource — THE single A-share bars seam: frozen jqdata history + AkShare fresh tail.

The one place the two CN vendors are chained. Every consumer (cn_panel, the paper-track, run_experiment,
the guidance-PEAD sleeve) reads *seamless* bars from this one DataSource; the two underlying vendors
(licensed-but-frozen jqdata, free-but-live AkShare) are invisible below it. This is deliberate: if
research scripts each ``concat`` jqdata and akshare themselves, one of them eventually splices on the
wrong (mismatched adjustment) basis and fabricates alpha. Splicing lives here, once.

``fetch_bars`` reads the jqdata skeleton (:class:`CNStockSource`, ``pre_close`` total-return) up to its
frozen last bar, then — only when the requested window extends past the freeze — fetches the AkShare hfq
increment from a few days *before* the freeze (so a common rebase anchor exists) and hands both to
:func:`quant.data.cn_splice.splice_bars`. That rebase is return-invariant (a scalar on the tail's price
columns), so the boundary day carries akshare's *real* return, never the ratio of the two adjustment
bases — the correctness the splice tests pin.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.core.clock import to_utc
from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.cn_splice import splice_bars
from quant.data.sources.akshare_cn_src import AksharedCNSource
from quant.data.sources.cn_stock_src import CNStockSource

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class SplicedCnSource(DataSource):
    """A-share daily bars: jqdata history spliced seam-clean with the AkShare increment."""

    name = "cn_spliced"
    supported_markets = ("cn.stock",)

    def __init__(
        self,
        *,
        root: str | Path | None = None,
        jq: CNStockSource | None = None,
        ak: AksharedCNSource | None = None,
        overlap_days: int = 10,
    ) -> None:
        root = root or os.environ.get("CN_DATASET")
        self.jq = jq or CNStockSource(root=root)
        self.ak = ak or AksharedCNSource()
        self.overlap_days = overlap_days

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"SplicedCnSource is daily-only; got timeframe={timeframe!r}")
        hist = self.jq.fetch_bars(symbol, start, end, timeframe)
        if hist.empty:
            # no jqdata skeleton for this code — fall back to the akshare increment alone
            return self.ak.fetch_bars(symbol, start, end, timeframe)
        freeze = hist["ts"].max()
        if to_utc(end) <= freeze:
            return hist  # window is entirely within the frozen history; nothing to extend
        overlap_start = (freeze - pd.Timedelta(days=self.overlap_days)).to_pydatetime()
        inc = self.ak.fetch_bars(symbol, overlap_start, end, timeframe)
        if inc.empty:
            return hist
        spliced = splice_bars(hist, inc)
        mask = (spliced["ts"] >= to_utc(start)) & (spliced["ts"] <= to_utc(end))
        return spliced.loc[mask, _COLUMNS].reset_index(drop=True)
