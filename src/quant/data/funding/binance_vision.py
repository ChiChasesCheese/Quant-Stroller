"""Binance Vision (public static S3) funding-rate / klines / metrics archive.

Historical primary source for the crypto perp funding line (backlog qs-m2w):
``https://data.binance.vision`` serves monthly ``fundingRate`` zips per
USDT-margined perp (2020-01→, no auth, US-IP reachable), daily ``metrics``
zips (2020-09→: open interest + top-trader and taker long/short ratios), and
monthly klines for both the perp (``futures/um``) and spot planes — basis is
computed off those, NOT off ccxt (ccxt stays an execution-plane opt-in).

Raw zips are archived verbatim under a gitignored root (``data/funding/`` by
default) — the raw stage of raw → bars → panel. Loaders normalize on read:

* funding rows -> ``[symbol, funding_time (UTC), funding_rate, interval_hours, venue]``
  — ``interval_hours`` is LOAD-BEARING: Binance mixes 8h/4h/1h funding regimes
  per symbol and over time, so annualization must scale by ``8760 / interval_hours``
  per event, never a hard-coded ``3x365``.
* klines rows -> ``[symbol, ts (UTC), open, high, low, close, volume]``.

Execution note: our default crypto venue is OKX while this history is Binance —
a real basis risk (venue funding rates differ); the reconciliation source is
Deribit (:mod:`quant.data.funding.deribit`).
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import pandas as pd

BASE_URL = "https://data.binance.vision/data"

# normalized funding schema (contract: config/data_contracts/crypto_funding.yaml)
FUNDING_COLUMNS = ["symbol", "funding_time", "funding_rate", "interval_hours", "venue"]

# normalized klines schema (matches the repo-wide bars convention, plus symbol)
KLINES_COLUMNS = ["symbol", "ts", "open", "high", "low", "close", "volume"]

# HTTP seam: url -> body bytes, or None on 404 (pre-listing month / delisted symbol).
# Injected in tests; the default (scripts/funding_archive.py) wraps requests.
Getter = Callable[[str], bytes | None]

# Universe: USDT-margined perps, roughly market-cap/liquidity top ~30 (propshop
# satellite — deliberately narrow). Frozen as of 2026-07: includes symbols that
# were later DELISTED (MATIC->POL, FTM->S, ...) whose history simply stops at the
# delist month — kept on purpose, dropping them would be survivorship bias.
FUNDING_UNIVERSE: tuple[str, ...] = (
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "SOLUSDT",
    "DOGEUSDT",
    "DOTUSDT",
    "LTCUSDT",
    "LINKUSDT",
    "AVAXUSDT",
    "ATOMUSDT",
    "ETCUSDT",
    "BCHUSDT",
    "TRXUSDT",
    "XLMUSDT",
    "EOSUSDT",
    "FILUSDT",
    "MATICUSDT",
    "UNIUSDT",
    "AAVEUSDT",
    "SANDUSDT",
    "MANAUSDT",
    "NEARUSDT",
    "FTMUSDT",
    "GALAUSDT",
    "APEUSDT",
    "APTUSDT",
    "ARBUSDT",
    "OPUSDT",
)


def funding_zip_url(symbol: str, year: int, month: int) -> str:
    """Monthly fundingRate zip for a USDT-margined perp."""
    return (
        f"{BASE_URL}/futures/um/monthly/fundingRate/{symbol}/"
        f"{symbol}-fundingRate-{year:04d}-{month:02d}.zip"
    )


def klines_zip_url(
    symbol: str, year: int, month: int, *, plane: str = "um", interval: str = "1d"
) -> str:
    """Monthly klines zip — ``plane="um"`` for the USDT-margined perp, ``"spot"`` for spot.

    Both planes live on the same public S3; basis (spot vs perp) is computed off
    these, never off ccxt history.
    """
    prefix = "futures/um" if plane == "um" else "spot"
    return (
        f"{BASE_URL}/{prefix}/monthly/klines/{symbol}/{interval}/"
        f"{symbol}-{interval}-{year:04d}-{month:02d}.zip"
    )


def metrics_zip_url(symbol: str, date: str) -> str:
    """Daily futures metrics zip (2020-09→): open interest + top-trader and taker
    long/short ratios. Daily-only on the bucket (no monthly rollup)."""
    return f"{BASE_URL}/futures/um/daily/metrics/{symbol}/{symbol}-metrics-{date}.zip"


def _read_zip_csv(data: bytes, names: list[str] | None = None) -> pd.DataFrame:
    """First CSV member of a Vision zip. Vision files ship with or without a
    header row depending on vintage — sniff the first cell (numeric = headerless)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".csv"))
        text = zf.read(member).decode("utf-8")
    first_cell = text.split("\n", 1)[0].split(",", 1)[0].strip()
    has_header = not first_cell.replace(".", "", 1).replace("-", "", 1).isdigit()
    return pd.read_csv(io.StringIO(text), header=0 if has_header else None)


