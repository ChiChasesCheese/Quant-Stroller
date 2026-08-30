"""CNStockSource — A-share daily bars from the fornax jqdata parquet (``~/dataset/cn_stock``).

The cn data lives read-only on the borrowed fornax box as one parquet per code under
``<root>/daily/price/<code>.parquet`` with columns ``date, open, high, low, close, volume,
factor, paused`` (jqdata). This adapter turns one code into the canonical bars contract:
back-adjusted OHLC (``price * factor`` — the same adjustment the cn factor research uses),
suspended days (``paused != 0``) dropped, daily timestamps floored to UTC midnight so they
key identically to the other daily sources.

Root resolves from the ``root`` arg, else ``$CN_DATASET``, else ``~/dataset/cn_stock`` — via
:func:`quant.data.cn_ashare.cn_root`, the single place that env key is read. Built to run on
fornax (where the data is); locally it returns empty for missing codes, and the unit tests
drive it with a fixture parquet so the contract is exercised without the box.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.clock import to_utc
from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class CNStockSource(DataSource):
    name = "cn_stock_parquet"
    supported_markets = ("cn.stock",)

    def __init__(self, root: str | Path | None = None) -> None:
        # Deferred import: quant.data.cn_ashare imports CNStockSource itself, so a
        # module-level import here would be circular. cn_root() is the single place
        # CN_DATASET is read (qs-6yyk.8).
        from quant.data.cn_ashare import cn_root

        self.root = cn_root(root)

    def _resolve(self, code: str) -> Path | None:
        """Find the parquet for a code, tolerating the exchange suffix in fornax filenames.

        Local fixtures may be ``000001.parquet``; fornax files are ``000001.XSHE.parquet``
        (XSHE Shenzhen / XSHG Shanghai). A 6-digit A-share code maps to one exchange, so the
        suffixed glob is unambiguous."""
        pdir = self.root / "daily" / "price"
        exact = pdir / f"{code}.parquet"
        if exact.exists():
            return exact
        matches = sorted(pdir.glob(f"{code}.*.parquet"))
        return matches[0] if matches else None

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"CNStockSource is daily-only; got timeframe={timeframe!r}")
        # A foreign market is a routing bug at the CALL SITE, and this adapter cannot see it any
        # other way: it is constructed against an explicit local parquet dir, so a US ticker is
        # just a missing file — indistinguishable from a legitimately dataless A-share code. An
        # empty frame there books a silent hole in whatever panel asked (qs-e1nu.21).
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full} ({symbol})")
        fp = self._resolve(symbol.code)
        if fp is None:
            return empty_bars()

        df = pd.read_parquet(fp)
        if "paused" in df.columns:
            df = df[df["paused"] == 0.0]
        # Dedup BEFORE _adjust, and the order is load-bearing rather than stylistic (qs-e1nu.21,
        # review #653). _adjust back-cumulates ``close/pre_close - 1`` into a total-return index,
        # so a repeated archive row puts that day's return into the cumprod TWICE: an archive
        # running 10 -> 11 -> 12.1 (+10%/day) with the middle row written twice comes out
        # 10.00 / 12.10 / 13.31 — that day becomes +21% and the entire tail is lifted with it.
        # Deduplicating the OUTPUT instead cannot repair that: the damage is already inside every
        # subsequent price, the frame's SHAPE is perfect (sorted, unique ts, right dtypes), and
        # `splice_bars` would then rebase the whole AkShare tail off the inflated anchor. Nothing
        # downstream can detect it. keep="last" on a stable sort keeps the archive's own later
        # row, per base.py.
        df = (
            df.sort_values("date", kind="stable")
            .drop_duplicates("date", keep="last")
            .reset_index(drop=True)
        )
        adj_close, scale = _adjust(df)
        out = pd.DataFrame(
            {
                "ts": pd.to_datetime(df["date"], utc=True),
                "open": (df["open"].to_numpy() * scale) if "open" in df.columns else adj_close,
                "high": (df["high"].to_numpy() * scale) if "high" in df.columns else adj_close,
                "low": (df["low"].to_numpy() * scale) if "low" in df.columns else adj_close,
                "close": adj_close,
                # float64 even though the parquet stores an integer share count: int64 cannot
                # hold NaN, so "no volume figure" would be inexpressible and 0.0 already means
                # something else (a halted/untraded session). See base.py.
                "volume": (
                    pd.to_numeric(df["volume"], errors="coerce").astype("float64")
                    if "volume" in df.columns
                    else 0.0
                ),
            }
        )
        mask = (out["ts"] >= to_utc(start)) & (out["ts"] <= to_utc(end))
        # No dedup here: it already happened above, on ``date``, before _adjust ran. A second one
        # would be dead code that reads like the guarantee, and the next reader would "simplify"
        # by keeping this one and dropping the load-bearing one.
        return out.loc[mask, _COLUMNS].reset_index(drop=True)


def _adjust(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Back-adjusted close (and the per-row scale to apply to OHLC), date-sorted input.

    Corporate actions are carried by ``pre_close`` — jqdata's *adjusted* previous close — so
    ``close/pre_close - 1`` is the true total return (an ex-div/split gap is removed instead of
    being booked as a price move). In this data ``factor`` is 1.0 (a no-op), so pre_close, NOT
    factor, is what actually adjusts; we back-cumulate it into a total-return index anchored at
    the first raw close. Without pre_close we fall back to ``close*factor`` (the documented
    intent for data where factor is populated)."""
    raw = df["close"].to_numpy(dtype=float)
    if len(raw) == 0:
        return raw, np.ones(0)
    if "pre_close" in df.columns:
        ret = raw / df["pre_close"].to_numpy(dtype=float) - 1.0
        ret[0] = 0.0
        ret = np.where(np.isfinite(ret), ret, 0.0)
        adj = raw[0] * np.cumprod(1.0 + ret)
    elif "factor" in df.columns:
        adj = raw * df["factor"].to_numpy(dtype=float)
    else:
        adj = raw
    scale = np.divide(adj, raw, out=np.ones_like(adj), where=raw != 0.0)
    return adj, scale
