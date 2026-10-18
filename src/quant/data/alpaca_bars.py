"""Alpaca SIP minute bars — raw archiver + reader (contract ``us.intraday_1m_alpaca``).

The broad-universe minute axis the EODHD feeds never gave us: Alpaca's market-data API serves
consolidated (SIP) 1-minute bars back to 2016-01 for every exchange-listed US equity, including
names that later delisted (SIVB, BBBY verified), on the free Basic plan (200 requests/min; only
the latest 15 minutes are withheld). EODHD's own intraday covers ~545 large caps; xch's hourly
mirror is hourly-only and survivorship-biased (no names delisted after it was pulled).

Event-driven, not bulk: research asks for the (session date, ticker) pairs it needs — e.g. the
symbol-days a daily screen flags — and :func:`archive_symbol_days` fetches each date's tickers
in multi-symbol pages with ``asof=<date>``, so a ticker is resolved as it was named THAT day
(FB in 2021, the old PL in 2012). Prices are ``adjustment=raw`` — the same vendor-verbatim
basis as every other raw zone; consumers split-adjust with
:func:`quant.data.raw.raw_adjustment_scale` exactly as for ``us.intraday_1h_shared``.

Layout (raw zone, idempotent and resumable)::

    <raw_root>/raw/alpaca/bars_1m/US/<yyyy>/<yyyy-mm-dd>.parquet         bars, all tickers of the day
    <raw_root>/raw/alpaca/bars_1m/US/<yyyy>/<yyyy-mm-dd>.requested.json  tickers asked for that day

A ticker that was requested but returned nothing (not yet listed / already gone) is recorded in
the sidecar, so a re-run neither re-fetches it nor mistakes it for missing data.

Ticker convention: EODHD codes (``BRK-B``, ``PL_old``) are mapped by :func:`alpaca_symbol`
(``BRK.B``, ``PL`` — a reused ticker's old entity is the same string on its own dates, which
``asof`` resolves). Files store the EODHD code in ``code`` and the queried symbol in ``symbol``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from quant.data.raw import raw_root

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
_SESSION_TZ = "America/New_York"
_MAX_SYMBOLS = 100  # symbols per request; pages are capped by ``limit`` anyway
BAR_COLS = [
    "code",
    "symbol",
    "asof",
    "ts",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "trades",
    "vwap",
]

#: ``getter(url, params) -> json`` — injectable so tests never touch the network.
Getter = Callable[[str, dict[str, Any]], dict[str, Any]]


def alpaca_symbol(code: str) -> str:
    """EODHD code → Alpaca symbol (``BRK-B`` → ``BRK.B``; ``PL_old`` → ``PL``)."""
    return code.removesuffix("_old").replace("-", ".")


def _fallback_symbols(code: str) -> list[str]:
    """Alternative Alpaca symbols for a code the primary resolution missed."""
    sym = alpaca_symbol(code)
    out = [sym]
    if len(sym) >= 4 and sym.endswith("Q"):
        out.append(sym[:-1])  # ``SAVEQ`` traded as ``SAVE`` until its bankruptcy
    return out


def alpaca_root(root: Path | str | None = None) -> Path:
    return raw_root(root) / "raw" / "alpaca" / "bars_1m" / "US"


def _day_paths(day: date, root: Path | str | None) -> tuple[Path, Path]:
    base = alpaca_root(root) / f"{day:%Y}"
    return base / f"{day:%Y-%m-%d}.parquet", base / f"{day:%Y-%m-%d}.requested.json"


def _session_bounds(day: date) -> tuple[str, str]:
    """Regular session [09:30, 16:00) New York, as UTC ISO strings (DST-correct)."""
    open_ = pd.Timestamp(f"{day:%Y-%m-%d} 09:30", tz=_SESSION_TZ).tz_convert("UTC")
    close = pd.Timestamp(f"{day:%Y-%m-%d} 16:00", tz=_SESSION_TZ).tz_convert("UTC")
    return open_.strftime("%Y-%m-%dT%H:%M:%SZ"), close.strftime("%Y-%m-%dT%H:%M:%SZ")


def requests_getter(key: str, secret: str, *, per_minute: int = 190) -> Getter:
    """Live getter: auth headers, 429/5xx retry with backoff, client-side pacing."""
    import threading

    import requests

    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    gap = 60.0 / per_minute
    lock = threading.Lock()
    next_slot = [0.0]

    def _pace() -> None:
        with lock:  # reserve the next send slot; safe across archive worker threads
            now = time.monotonic()
            slot = max(now, next_slot[0])
            next_slot[0] = slot + gap
        if slot > now:
            time.sleep(slot - now)

    def get(url: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(6):
            _pace()
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=60)
            except requests.RequestException:
                time.sleep(2**attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                time.sleep(2**attempt)
                continue
            resp.raise_for_status()
            out: dict[str, Any] = resp.json()
            return out
        raise RuntimeError(f"alpaca bars: gave up after retries ({params.get('start')})")

    return get


def fetch_day(
    symbols: Iterable[str],
    day: date,
    *,
    getter: Getter,
    feed: str = "sip",
    asof: date | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Every regular-session 1-minute bar of ``day`` for ``symbols`` (Alpaca symbols), the
    symbols being resolved as they were named on ``asof`` (default: ``day`` itself)."""
    start, end = _session_bounds(day)
    syms = sorted(set(symbols))
    out: dict[str, list[dict[str, Any]]] = {}
    for i in range(0, len(syms), _MAX_SYMBOLS):
        params: dict[str, Any] = {
            "symbols": ",".join(syms[i : i + _MAX_SYMBOLS]),
            "timeframe": "1Min",
            "start": start,
            "end": end,
            "feed": feed,
            "adjustment": "raw",
            "asof": f"{asof or day:%Y-%m-%d}",
            "limit": 10000,
        }
        while True:
            page = getter(BARS_URL, params)
            for sym, bars in (page.get("bars") or {}).items():
                out.setdefault(sym, []).extend(bars)
            token = page.get("next_page_token")
            if not token:
                break
            params = {**params, "page_token": token}
    return out