def parse_funding_zip(data: bytes, *, symbol: str, venue: str = "binance") -> pd.DataFrame:
    """Normalize one monthly fundingRate zip.

    Modern rows are ``calc_time, funding_interval_hours, last_funding_rate``;
    legacy two-column rows (``calc_time, last_funding_rate``) default to the
    8h regime. Output is sorted / deduped on ``funding_time`` (tz-aware UTC).
    """
    raw = _read_zip_csv(data)
    if raw.shape[1] == 2:
        raw.columns = ["calc_time", "last_funding_rate"]
        raw["funding_interval_hours"] = 8
    else:
        raw.columns = ["calc_time", "funding_interval_hours", "last_funding_rate"]
    out = pd.DataFrame(
        {
            "symbol": symbol,
            "funding_time": pd.to_datetime(raw["calc_time"], unit="ms", utc=True),
            "funding_rate": raw["last_funding_rate"].astype(float),
            "interval_hours": raw["funding_interval_hours"].astype(int),
            "venue": venue,
        }
    )
    out = out.drop_duplicates(subset=["symbol", "funding_time"]).sort_values("funding_time")
    return out.reset_index(drop=True)[FUNDING_COLUMNS]


def _epoch_to_utc(s: pd.Series) -> pd.Series:
    """Vision epochs are ms up to 2024 vintages and µs from 2025 — sniff magnitude."""
    vals = pd.to_numeric(s, errors="coerce")
    unit = "us" if float(vals.iloc[0]) > 1e14 else "ms"
    return pd.to_datetime(vals, unit=unit, utc=True)


def parse_klines_zip(data: bytes, *, symbol: str) -> pd.DataFrame:
    """Normalize one monthly klines zip to ``KLINES_COLUMNS`` (tz-aware UTC ``ts``)."""
    raw = _read_zip_csv(data)
    raw.columns = [
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "close_time",
        "quote_volume",
        "count",
        "taker_buy_volume",
        "taker_buy_quote_volume",
        "ignore",
    ][: raw.shape[1]]
    out = pd.DataFrame(
        {
            "symbol": symbol,
            "ts": _epoch_to_utc(raw["open_time"]),
            **{c: raw[c].astype(float) for c in ("open", "high", "low", "close", "volume")},
        }
    )
    out = out.drop_duplicates(subset=["symbol", "ts"]).sort_values("ts")
    return out.reset_index(drop=True)[KLINES_COLUMNS]


# ---------------------------------------------------------------------------
# raw archive (verbatim zips under <root>/raw/binance/...) + loaders
# ---------------------------------------------------------------------------


def _archive(urls: dict[Path, str], *, getter: Getter) -> dict[str, int]:
    """Download each url to its target path unless it already exists (sealed raw:
    a monthly zip never changes once published). ``None`` from the getter = 404
    (month before listing / after delist) — counted, not an error."""
    summary = {"fetched": 0, "missing": 0, "skipped": 0}
    for path, url in urls.items():
        if path.exists():
            summary["skipped"] += 1
            continue
        body = getter(url)
        if body is None:
            summary["missing"] += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)
        summary["fetched"] += 1
    return summary


