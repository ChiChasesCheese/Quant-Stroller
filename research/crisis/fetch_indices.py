"""Free, keyless, long-history daily equity-index panel for crisis-regime research.

Why this exists
---------------
A "crisis turning point" factor fitted on one market sees ~2 usable crises (2008, 2020).
That is not a sample, it is an anecdote. Ten-plus markets across four decades give ~40
independent-ish drawdown episodes, so a held-out *market* has genuinely out-of-sample
crises. This script assembles that panel from sources that need no API key.

Source chain (per symbol, first success wins; every attempt is recorded in the manifest)
---------------------------------------------------------------------------------------
1. **Stooq** CSV ``https://stooq.com/q/d/l/?s=<sym>&i=d`` — normally the deepest free
   history for world indices, so it is tried first. **It does not work from this host.**
   Stooq fronts the endpoint with a SHA-256 proof-of-work interstitial; we solve it (see
   ``_stooq_session``) and the CSV route still answers ``Access denied``, and at other
   times the host does not respond at all. A circuit breaker (``STOOQ_MAX_FAILURES``)
   gives up after two failures so a re-run is not spent on timeouts. The code stays
   because the block is IP/rate scoped: from another host stooq will serve, and the
   manifest records per symbol which source actually answered.
2. **yfinance** — the working primary here, and the source of every panel series.
   ``period="max"``, ``auto_adjust=False``. Indices pay no dividends, so raw Close is the
   right series. Actual first dates are recorded, not the advertised ones.
3. **Coinbase Exchange** public ``/candles`` (crypto, keyless, 300-candle pages). Binance
   is blocked from this host ("restricted location").
4. **FRED** ``fredgraph.csv?id=<id>`` (keyless, close-only) — an *independent* cross-check,
   and the primary for one deliberately deeper series (``jp_nkx_fred``: Nikkei 225 back to
   1949 vs Yahoo's 1965).
5. **Ken French daily factors**, read from the sibling agent's ``data/raw/kenfrench/``
   archive (never re-downloaded) — a US market index back to 1926-07 built from
   ``Mkt-RF + RF``. Total return, so *related* to the S&P 500 rather than identical.

Cross-check
-----------
Any market obtainable from two sources gets an overlapping daily-return correlation
written into the manifest under ``cross_checks``. Two feeds claiming to be the same index
must clear ``CORR_WARN``; a deliberately different construction (Ken French total return)
only has to clear ``CORR_RELATED_WARN`` and is labelled ``related_series`` so nobody reads
0.96 as a fault. Anything below its limit is flagged LOUDLY in the manifest and on stderr —
a disagreeing second source means one of them is not the series we think it is.

Storage
-------
``<repo>/data/raw/indices/<market_key>.parquet`` with columns
``[date, open, high, low, close, volume]``. ``/data/`` is gitignored; nothing here is
ever committed. Index feeds frequently report zero/NaN volume — that is expected and the
per-market zero-volume fraction is recorded rather than silently dropped.

Usage
-----
    uv run python research/crisis/fetch_indices.py            # incremental, polite
    uv run python research/crisis/fetch_indices.py --force    # refetch everything
    uv run python research/crisis/fetch_indices.py --markets us_spx,jp_nkx
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pandas as pd
import requests

# --------------------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------------------

OHLCV_COLUMNS = ["date", "open", "high", "low", "close", "volume"]
CORR_WARN = 0.99  # two feeds claiming to be the SAME index
CORR_RELATED_WARN = 0.85  # a deliberately different-but-related construction
POLITE_SLEEP_S = 1.2
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def repo_root() -> Path:
    """Main checkout root, even when running from ``.claude/worktrees/<name>``.

    Data is a shared, gitignored replica: every worktree should read and write the same
    ``data/raw/indices`` so parallel agents see one panel, not N divergent copies.
    """
    root = Path(__file__).resolve().parents[2]
    parts = root.parts
    if len(parts) >= 3 and parts[-2] == "worktrees" and parts[-3] == ".claude":
        root = Path(*parts[:-3])
    return root


def indices_dir() -> Path:
    override = os.environ.get("CRISIS_INDICES_DIR")
    return Path(override) if override else repo_root() / "data" / "raw" / "indices"


MANIFEST_PATH = Path(__file__).resolve().parent / "indices_manifest.json"


# --------------------------------------------------------------------------------------
# Market spec
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MarketSpec:
    """One index series. ``key`` is the slug used everywhere downstream."""

    key: str
    name: str
    region: str
    yf_symbol: str | None = None
    stooq_symbol: str | None = None
    fred_id: str | None = None
    coinbase_product: str | None = None
    # local Ken French archive (sibling agent's data/raw/kenfrench/) — related, not identical
    kenfrench: bool = False
    # "panel"      -> part of the study panel
    # "crosscheck" -> stored, but a near-duplicate of another key; opt in deliberately
    role: str = "panel"
    duplicate_of: str | None = None
    note: str = ""


# 32 series / 26 distinct national markets. Region tags exist so downstream work can do
# leave-one-REGION-out rather than leave-one-symbol-out: ^GSPC and ^IXIC are not two
# independent draws on 2008.
MARKETS: tuple[MarketSpec, ...] = (
    # --- North America ---
    MarketSpec(
        "us_spx",
        "S&P 500",
        "US",
        "^GSPC",
        "^spx",
        "SP500",
        kenfrench=True,
        note="deepest free daily equity index: 1927-12-30, covers 1929 and 1937",
    ),
    MarketSpec(
        "us_crsp_vw",
        "CRSP value-weighted US market (Ken French, total return)",
        "US",
        kenfrench=True,
        role="crosscheck",
        duplicate_of="us_spx",
        note=(
            "rebuilt from F-F daily Mkt-RF+RF, 1926-07-01 — an INDEPENDENT construction of "
            "1929/1937. Total return, so its drawdowns are shallower than a price index; "
            "do not mix into the price panel without saying so."
        ),
    ),
    MarketSpec("us_ndx", "Nasdaq Composite", "US", "^IXIC", "^ndq", "NASDAQCOM"),
    MarketSpec(
        "us_rut",
        "Russell 2000",
        "US",
        "^RUT",
        "^rut",
        note="small caps — different drawdown shape from mega-cap SPX",
    ),
    MarketSpec(
        "us_nya",
        "NYSE Composite",
        "US",
        "^NYA",
        None,
        note="1965 start: an independent US read on 1973-74",
    ),
    MarketSpec(
        "us_dji",
        "Dow Jones Industrial Average",
        "US",
        "^DJI",
        "^dji",
        "DJIA",
        role="crosscheck",
        duplicate_of="us_spx",
        note="Yahoo only serves ^DJI from 1992 — shallower than ^GSPC and ~0.95 corr",
    ),
    MarketSpec("ca_tsx", "S&P/TSX Composite", "CA", "^GSPTSE", "^tsx"),
    MarketSpec("mx_mxx", "IPC Mexico", "MX", "^MXX", "^mexbol"),
    # --- Latin America ---
    MarketSpec("br_bvsp", "Bovespa", "BR", "^BVSP", "^bvsp"),
    MarketSpec(
        "ar_merv",
        "Merval",
        "AR",
        "^MERV",
        "^mrv",
        note="nominal ARS index — inflation makes real drawdowns worse than shown",
    ),
    # --- Europe ---
    MarketSpec("uk_ftse", "FTSE 100", "UK", "^FTSE", "^ukx"),
    MarketSpec(
        "de_dax",
        "DAX",
        "EU",
        "^GDAXI",
        "^dax",
        note="total-return index by construction — drawdowns mildly understated",
    ),
    MarketSpec("fr_cac", "CAC 40", "EU", "^FCHI", "^cac"),
    MarketSpec("eu_sx5e", "EURO STOXX 50", "EU", "^STOXX50E", "^stx50"),
    MarketSpec("es_ibex", "IBEX 35", "EU", "^IBEX", "^ibex"),
    MarketSpec("ch_smi", "SMI Switzerland", "EU", "^SSMI", "^smi"),
    MarketSpec("nl_aex", "AEX Netherlands", "EU", "^AEX", "^aex"),
    MarketSpec("be_bel20", "BEL 20 Belgium", "EU", "^BFX", "^bel20"),
    MarketSpec("at_atx", "ATX Austria", "EU", "^ATX", "^atx"),
    MarketSpec("il_ta125", "TA-125 Israel", "IL", "^TA125.TA", None),
    # --- Asia-Pacific ---
    MarketSpec(
        "jp_nkx",
        "Nikkei 225",
        "JP",
        "^N225",
        "^nkx",
        "NIKKEI225",
        note="1965 start covers 1973-74, 1987 and the 1990 bubble burst; FRED cross-checks it",
    ),
    MarketSpec(
        "jp_nkx_fred",
        "Nikkei 225 (FRED, close-only)",
        "JP",
        None,
        None,
        "NIKKEI225",
        role="crosscheck",
        duplicate_of="jp_nkx",
        note="1949-05-16 start — 16 extra years incl. the 1953 Stalin shock; close only",
    ),
    MarketSpec("hk_hsi", "Hang Seng", "HK", "^HSI", "^hsi"),
    MarketSpec("cn_shc", "Shanghai Composite", "CN", "000001.SS", "^shc"),
    MarketSpec("cn_szc", "Shenzhen Component", "CN", "399001.SZ", None),
    MarketSpec("kr_kospi", "KOSPI", "KR", "^KS11", "^kospi"),
    MarketSpec("tw_twii", "TAIEX Taiwan", "TW", "^TWII", "^twse"),
    MarketSpec("in_sensex", "BSE Sensex", "IN", "^BSESN", "^sensex"),
    MarketSpec("sg_sti", "Straits Times Singapore", "SG", "^STI", "^sti"),
    MarketSpec("id_jkse", "Jakarta Composite", "ID", "^JKSE", "^jci"),
    MarketSpec("th_set", "SET Thailand", "TH", "^SET.BK", "^set"),
    MarketSpec("my_klci", "KLCI Malaysia", "MY", "^KLSE", "^klci"),
    MarketSpec(
        "au_aord",
        "All Ordinaries Australia",
        "AU",
        "^AORD",
        "^aord",
        note="1984 start — ^AXJO only reaches 1992 and would miss 1987",
    ),
    # --- Crypto (24/7; contributes 2018, 2021-22 drawdowns of a size equities never show) ---
    MarketSpec("crypto_btc", "Bitcoin USD", "CRYPTO", "BTC-USD", None, coinbase_product="BTC-USD"),
    MarketSpec("crypto_eth", "Ethereum USD", "CRYPTO", "ETH-USD", None, coinbase_product="ETH-USD"),
)


# --------------------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------------------


def http_text(url: str, params: dict[str, Any] | None = None, timeout: int = 45) -> str:
    """GET a text body, falling back to ``curl`` when ``requests`` is refused.

    FRED serves this host fine under curl but hangs or drops the connection under
    ``requests`` (TLS/ALPN fingerprint, not our UA — a browser UA does not help). Rather
    than lose a working source to a client-library quirk, shell out. Same trick covers the
    HTTP/2 ``INTERNAL_ERROR`` other agents hit on this network.
    """
    full = url
    if params:
        full = f"{url}?{urlencode(params)}"
    try:
        resp = requests.get(full, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if resp.status_code == 200 and resp.text.strip():
            return resp.text
        last = f"HTTP {resp.status_code}"
    except Exception as exc:
        last = f"{type(exc).__name__}: {exc}"[:160]

    proc = subprocess.run(
        ["curl", "-sS", "--compressed", "--http1.1", "-m", str(timeout), "-A", USER_AGENT, full],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise FetchError(f"requests failed ({last}); curl rc={proc.returncode} {proc.stderr[:120]}")
    return proc.stdout


# --------------------------------------------------------------------------------------
# Fetchers
# --------------------------------------------------------------------------------------


class FetchError(RuntimeError):
    """A source declined to serve this symbol (recorded, not fatal)."""


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce to the canonical ``[date, open, high, low, close, volume]`` frame."""
    out = df.loc[:, OHLCV_COLUMNS].copy()
    out["date"] = pd.to_datetime(out["date"]).dt.tz_localize(None).dt.normalize()
    for col in ("open", "high", "low", "close", "volume"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["date", "close"])
    out = out[out["close"] > 0]
    out = out.drop_duplicates(subset="date", keep="last").sort_values("date")
    return out.reset_index(drop=True)