def _to_frame(
    by_symbol: Mapping[str, list[dict[str, Any]]], codes: Mapping[str, str], asof: date
) -> pd.DataFrame:
    rows = [
        {
            "code": codes[sym],
            "symbol": sym,
            "asof": f"{asof:%Y-%m-%d}",
            "ts": b["t"],
            "open": b["o"],
            "high": b["h"],
            "low": b["l"],
            "close": b["c"],
            "volume": b["v"],
            "trades": b.get("n"),
            "vwap": b.get("vw"),
        }
        for sym, bars in by_symbol.items()
        if sym in codes
        for b in bars
    ]
    if not rows:
        return _empty()
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    for col in ("open", "high", "low", "close", "volume", "trades", "vwap"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df[BAR_COLS]


def _empty() -> pd.DataFrame:
    df = pd.DataFrame({c: pd.Series(dtype="float64") for c in BAR_COLS})
    return df.astype(
        {"code": "object", "symbol": "object", "asof": "object", "ts": "datetime64[ns, UTC]"}
    )


def _archive_day(
    day: date,
    codes_wanted: Iterable[str],
    *,
    getter: Getter,
    root: Path | str | None,
    feed: str,
    asof: Mapping[str, date] | None,
) -> dict[str, int]:
    bars_path, req_path = _day_paths(day, root)
    done: set[str] = set(json.loads(req_path.read_text())) if req_path.exists() else set()
    wanted = set(codes_wanted)
    todo = sorted(wanted - done)
    stats = {"days_written": 0, "codes_fetched": 0, "codes_empty": 0}
    stats["codes_skipped"] = len(wanted & done)
    if not todo:
        return stats

    def fetch(codes: Mapping[str, str], when: date) -> pd.DataFrame:
        return _to_frame(fetch_day(codes, day, getter=getter, feed=feed, asof=when), codes, when)

    # pass 1: resolve every code as named on the session date — one batch, covers most names
    parts = [fetch({alpaca_symbol(c): c for c in todo}, day)]
    missing = [c for c in todo if c not in set(parts[0]["code"])]
    # pass 2: renamed names — resolve as of the date the EODHD code was the live ticker
    groups: dict[date, list[str]] = {}
    for c in missing:
        when = (asof or {}).get(c)
        if when is not None and when != day:
            groups.setdefault(when, []).append(c)
    for when, members in sorted(groups.items()):
        parts.append(fetch({alpaca_symbol(c): c for c in members}, when))
    got = set().union(*(set(f["code"]) for f in parts))
    # pass 3: bankrupt names — the pre-bankruptcy ticker (EODHD's late Q suffix stripped)
    retry = {sym: c for c in todo if c not in got for sym in _fallback_symbols(c)[1:]}
    if retry:
        parts.append(fetch(retry, day))
    frame = pd.concat(parts, ignore_index=True)
    frame = frame.drop_duplicates(subset=["code", "ts"], keep="first")
    got = set(frame["code"])
    stats["codes_fetched"] = len(got)
    stats["codes_empty"] = len(set(todo) - got)
    bars_path.parent.mkdir(parents=True, exist_ok=True)
    if bars_path.exists():
        frame = pd.concat([pd.read_parquet(bars_path), frame], ignore_index=True)
        frame = frame.drop_duplicates(subset=["code", "ts"], keep="last")
    tmp = bars_path.with_suffix(".tmp")
    frame.sort_values(["code", "ts"]).to_parquet(tmp, index=False)
    tmp.replace(bars_path)
    req_path.write_text(json.dumps(sorted(done | set(todo))))
    stats["days_written"] = 1
    return stats


def archive_symbol_days(
    wanted: Mapping[date, Iterable[str]],
    *,
    getter: Getter,
    root: Path | str | None = None,
    feed: str = "sip",
    asof: Mapping[str, date] | None = None,
    workers: int = 1,
) -> dict[str, int]:
    """Fetch and persist the requested (day → EODHD codes); already-requested codes are skipped.

    Resolution, per session date: (1) every code as named on that date; (2) codes still empty,
    as of ``asof[code]`` — the date the EODHD code was the live ticker (EODHD files a name under
    its LAST ticker: Coterra's 2016 history sits under ``CTRA``, it traded as ``COG``); (3) the
    pre-bankruptcy ticker for late-``Q`` codes. The ``asof`` column records which resolution
    produced each bar. Pass 1 can hit a DIFFERENT company where a ticker was later reused —
    consumers must reconcile against daily bars (see the contract). ``workers`` > 1 archives
    dates concurrently (the getter must be thread-safe, as :func:`requests_getter` is).

    Returns counters: ``days_written``, ``codes_fetched``, ``codes_empty``, ``codes_skipped``."""
    from concurrent.futures import ThreadPoolExecutor

    total = {"days_written": 0, "codes_fetched": 0, "codes_empty": 0, "codes_skipped": 0}

    def one(day: date) -> dict[str, int]:
        return _archive_day(day, wanted[day], getter=getter, root=root, feed=feed, asof=asof)

    if workers <= 1:
        results = [one(d) for d in sorted(wanted)]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, sorted(wanted)))
    for st in results:
        for k in total:
            total[k] += st[k]
    return total


def alpaca_minute_bars(
    day: date | str, codes: Iterable[str] | None = None, *, root: Path | str | None = None
) -> pd.DataFrame:
    """Archived 1-minute bars of one session date (optionally a subset of EODHD codes), raw
    prices, UTC ``ts`` sorted per code. Empty frame when nothing is archived for that day."""
    d = pd.Timestamp(day).date()
    bars_path, _ = _day_paths(d, root)
    if not bars_path.exists():
        return _empty()
    df = pd.read_parquet(bars_path)
    if codes is not None:
        df = df[df["code"].isin(set(codes))]
    return df.sort_values(["code", "ts"]).reset_index(drop=True)[BAR_COLS]


def archived_requests(root: Path | str | None = None) -> dict[date, set[str]]:
    """What has been asked for so far, per session date (the archive's manifest)."""
    out: dict[date, set[str]] = {}
    for p in sorted(alpaca_root(root).glob("*/*.requested.json")):
        out[pd.Timestamp(p.name.split(".")[0]).date()] = set(json.loads(p.read_text()))
    return out
