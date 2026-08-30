"""HistData.com FX quote source — an independent, bid/ask-resolved second FX feed.

**Why a second FX source exists.** The EODHD ``FOREX`` archive is our only FX bar source,
and it is not fit for daily cross-sectional research: its series are spliced from at least
two vendor feeds with different snapshot conventions. Evidence (2026-08-01 truth table,
``research/fx_replay/``): ``EURUSD`` and ``USDEUR`` — the same instrument quoted both ways,
6288 overlapping days — have a daily **return correlation of 0.17**; ``GBPUSD``/``USDGBP``
0.31; ``USDJPY``/``JPYUSD`` 0.47. (``USDCHF``/``CHFUSD`` manage 0.9988, so this is a
per-series defect, not a reciprocal-arithmetic artifact.) On top of that, 12.9% of EODHD's
``EURUSD`` daily bars have ``high == low``.

You cannot fix an unknown snapshot convention downstream. The only repair is to build the
bars yourself from timestamped quotes, which is what this source is for: HistData publishes
free per-month ZIPs of **bid/ask quote ticks** (and 1-minute bars) going back to ~2000 for
the majors. From those we cut our own bars at a declared UTC boundary, and — because both
sides of the book are present — we can *measure* the spread instead of assuming it.

**What this is not.** It is not a trade tape. HistData's stream comes from retail MT4/MT5
broker feeds, so the ``vol`` column is identically zero and there is no traded size. That
makes it a legitimate **quote** source (:meth:`fetch_lob`) and an illegitimate trade source:
:meth:`fetch_ticks` synthesizes mid prints with ``size=0`` purely so the ``TickLobSource``
contract is satisfied, and any volume-clocked bar built from it is meaningless. Use
:func:`quant.data.tick.quotes.quote_bars` (mid OHLC + measured spread), not ``volume_bars``.

**Timestamps.** The files are stamped in US/Eastern *with DST and no timezone marker* — the
single most common way to corrupt this dataset. We localize with explicit DST handling and
convert to UTC. The correctness tell (asserted in tests): a winter month's first tick lands
at 05:00 UTC and a summer month's at 04:00 UTC — both New York 00:00.

Layout under ``root`` (never committed; ``/data/`` is gitignored)::

    <root>/<PAIR>/tick/<YYYY>-<MM>.parquet     ts, bid_px, ask_px
    <root>/<PAIR>/m1/<YYYY>-<MM>.parquet       ts, open, high, low, close, volume

Fetching is opt-in (``allow_download=True``) and always cache-first, mirroring the archive
adapters: research runs must be replayable from disk without hitting a vendor.
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import ClassVar, Literal

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.tick.base import LOB_COLS, TICK_COLS, TickLobSource, empty_lob, empty_ticks

_PAGE = (
    "https://www.histdata.com/download-free-forex-data/?/ascii/{kind_path}/{pair}/{year}/{month}"
)
#: Tick is keyed by month, M1 by year — two different vendor page shapes, not a choice of ours.
_YEAR_PAGE = "https://www.histdata.com/download-free-forex-data/?/ascii/{kind_path}/{pair}/{year}"
_POST = "https://www.histdata.com/get.php"
_TOKEN_RE = re.compile(r'id="tk"\s+value="([^"]+)"')

#: HistData stamps every row in US/Eastern *observing DST*, with no tz suffix.
_VENDOR_TZ = "US/Eastern"

Kind = Literal["tick", "m1"]
_KIND_PATH = {"tick": "tick-data-quotes", "m1": "1-minute-bar-quotes"}
_KIND_TF = {"tick": "T", "m1": "M1"}


def _to_utc(naive: pd.Series) -> pd.Series:
    """US/Eastern-with-DST → UTC. ``ambiguous``/``nonexistent`` are the DST-fold rules.

    A fall-back hour repeats (ambiguous) and a spring-forward hour does not exist. Passing
    ``ambiguous=True`` takes the DST (first) reading and ``shift_forward`` pushes a
    non-existent stamp past the gap. Both are one-hour decisions on a handful of rows a
    year; what matters is that they are *stated* rather than left to raise or to silently
    coerce to NaT."""
    return naive.dt.tz_localize(
        _VENDOR_TZ, ambiguous=True, nonexistent="shift_forward"
    ).dt.tz_convert("UTC")


def default_root() -> Path:
    """Where this vendor's raw archive lives — ``$QUANT_LAKE/raw/histdata`` (ADR-0002).

    The data layer owns raw locations; callers outside it (research drivers, CLIs) ask
    here rather than embedding a lake path, so the archive can move without a grep."""
    lake = os.environ.get("QUANT_LAKE") or os.path.expanduser("~/workspace/zc/data_lake")
    return Path(lake) / "raw" / "histdata"


def pair_code(symbol: Symbol | str) -> str:
    """``fx.spot.EURUSD`` / ``EUR/USD`` / ``eurusd`` → ``EURUSD``."""
    s = str(symbol).upper()
    if s.startswith("FX.SPOT."):
        s = s[len("FX.SPOT.") :]
    s = s.replace("/", "").replace("-", "").replace("_", "")
    if len(s) != 6 or not s.isalpha():
        raise ValueError(f"not an FX pair symbol: {symbol!r}")
    return s


def parse_tick_csv(text: str) -> pd.DataFrame:
    """``YYYYMMDD HHMMSSmmm,bid,ask,vol`` → LOB frame (UTC ts, bid_px, ask_px).

    Sizes are absent from the vendor format and stay NaN rather than being invented — a
    zero size would read as "no liquidity", which is a different and false claim."""
    if not text.strip():
        return empty_lob()
    raw = pd.read_csv(
        io.StringIO(text),
        header=None,
        names=["stamp", "px_a", "px_b", "vol"],
        dtype={"stamp": str},
    )
    ts = pd.to_datetime(raw["stamp"], format="%Y%m%d %H%M%S%f", errors="coerce")
    lo = raw["px_a"].astype("float64")
    hi = raw["px_b"].astype("float64")
    swapped = _column_order_is_swapped(lo, hi)
    if swapped:
        lo, hi = hi, lo
    out = pd.DataFrame(
        {"ts": _to_utc(ts), "bid_px": lo, "ask_px": hi, "bid_sz": pd.NA, "ask_sz": pd.NA}
    )
    out = out.dropna(subset=["ts", "bid_px", "ask_px"])
    out = out.loc[:, LOB_COLS].sort_values("ts").reset_index(drop=True)
    out.attrs["columns_swapped"] = swapped
    return out


#: Above this share of ask<bid rows, the file's two price columns are in the wrong order —
#: below it, they are ordinary bad ticks. Nothing sits near the boundary in practice: the
#: EURUSD 2007 archive is 100.0% crossed and the 2010+ files are ~0%.
_SWAP_DETECTION_THRESHOLD = 0.90


def _column_order_is_swapped(first: pd.Series, second: pd.Series) -> bool:
    """True when the vendor wrote ask before bid in this file.

    HistData's tick CSVs are documented as ``timestamp,bid,ask,volume``, and from ~2010 they
    are. The early files are not: EURUSD 2007-01 is ``1.323700,1.323200`` — ask first — for
    **100.0% of its 156,836 rows**.

    Detecting this rather than assuming a cutoff date matters because of how it fails
    otherwise. A "crossed" quote is normally one bad tick, so the sane response is to drop
    it; apply that response to a wholly-inverted file and every spread in it silently becomes
    NaN, an entire era of cost measurement quietly disappears, and the bars themselves stay
    perfectly usable — so nothing downstream ever complains. A defect that only destroys the
    thing you were going to *measure*, while leaving the thing you *look at* intact, is the
    kind that survives for years. The rule here is deliberately empirical and per-file: a
    date cutoff would be a guess about vendor history, this is an observation about the bytes
    in hand."""
    both = pd.concat([first, second], axis=1).dropna()
    if len(both) < 100:
        return False
    crossed = float((both.iloc[:, 1] < both.iloc[:, 0]).mean())
    return crossed > _SWAP_DETECTION_THRESHOLD


def parse_m1_csv(text: str) -> pd.DataFrame:
    """``YYYYMMDD HHMMSS;open;high;low;close;volume`` → BAR-shaped frame, UTC.

    HistData's M1 rows are **bid** quotes and are stamped at the bar's *open*; we shift to
    the repo-wide close-stamp convention (``(start, end]``) so these bars can sit in the
    same index as every other bar in the system."""
    if not text.strip():
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    raw = pd.read_csv(
        io.StringIO(text),
        header=None,
        sep=";",
        names=["stamp", "open", "high", "low", "close", "volume"],
        dtype={"stamp": str},
    )
    ts = pd.to_datetime(raw["stamp"], format="%Y%m%d %H%M%S", errors="coerce")
    out = pd.DataFrame(
        {
            # vendor stamps the bar's OPEN; the repo's bar time is its CLOSE.
            "ts": _to_utc(ts) + pd.Timedelta(minutes=1),
            "open": raw["open"].astype("float64"),
            "high": raw["high"].astype("float64"),
            "low": raw["low"].astype("float64"),
            "close": raw["close"].astype("float64"),
            "volume": 0.0,  # vendor's volume is identically 0 — do not pretend otherwise
        }
    )
    return out.dropna(subset=["ts"]).sort_values("ts").reset_index(drop=True)


class HistDataQuoteSource(TickLobSource):
    """Cache-first reader for HistData monthly bid/ask ZIPs. ``is_sot=False``."""

    name = "histdata"
    is_sot: ClassVar[bool] = False

    def __init__(
        self,
        root: Path | str,
        *,
        allow_download: bool = False,
        timeout: float = 60.0,
    ) -> None:
        self.root = Path(root)
        self.allow_download = allow_download
        self.timeout = timeout

    # ---------------------------------------------------------------- paths / io

    def path_for(self, pair: str, kind: Kind, year: int, month: int) -> Path:
        return self.root / pair / kind / f"{year:04d}-{month:02d}.parquet"

    def load_month(self, pair: str, kind: Kind, year: int, month: int) -> pd.DataFrame:
        """Cached month, downloading it first when allowed. Empty frame when absent."""
        path = self.path_for(pair, kind, year, month)
        if path.is_file():
            return pd.read_parquet(path)
        if not self.allow_download:
            return empty_lob() if kind == "tick" else parse_m1_csv("")
        frame = self.download_month(pair, kind, year, month)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        return frame

    def download_month(self, pair: str, kind: Kind, year: int, month: int) -> pd.DataFrame:
        """Two-step vendor dance: scrape a single-use token, then POST for the ZIP.

        The token is per-page and **not reusable**, and the POST is rejected without a
        ``Referer`` pointing back at the page it came from — both are the vendor's
        anti-scraping guards, not optional politeness."""
        import requests  # local import: the data plane must import without `requests`

        page = (
            _PAGE.format(kind_path=_KIND_PATH[kind], pair=pair.lower(), year=year, month=month)
            if month
            else _YEAR_PAGE.format(kind_path=_KIND_PATH[kind], pair=pair.lower(), year=year)
        )
        sess = requests.Session()
        sess.headers.update({"User-Agent": "Mozilla/5.0 (quant-research)"})
        html = sess.get(page, timeout=self.timeout).text
        match = _TOKEN_RE.search(html)
        if match is None:
            raise RuntimeError(f"no download token on {page} — month likely unavailable")
        resp = sess.post(
            _POST,
            data={
                "tk": match.group(1),
                "date": str(year),
                # Tick is keyed by month, M1 by year; ``month=0`` requests the whole year.
                "datemonth": f"{year:04d}{month:02d}" if month else f"{year:04d}",
                "platform": "ASCII",
                "timeframe": _KIND_TF[kind],
                "fxpair": pair.upper(),
            },
            headers={"Referer": page},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise RuntimeError(f"no CSV inside {pair} {year}-{month:02d} zip")
            text = zf.read(names[0]).decode("utf-8", errors="replace")
        return parse_tick_csv(text) if kind == "tick" else parse_m1_csv(text)

    # ---------------------------------------------------------------- TickLobSource

    def fetch_lob(self, symbol: Symbol, start: datetime, end: datetime) -> pd.DataFrame:
        """Real bid/ask quote stream in ``[start, end]``. Sizes are NaN (not published)."""
        frames = [self.load_month(pair_code(symbol), "tick", y, m) for y, m in _months(start, end)]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_lob()
        out = pd.concat(frames, ignore_index=True)
        return _window(out, start, end, LOB_COLS)

    def fetch_ticks(self, symbol: Symbol, start: datetime, end: datetime) -> pd.DataFrame:
        """Mid-quote prints — **not trades**. ``size`` is 0 and ``side`` unknown.

        Provided only so this source satisfies ``TickLobSource``. Aggregating these with
        ``volume_bars`` produces nothing (zero size); use ``quotes.quote_bars``."""
        lob = self.fetch_lob(symbol, start, end)
        if lob.empty:
            return empty_ticks()
        return pd.DataFrame(
            {
                "ts": lob["ts"],
                "price": (lob["bid_px"] + lob["ask_px"]) / 2.0,
                "size": 0.0,
                "side": "U",
            }
        ).loc[:, TICK_COLS]

    def load_m1_year(self, pair: str, year: int) -> pd.DataFrame:
        """One year of vendor 1-minute BID bars.

        The vendor packages tick data per month but 1-minute bars per **year** — one ~3.5 MB
        zip covers a whole year, so the long price history costs 180 requests instead of
        2,115. Kept as its own entry point rather than folded into ``load_month``: the
        granularity difference is the vendor's, and hiding it would make a caller's estimate
        of what this source costs to fetch silently wrong."""
        path = self.root / pair / "m1" / f"{year:04d}.parquet"
        if path.is_file():
            return pd.read_parquet(path)
        if not self.allow_download:
            return parse_m1_csv("")
        frame = self.download_month(pair, "m1", year, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        return frame

    def fetch_m1(self, symbol: Symbol | str, start: datetime, end: datetime) -> pd.DataFrame:
        """Vendor 1-minute BID bars, close-stamped UTC. Cheap long history; no spread.

        These are **bid** quotes, not mids: a widening spread moves the bid while the mid
        does not, so returns cut from them carry microstructure noise that tick-derived mid
        bars do not. Use them for long-sample price work; take the spread from the tick
        years."""
        years = range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1)
        frames = [self.load_m1_year(pair_code(symbol), y) for y in years]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return parse_m1_csv("")
        out = pd.concat(frames, ignore_index=True)
        cols = ["ts", "open", "high", "low", "close", "volume"]
        return _window(out, start, end, cols)


def _months(start: datetime, end: datetime) -> list[tuple[int, int]]:
    # Months are vendor file names, not instants — drop tz before periodizing so pandas
    # does not warn about discarding it (the boundary months are inclusive either way).
    lo, hi = pd.Timestamp(start).tz_localize(None), pd.Timestamp(end).tz_localize(None)
    periods = pd.period_range(lo.to_period("M"), hi.to_period("M"), freq="M")
    return [(int(p.year), int(p.month)) for p in periods]


def _window(df: pd.DataFrame, start: datetime, end: datetime, cols: list[str]) -> pd.DataFrame:
    out = df.loc[:, cols].copy()
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    lo = pd.Timestamp(start)
    hi = pd.Timestamp(end)
    lo = lo.tz_localize("UTC") if lo.tzinfo is None else lo.tz_convert("UTC")
    hi = hi.tz_localize("UTC") if hi.tzinfo is None else hi.tz_convert("UTC")
    mask = (out["ts"] >= lo) & (out["ts"] <= hi)
    return out.loc[mask].sort_values("ts").reset_index(drop=True)