def _ym(month: str) -> tuple[int, int]:
    y, m = month.split("-")
    return int(y), int(m)


def archive_funding(
    symbols: Sequence[str], *, months: Iterable[str], root: str | Path, getter: Getter
) -> dict[str, int]:
    """Archive monthly fundingRate zips verbatim under ``<root>/raw/binance/fundingRate/``."""
    root = Path(root)
    urls: dict[Path, str] = {}
    for sym in symbols:
        for month in months:
            y, m = _ym(month)
            url = funding_zip_url(sym, y, m)
            urls[root / "raw/binance/fundingRate" / sym / url.rsplit("/", 1)[1]] = url
    return _archive(urls, getter=getter)


def archive_klines(
    symbols: Sequence[str],
    *,
    months: Iterable[str],
    root: str | Path,
    getter: Getter,
    plane: str = "um",
    interval: str = "1d",
) -> dict[str, int]:
    """Archive monthly klines zips under ``<root>/raw/binance/klines/<plane>/``."""
    root = Path(root)
    urls: dict[Path, str] = {}
    for sym in symbols:
        for month in months:
            y, m = _ym(month)
            url = klines_zip_url(sym, y, m, plane=plane, interval=interval)
            urls[root / "raw/binance/klines" / plane / sym / url.rsplit("/", 1)[1]] = url
    return _archive(urls, getter=getter)


def archive_metrics(
    symbols: Sequence[str], *, dates: Iterable[str], root: str | Path, getter: Getter
) -> dict[str, int]:
    """Archive daily metrics zips (OI + long/short ratios) under
    ``<root>/raw/binance/metrics/``. Daily files — bulk pulls are large; opt-in."""
    root = Path(root)
    urls: dict[Path, str] = {}
    for sym in symbols:
        for date in dates:
            url = metrics_zip_url(sym, date)
            urls[root / "raw/binance/metrics" / sym / url.rsplit("/", 1)[1]] = url
    return _archive(urls, getter=getter)


def load_funding(root: str | Path, symbols: Sequence[str] | None = None) -> pd.DataFrame:
    """Read every archived fundingRate zip into one normalized long frame
    (``FUNDING_COLUMNS``), deduped and sorted on ``funding_time``."""
    base = Path(root) / "raw/binance/fundingRate"
    frames: list[pd.DataFrame] = []
    for sym_dir in sorted(base.iterdir()) if base.exists() else []:
        if symbols is not None and sym_dir.name not in symbols:
            continue
        for zp in sorted(sym_dir.glob("*.zip")):
            frames.append(parse_funding_zip(zp.read_bytes(), symbol=sym_dir.name))
    if not frames:
        return pd.DataFrame(columns=FUNDING_COLUMNS)
    df = pd.concat(frames, ignore_index=True)
    df = df.drop_duplicates(subset=["symbol", "funding_time"])
    return df.sort_values(["funding_time", "symbol"]).reset_index(drop=True)


def load_klines_close(
    root: str | Path, *, plane: str = "um", symbols: Sequence[str] | None = None
) -> pd.DataFrame:
    """Daily close panel (date x symbol) from the archived klines zips of one plane."""
    base = Path(root) / "raw/binance/klines" / plane
    frames: list[pd.DataFrame] = []
    for sym_dir in sorted(base.iterdir()) if base.exists() else []:
        if symbols is not None and sym_dir.name not in symbols:
            continue
        for zp in sorted(sym_dir.glob("*.zip")):
            frames.append(parse_klines_zip(zp.read_bytes(), symbol=sym_dir.name))
    if not frames:
        return pd.DataFrame()
    long = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["symbol", "ts"])
    panel = long.pivot(index="ts", columns="symbol", values="close").sort_index()
    panel.index = panel.index.tz_localize(None).normalize()
    return panel