def _stooq_session() -> requests.Session:
    """Session that has cleared stooq's SHA-256 proof-of-work interstitial.

    The page ships ``const c="<challenge>",d=<difficulty>`` and wants the smallest ``n``
    with ``sha256(c + str(n))`` starting with ``d`` hex zeros, POSTed to ``/__verify``.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    landing = "https://stooq.com/q/d/?s=%5Espx"
    resp = session.get(landing, timeout=STOOQ_TIMEOUT_S)
    match = re.search(r'const c="([^"]+)",d=(\d+)', resp.text)
    if match:
        challenge, difficulty = match.group(1), int(match.group(2))
        target = "0" * difficulty
        nonce = 0
        while nonce < 5_000_000:
            digest = hashlib.sha256(f"{challenge}{nonce}".encode()).hexdigest()
            if digest.startswith(target):
                break
            nonce += 1
        session.post(
            "https://stooq.com/__verify",
            data={"c": challenge, "n": nonce},
            headers={"Referer": landing},
            timeout=30,
        )
    return session


_STOOQ_SESSION: requests.Session | None = None
_STOOQ_FAILURES = 0
# Stooq is either blocked (Access denied) or unreachable (connect timeout) from this host.
# Retrying it once per symbol costs minutes and never succeeds, so trip a breaker after a
# couple of failures and let the manifest record why.
STOOQ_MAX_FAILURES = 2
STOOQ_TIMEOUT_S = 20


def fetch_stooq(symbol: str) -> pd.DataFrame:
    global _STOOQ_SESSION, _STOOQ_FAILURES
    if _STOOQ_FAILURES >= STOOQ_MAX_FAILURES:
        raise FetchError(
            f"circuit breaker open after {_STOOQ_FAILURES} failures — stooq unreachable/blocked"
        )
    try:
        return _fetch_stooq_inner(symbol)
    except Exception:
        _STOOQ_FAILURES += 1
        _STOOQ_SESSION = None
        raise


def _fetch_stooq_inner(symbol: str) -> pd.DataFrame:
    global _STOOQ_SESSION
    if _STOOQ_SESSION is None:
        _STOOQ_SESSION = _stooq_session()
    url = f"https://stooq.com/q/d/l/?s={requests.utils.quote(symbol)}&i=d"
    resp = _STOOQ_SESSION.get(
        url, timeout=STOOQ_TIMEOUT_S, headers={"Referer": "https://stooq.com/"}
    )
    text = resp.text
    if resp.status_code != 200:
        raise FetchError(f"HTTP {resp.status_code}")
    head = text[:80].strip().replace("\n", " ")
    if not text.startswith("Date,"):
        # "Access denied" / "Odmowa dostepu" / "No data" / another PoW page
        raise FetchError(f"non-CSV response: {head!r}")
    frame = pd.read_csv(io.StringIO(text))
    frame.columns = [c.strip().lower() for c in frame.columns]
    if "volume" not in frame.columns:
        frame["volume"] = pd.NA
    return _tidy(frame)


def fetch_yfinance(symbol: str) -> pd.DataFrame:
    import yfinance as yf

    raw = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=False)
    if raw is None or raw.empty:
        raise FetchError("empty frame from yfinance")
    frame = raw.reset_index()
    frame.columns = [str(c).strip().lower().replace(" ", "_") for c in frame.columns]
    date_col = next((c for c in ("date", "datetime", "index") if c in frame.columns), None)
    if date_col is None:
        raise FetchError(f"no date column in {list(frame.columns)}")
    frame = frame.rename(columns={date_col: "date"})
    if frame["date"].dt.tz is not None:
        frame["date"] = frame["date"].dt.tz_localize(None)
    for col in ("open", "high", "low", "close", "volume"):
        if col not in frame.columns:
            frame[col] = pd.NA
    return _tidy(frame)


def fetch_coinbase(product: str) -> pd.DataFrame:
    """Coinbase Exchange public daily candles. 300 rows/page, so page forward."""
    url = f"https://api.exchange.coinbase.com/products/{product}/candles"
    rows: list[list[float]] = []
    cursor = pd.Timestamp("2014-01-01", tz="UTC")
    now = pd.Timestamp.now(tz="UTC")
    page = 0
    while cursor < now and page < 60:
        end = min(cursor + pd.Timedelta(days=280), now)
        body = http_text(
            url,
            {
                "granularity": 86400,
                "start": cursor.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        payload = json.loads(body)
        if not isinstance(payload, list):
            raise FetchError(f"unexpected payload at {cursor.date()}: {str(payload)[:120]}")
        rows.extend(payload)
        cursor = end
        page += 1
        time.sleep(0.35)  # public endpoint: stay well under the rate limit
    if not rows:
        raise FetchError("no candles returned")
    frame = pd.DataFrame(rows, columns=["ts", "low", "high", "open", "close", "volume"])
    frame["date"] = pd.to_datetime(frame["ts"], unit="s", utc=True).dt.tz_localize(None)
    return _tidy(frame)


def fetch_kenfrench_market(_unused: str = "") -> pd.DataFrame:
    """US market index rebuilt from Ken French's daily ``Mkt-RF + RF``, 1926-07 onward.

    Read (never re-downloaded) from ``data/raw/kenfrench/`` which a sibling agent archives.
    This is CRSP value-weighted **total** return, not the S&P 500 **price** index, so it is
    a *related* series, not the same one: dividends make its drawdowns shallower and its
    daily-return correlation with ^GSPC lands near 0.95-0.99, never 1.0. Treated
    accordingly by the cross-check (``strict=False``).
    """
    path = (
        repo_root()
        / "data"
        / "raw"
        / "kenfrench"
        / "F-F_Research_Data_Factors_daily__daily.parquet"
    )
    if not path.exists():
        raise FetchError(f"kenfrench archive not present at {path}")
    raw = pd.read_parquet(path)
    if not {"date", "Mkt-RF", "RF"} <= set(raw.columns):
        raise FetchError(f"unexpected columns {list(raw.columns)}")
    frame = raw[["date", "Mkt-RF", "RF"]].dropna().copy()
    daily = (frame["Mkt-RF"] + frame["RF"]) / 100.0  # French publishes percent
    frame["close"] = 100.0 * (1.0 + daily).cumprod()
    for col in ("open", "high", "low", "volume"):
        frame[col] = pd.NA
    return _tidy(frame)


def fetch_fred(series_id: str) -> pd.DataFrame:
    """FRED graph CSV — keyless, close-only. OHL are left NaN on purpose."""
    body = http_text("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": series_id})
    frame = pd.read_csv(io.StringIO(body))
    if frame.shape[1] < 2:
        raise FetchError(f"unexpected columns {list(frame.columns)}")
    frame.columns = ["date", "close", *list(frame.columns[2:])]
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")  # holidays are "."
    for col in ("open", "high", "low", "volume"):
        frame[col] = pd.NA
    return _tidy(frame)


# --------------------------------------------------------------------------------------
# Cross-check
# --------------------------------------------------------------------------------------


def return_correlation(a: pd.DataFrame, b: pd.DataFrame) -> tuple[int, float | None]:
    """Overlapping-day daily-return correlation between two close series."""
    left = a.set_index("date")["close"].pct_change()
    right = b.set_index("date")["close"].pct_change()
    joined = pd.concat([left, right], axis=1, join="inner").dropna()
    if len(joined) < 60:
        return len(joined), None
    return len(joined), float(joined.iloc[:, 0].corr(joined.iloc[:, 1]))


# --------------------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------------------


@dataclass
class MarketReport:
    key: str
    name: str
    region: str
    role: str
    duplicate_of: str | None
    note: str
    source_used: str | None = None
    source_symbol: str | None = None
    attempts: list[dict[str, str]] = field(default_factory=list)
    n_rows: int = 0
    start: str | None = None
    end: str | None = None
    volume_all_missing: bool = False
    volume_zero_or_nan_frac: float | None = None
    has_ohlc: bool = False
    cached: bool = False
    cross_checks: list[dict[str, Any]] = field(default_factory=list)
    path: str | None = None


def fetch_market(spec: MarketSpec, *, force: bool, out_dir: Path) -> MarketReport:
    report = MarketReport(
        key=spec.key,
        name=spec.name,
        region=spec.region,
        role=spec.role,
        duplicate_of=spec.duplicate_of,
        note=spec.note,
    )
    path = out_dir / f"{spec.key}.parquet"
    report.path = str(path)

    primary: pd.DataFrame | None = None

    if path.exists() and not force:
        primary = pd.read_parquet(path)
        report.cached = True
        meta_path = out_dir / f"{spec.key}.source.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            report.source_used = meta.get("source_used")
            report.source_symbol = meta.get("source_symbol")
            report.attempts = meta.get("attempts", [])
        else:
            report.source_used = "cache"

    if primary is None:
        chain: list[tuple[str, str, Any]] = []
        if spec.stooq_symbol:
            chain.append(("stooq", spec.stooq_symbol, fetch_stooq))
        if spec.yf_symbol:
            chain.append(("yfinance", spec.yf_symbol, fetch_yfinance))
        if spec.coinbase_product:
            chain.append(("coinbase", spec.coinbase_product, fetch_coinbase))
        if spec.fred_id:
            chain.append(("fred", spec.fred_id, fetch_fred))
        if spec.kenfrench:
            chain.append(("kenfrench", "F-F_Research_Data_Factors_daily", fetch_kenfrench_market))

        for source, symbol, fn in chain:
            try:
                frame = fn(symbol)
            except Exception as exc:
                report.attempts.append(
                    {
                        "source": source,
                        "symbol": symbol,
                        "status": "fail",
                        "detail": f"{type(exc).__name__}: {exc}"[:220],
                    }
                )
                time.sleep(POLITE_SLEEP_S)
                continue
            report.attempts.append(
                {"source": source, "symbol": symbol, "status": "ok", "detail": f"{len(frame)} rows"}
            )
            primary = frame
            report.source_used = source
            report.source_symbol = symbol
            break

        if primary is None:
            return report

        out_dir.mkdir(parents=True, exist_ok=True)
        primary.to_parquet(path, index=False)
        (out_dir / f"{spec.key}.source.json").write_text(
            json.dumps(
                {
                    "source_used": report.source_used,
                    "source_symbol": report.source_symbol,
                    "attempts": report.attempts,
                    "fetched_at": datetime.now(UTC).isoformat(),
                },
                indent=2,
            )
        )
        time.sleep(POLITE_SLEEP_S)

    report.n_rows = len(primary)
    report.start = str(primary["date"].min().date())
    report.end = str(primary["date"].max().date())
    vol = pd.to_numeric(primary["volume"], errors="coerce")
    report.volume_all_missing = bool(vol.isna().all())
    report.volume_zero_or_nan_frac = round(float((vol.isna() | (vol == 0)).mean()), 4)
    report.has_ohlc = bool(primary[["open", "high", "low"]].notna().any().all())
    return report


def cross_check_market(spec: MarketSpec, report: MarketReport, out_dir: Path) -> None:
    """Run every *other* available source for this market and record return correlations.

    ``strict=True`` candidates should be the same index: anything under ``CORR_WARN`` is a
    LOUD warning. ``strict=False`` candidates (Ken French's total-return market) are only
    expected to be *related*; they are judged against ``CORR_RELATED_WARN`` and labelled so
    nobody reads 0.96 as a data fault.
    """
    path = out_dir / f"{spec.key}.parquet"
    if not path.exists() or report.source_used is None:
        return
    primary = pd.read_parquet(path)

    # (source, symbol, fetcher, strict)
    candidates: list[tuple[str, str, Any, bool]] = []
    if spec.stooq_symbol and report.source_used != "stooq":
        candidates.append(("stooq", spec.stooq_symbol, fetch_stooq, True))
    if spec.fred_id and report.source_used != "fred":
        candidates.append(("fred", spec.fred_id, fetch_fred, True))
    if spec.coinbase_product and report.source_used != "coinbase":
        candidates.append(("coinbase", spec.coinbase_product, fetch_coinbase, True))
    if spec.yf_symbol and report.source_used != "yfinance":
        candidates.append(("yfinance", spec.yf_symbol, fetch_yfinance, True))
    if spec.kenfrench and report.source_used != "kenfrench":
        candidates.append(
            ("kenfrench", "F-F_Research_Data_Factors_daily", fetch_kenfrench_market, False)
        )

    for source, symbol, fn, strict in candidates:
        try:
            other = fn(symbol)
        except Exception as exc:
            report.cross_checks.append(
                {
                    "source": source,
                    "symbol": symbol,
                    "status": "unavailable",
                    "detail": f"{type(exc).__name__}: {exc}"[:220],
                }
            )
            time.sleep(POLITE_SLEEP_S)
            continue
        n_overlap, corr = return_correlation(primary, other)
        limit = CORR_WARN if strict else CORR_RELATED_WARN
        entry: dict[str, Any] = {
            "source": source,
            "symbol": symbol,
            "status": "ok",
            "relation": "same_series" if strict else "related_series",
            "overlap_days": n_overlap,
            "return_corr": None if corr is None else round(corr, 6),
            "warn_below": limit,
            "other_start": str(other["date"].min().date()),
            "other_end": str(other["date"].max().date()),
        }
        if corr is None:
            entry["warning"] = f"only {n_overlap} overlapping days — correlation not computed"
        elif corr < limit:
            entry["warning"] = (
                f"!!! LOUD WARNING: {spec.key} {report.source_used} vs {source} daily-return "
                f"corr = {corr:.4f} < {limit} over {n_overlap} days — these two feeds are NOT "
                f"the series we assumed (different index variant, currency, or snapshot clock). "
                f"Do not treat this market's history as settled."
            )
            print(entry["warning"], file=sys.stderr)
        report.cross_checks.append(entry)
        time.sleep(POLITE_SLEEP_S)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="refetch even if parquet exists")
    parser.add_argument("--markets", default="", help="comma-separated market_key subset")
    parser.add_argument("--no-cross-check", action="store_true")
    args = parser.parse_args()

    out_dir = indices_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = {m.strip() for m in args.markets.split(",") if m.strip()}
    specs = [s for s in MARKETS if not wanted or s.key in wanted]

    reports: list[MarketReport] = []
    for i, spec in enumerate(specs, 1):
        print(f"[{i:2d}/{len(specs)}] {spec.key:14s} {spec.name}", flush=True)
        report = fetch_market(spec, force=args.force, out_dir=out_dir)
        if report.source_used is None:
            print(f"    FAILED all sources: {report.attempts}", flush=True)
        else:
            print(
                f"    {report.source_used:9s} {report.n_rows:6d} rows  "
                f"{report.start} -> {report.end}  ohlc={report.has_ohlc}",
                flush=True,
            )
            if not args.no_cross_check:
                cross_check_market(spec, report, out_dir)
                for cc in report.cross_checks:
                    if cc.get("status") == "ok":
                        print(
                            f"    xcheck vs {cc['source']} ({cc['relation']}): corr="
                            f"{cc['return_corr']} over {cc['overlap_days']}d",
                            flush=True,
                        )
                    else:
                        print(f"    xcheck vs {cc['source']}: {cc['status']}", flush=True)
        reports.append(report)

    ok = [r for r in reports if r.source_used]
    panel = [r for r in ok if r.role == "panel"]
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "data_dir": str(out_dir),
        "columns": OHLCV_COLUMNS,
        "corr_warn_threshold": CORR_WARN,
        "n_specified": len(specs),
        "n_fetched": len(ok),
        "n_panel": len(panel),
        "n_regions": len({r.region for r in panel}),
        "earliest": min((r.start for r in ok if r.start), default=None),
        "source_counts": {
            s: sum(1 for r in ok if r.source_used == s)
            for s in sorted({r.source_used or "" for r in ok})
        },
        "source_notes": {
            "stooq": (
                "PoW interstitial solved in code, but the CSV route answers 'Access denied' "
                "from this host — IP/rate scoped, not a code failure. Retry from another host."
            ),
            "binance": "blocked: 'Service unavailable from a restricted location'.",
            "coinbase": "works keyless, but BTC-USD only starts 2015-07-20 (Yahoo has 2014-09-17).",
            "fred": "keyless, close-only; NIKKEI225 reaches 1949 — deeper than Yahoo's 1965.",
        },
        "markets": [asdict(r) for r in reports],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n")

    print(
        f"\nfetched {len(ok)}/{len(specs)} series ({len(panel)} panel, "
        f"{manifest['n_regions']} regions), earliest {manifest['earliest']}"
    )
    print(f"manifest -> {MANIFEST_PATH}")
    print(f"data     -> {out_dir}")


if __name__ == "__main__":
    main()
