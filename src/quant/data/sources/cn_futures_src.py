"""CNFuturesSource — CFFEX/SHFE/... single-contract daily bars from the fornax jqdata archive.

The archive keeps one parquet per contract under ``<archive>/cn_futures/daily/<code>.parquet``
(``IC2509.CCFX``) with columns ``date, open, close, high, low, volume, money, open_interest,
high_limit, low_limit, pre_close``. The file spans the whole exchange calendar: rows outside
the contract's listed life (and untraded days) carry ``NaN`` prices and are dropped here.

Volume is returned in the market's unit (contracts x ``contract_size``), not in contracts --
see the comment at the column. Prices are returned **raw** (index points for IC/IM): a dated futures contract has no
corporate actions to adjust, and ``pre_close`` there is the prior *settlement*, not an
adjustment anchor -- applying the A-share ``pre_close`` back-adjustment would silently turn
settlement-vs-close noise into fake returns.

Vendor-spliced continuous series (``IC8888`` / ``IC9999`` / ``IC0000`` -- main-contract / index continuous) sit in
the same directory but are **never a tradable contract**; this adapter refuses them so a
contract glob cannot hold a splice as if it were one instrument (the qs-2ytu.4 run-1 defect).

Root resolves from the ``root`` arg, else ``$FORNAX_DATASET``, else ``~/dataset`` -- via
:func:`quant.data.cn_ashare.cn_archive_root`, the single place that env key is read.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.core.clock import to_utc
from quant.core.market_structure import MarketStructure
from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars
from quant.data.cn_ashare import cn_archive_root

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

#: ``<variety><4 digits>`` -- the digits are YYMM for a real contract; these are vendor splices.
CONTINUOUS_SUFFIXES = frozenset({"8888", "9999", "0000"})
_CONTRACT = re.compile(r"^(?P<variety>[A-Za-z]+)(?P<digits>\d{3,4})(?:\.[A-Z]+)?$")

#: varieties whose multiplier equals ``cn_futures.yaml``'s ``contract_size`` (200 CNY/pt). IF/IH
#: are 300 and commodity futures differ -- they need their own sizing before this market can
#: carry them, so they are refused rather than silently mis-sized.
SIZED_VARIETIES = frozenset({"IC", "IM"})


def is_continuous_splice(code: str) -> bool:
    """Whether ``code`` (``IC9999.CCFX``) is a vendor-spliced continuous series, not a contract."""
    m = _CONTRACT.match(code)
    return bool(m and m.group("digits") in CONTINUOUS_SUFFIXES)


def cn_futures_variety_daily(variety: str, *, root: str | Path | None = None) -> pd.DataFrame:
    """Every DATED contract of one variety (``IF``), long format: ``ts, code, open, close,
    volume, open_interest`` (raw, contracts as traded; untraded rows dropped).

    For studies that must pick a contract per day themselves — e.g. a same-contract overnight
    return (open_t / close_{t-1} of ONE contract) without the roll jumps a vendor splice carries.
    The splices (``8888``/``9999``/``0000``) are excluded; ``pre_close`` is not returned (it is
    the prior settlement, not the prior close)."""
    cols = ["ts", "code", "open", "close", "volume", "open_interest"]
    base = cn_archive_root(root) / "cn_futures" / "daily"
    frames = []
    for fp in sorted(base.glob(f"{variety.upper()}*.parquet")):
        code = fp.stem
        m = _CONTRACT.match(code)
        if m is None or m.group("variety").upper() != variety.upper() or is_continuous_splice(code):
            continue
        df = pd.read_parquet(fp, columns=["date", "open", "close", "volume", "open_interest"])
        df = df[df["close"].notna() & (df["close"] > 0) & df["open"].notna()]
        if df.empty:
            continue
        frames.append(df.assign(code=code))
    if not frames:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in cols})
    out = pd.concat(frames, ignore_index=True)
    out["ts"] = pd.to_datetime(out["date"], utc=True).dt.floor("D")
    for c in ("open", "close", "volume", "open_interest"):
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    return out.sort_values(["ts", "code"]).reset_index(drop=True)[cols]


class CNFuturesSource(DataSource):
    name = "cn_futures_parquet"
    supported_markets = ("cn.futures",)

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = cn_archive_root(root) / "cn_futures" / "daily"

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"CNFuturesSource is daily-only; got timeframe={timeframe!r}")
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full} ({symbol})")
        if is_continuous_splice(symbol.code):
            raise ValueError(
                f"{symbol.code!r} is a vendor-spliced continuous series, not a tradable "
                "contract; trade (and backtest) the dated contracts instead"
            )
        m = _CONTRACT.match(symbol.code)
        if m is None or m.group("variety").upper() not in SIZED_VARIETIES:
            raise ValueError(
                f"{symbol.code!r}: cn.futures is sized for {sorted(SIZED_VARIETIES)} "
                "(contract_size 200); other varieties have other multipliers"
            )
        fp = self.root / f"{symbol.code}.parquet"
        if not fp.exists():
            return empty_bars()
        df = pd.read_parquet(fp)
        df = df[df["close"].notna() & (df["close"] > 0)]
        df = (
            df.sort_values("date", kind="stable")
            .drop_duplicates("date", keep="last")
            .reset_index(drop=True)
        )
        close = df["close"].to_numpy(dtype=float)
        unit = MarketStructure.from_market("cn.futures").contract_size
        out = pd.DataFrame(
            {
                "ts": pd.to_datetime(df["date"], utc=True).dt.floor("D"),
                "open": df["open"].fillna(df["close"]).to_numpy(dtype=float),
                "high": df["high"].fillna(df["close"]).to_numpy(dtype=float),
                "low": df["low"].fillna(df["close"]).to_numpy(dtype=float),
                "close": close,
                # in the market's UNIT (index units = contracts x contract_size), the unit an
                # order qty is sized in -- so close x volume is turnover in CNY as on every other
                # market, and an event engine's volume-based fill model sees the real depth (in
                # contracts it reads liquidity 200x too thin and splits fills across ticks).
                # float64 so "no figure" stays expressible as NaN (see base.py).
                "volume": pd.to_numeric(df["volume"], errors="coerce").astype("float64") * unit,
            }
        )
        mask = (out["ts"] >= to_utc(start)) & (out["ts"] <= to_utc(end))
        return out.loc[mask, _COLUMNS].reset_index(drop=True)
