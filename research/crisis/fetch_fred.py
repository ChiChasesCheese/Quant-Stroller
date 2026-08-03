"""Acquire a keyless, long-history FRED macro panel for crisis / bubble turning-point research.

Motivation
----------
Ken Fisher's account of calling the 2000 top and the 2002 bottom rests on a handful of
observable macro axes rather than on price patterns:

* **capital supply/demand** — net equity issuance drains the float (his stated #1 axis);
* **yield curve** — the inversion lead that precedes most post-war recessions;
* **credit / financial conditions** — how fragile the funding side is;
* **liquidity / money** — his 2002 bottom trigger was M2 growth running above inflation;
* **sentiment / real economy** — the confirmation layer.

This script downloads the free FRED series covering those axes and archives them into the
local data lake at ``data/raw/fred/<SERIES_ID>.parquet``.

Endpoint
--------
The keyless CSV endpoint ``https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID>`` needs no
API key. If it fails we fall back to the HTML table at ``https://fred.stlouisfed.org/data/<ID>.txt``
(which 301-redirects to a rendered table page — we parse the ``<tr>`` rows out of it).

POINT-IN-TIME HONESTY (read before using any of this in a backtest)
-------------------------------------------------------------------
The plain fredgraph endpoint returns the **latest revised** vintage of a series, not what was
observable on the date attached to each row. For anything marked ``revised_risk: true`` in the
manifest that makes naive use a look-ahead bug:

* ``USREC`` / ``USRECD`` are the worst offender — NBER assigns turning points retroactively,
  often 6-18 months late. A "recession flag" read off this file is pure hindsight.
* Monetary and price aggregates (``M2SL``, ``CPIAUCSL``, ``PCEPI``, ...) get benchmark and
  seasonal-factor revisions that rewrite years of history.
* Z.1 flow-of-funds (the equity-issuance axis) is revised heavily and published with a lag of
  about one quarter.
* The Chicago Fed conditions indices (``NFCI``, ``ANFCI``, ``NFCICREDIT``, ``NFCILEVERAGE``) and
  ``STLFSI4`` are *re-estimated over their whole history* at every weekly release.
* OECD MEI international rates (``IRLTLT01*``, ``IR3TIB01*``) are restated.

Revised series may only enter a backtest through the existing vintage adapter,
``src/quant/data/macro/sources/alfred_src.py``. Series marked ``revised_risk: false``
(constant-maturity Treasury yields, Moody's/ICE corporate yields and spreads, policy rates,
market prices, index levels) are as-published and safe to use directly.

Usage
-----
    uv run python research/crisis/fetch_fred.py
    uv run python research/crisis/fetch_fred.py --force
    uv run python research/crisis/fetch_fred.py --only DGS10,T10Y3M
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "raw" / "fred"
DEFAULT_MANIFEST = Path(__file__).resolve().parent / "fred_manifest.json"

CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
TXT_URL = "https://fred.stlouisfed.org/data/{sid}.txt"
PAGE_URL = "https://fred.stlouisfed.org/series/{sid}"

USER_AGENT = "quant-research/1.0 (crisis-regime factor study; contact via repo)"
TIMEOUT = 60


@dataclass(frozen=True)
class Series:
    """One FRED series and the honesty metadata we must carry with it."""

    sid: str
    axis: str
    revised_risk: bool
    note: str = ""


# ---------------------------------------------------------------------------
# Registry.
#
# `revised_risk` is the load-bearing field: True == the published value for a past date can
# still change, so the file is NOT point-in-time and must go through the ALFRED vintage
# adapter. False == as-published (rates, spreads, market prices), safe to use directly.
# ---------------------------------------------------------------------------
SERIES: tuple[Series, ...] = (
    # --- YIELD CURVE / RATES -------------------------------------------------
    # The ~80%-accurate recession lead in the Fisher method. None of these are revised.
    Series("DGS10", "rates", False, "10y CMT, daily, 1962+"),
    Series("DGS2", "rates", False, "2y CMT, daily, 1976+"),
    Series("DGS1", "rates", False, "1y CMT, daily, 1962+"),
    Series("DGS3MO", "rates", False, "3m CMT, daily, 1981+"),
    Series("DTB3", "rates", False, "3m T-bill secondary market, daily, 1954+"),
    Series("DGS30", "rates", False, "30y CMT, daily, 1977+ (gap 2002-2006)"),
    Series("FEDFUNDS", "rates", False, "effective fed funds, monthly, 1954+"),
    Series("DFF", "rates", False, "effective fed funds, daily, 1954+"),
    Series("T10Y3M", "rates", False, "10y-3m spread, daily, 1982+"),
    Series("T10Y2Y", "rates", False, "10y-2y spread, daily, 1976+"),
    Series("GS10", "rates", False, "10y CMT MONTHLY, 1953+ — pre-1962 curve history"),
    Series("GS1", "rates", False, "1y CMT MONTHLY, 1953+ — pre-1962 curve history"),
    Series("TB3MS", "rates", False, "3m T-bill MONTHLY, 1934+ — the longest short rate"),
    Series("MPRIME", "rates", False, "bank prime loan rate, monthly, 1949+ (added)"),
    Series("DPRIME", "rates", False, "bank prime loan rate, daily, 1955+ (added)"),
    Series("MORTGAGE30US", "rates", False, "30y fixed mortgage, weekly, 1971+ (added)"),
    # --- GLOBAL RATES --------------------------------------------------------
    # Fisher cross-checked the UK curve; we want cross-market generality.
    # OECD MEI series are restated => revised_risk True.
    Series("IRLTLT01GBM156N", "global_rates", True, "UK 10y govt, monthly, 1960+ (OECD MEI)"),
    Series("IRLTLT01JPM156N", "global_rates", True, "JP 10y govt, monthly, 1989+ (OECD MEI)"),
    Series("IRLTLT01DEM156N", "global_rates", True, "DE 10y govt, monthly, 1956+ (OECD MEI)"),
    Series("IRLTLT01CAM156N", "global_rates", True, "CA 10y govt, monthly, 1955+ (OECD MEI)"),
    Series("IRLTLT01FRM156N", "global_rates", True, "FR 10y govt, monthly, 1960+ (OECD MEI)"),
    Series("IR3TIB01GBM156N", "global_rates", True, "UK 3m interbank, monthly, 1957+"),
    Series("IR3TIB01JPM156N", "global_rates", True, "JP 3m interbank, monthly, 2002+ (short!)"),
    Series("IR3TIB01DEM156N", "global_rates", True, "DE/EA 3m interbank, monthly, 1960+"),
    Series("INTDSRJPM193N", "global_rates", False, "BoJ discount rate, monthly, 1953+"),
    # --- CREDIT / FINANCIAL CONDITIONS --------------------------------------
    Series("BAA", "credit", False, "Moody's Baa corporate yield, monthly, 1919+"),
    Series("AAA", "credit", False, "Moody's Aaa corporate yield, monthly, 1919+"),
    Series("BAA10Y", "credit", False, "Baa - 10y Treasury spread, daily, 1986+"),
    Series("AAA10Y", "credit", False, "Aaa - 10y Treasury spread, daily, 1983+ (added)"),
    Series("AAAFF", "credit", False, "Aaa - fed funds spread, daily, 1983+"),
    Series("DBAA", "credit", False, "Moody's Baa yield DAILY, 1986+ (added)"),
    Series("DAAA", "credit", False, "Moody's Aaa yield DAILY, 1983+ (added)"),
    Series("BAMLH0A0HYM2", "credit", False, "ICE BofA US HY OAS — LICENSE-TRUNCATED to ~3y"),
    Series("BAMLC0A0CM", "credit", False, "ICE BofA US IG OAS — LICENSE-TRUNCATED to ~3y"),
    Series("TEDRATE", "credit", False, "TED spread, daily, 1986-2022 (discontinued)"),
    Series("NFCI", "credit", True, "Chicago Fed NFCI, weekly, 1971+ — re-estimated every release"),
    Series("ANFCI", "credit", True, "adjusted NFCI, weekly, 1971+ — re-estimated"),
    Series("NFCICREDIT", "credit", True, "NFCI credit subindex, weekly, 1971+ — re-estimated"),
    Series("NFCILEVERAGE", "credit", True, "NFCI leverage subindex, weekly, 1971+ — re-estimated"),
    Series("STLFSI4", "credit", True, "St. Louis Fed financial stress, weekly, 1993+ — re-est."),
    Series("DRTSCILM", "credit", False, "SLOOS: net % tightening C&I to large firms, Q, 1990+"),
    Series("TOTBKCR", "credit", True, "bank credit, all commercial banks, weekly, 1973+ (added)"),
    Series("BUSLOANS", "credit", True, "C&I loans, monthly, 1947+ (added)"),
    Series("TOTCI", "credit", True, "C&I loans, weekly, 1973+ (added)"),
    # --- LIQUIDITY / MONEY ---------------------------------------------------
    # Fisher's 2002 bottom signal: M2 growth running above inflation.
    Series("M2SL", "liquidity", True, "M2 SA, monthly, 1959+ — benchmark-revised"),
    Series("M2REAL", "liquidity", True, "real M2, monthly, 1959+ — revised"),
    Series("M1SL", "liquidity", True, "M1 SA, monthly, 1959+ — 2020 definition break + revised"),
    Series("BOGMBASE", "liquidity", True, "monetary base, monthly, 1959+ — revised"),
    Series("WALCL", "liquidity", False, "Fed total assets, weekly, 2002+ (H.4.1, as-published)"),
    Series("CPIAUCSL", "liquidity", True, "CPI all items SA, monthly, 1947+ — seasonal revisions"),
    Series("CPILFESL", "liquidity", True, "core CPI SA, monthly, 1957+ — seasonal revisions"),
    Series("PCEPI", "liquidity", True, "PCE price index, monthly, 1959+ — revised"),
    # --- CAPITAL SUPPLY / DEMAND (Fisher's #1 axis) -------------------------
    # Z.1 flow of funds. Heavily revised, ~1 quarter publication lag.
    Series(
        "NCBCEBQ027S",
        "issuance",
        True,
        "nonfin corp business; corporate equities; liability, TRANSACTIONS (net issues), Q 1946+",
    ),
    Series(
        "BOGZ1FU103164103Q",
        "issuance",
        True,
        "same net-issues flow, unadjusted Z.1 code, Q 1946+ (cross-check)",
    ),
    Series(
        "NCBEILQ027S",
        "issuance",
        True,
        "nonfin corp business; corporate equities; liability LEVEL (market value), Q 1945+ "
        "— added: the denominator that turns net issues into a % of float",
    ),
    # --- SENTIMENT / REAL ECONOMY -------------------------------------------
    Series("UMCSENT", "sentiment", True, "U. Michigan sentiment, monthly, 1952+ (gaps pre-1978)"),
    Series("USREC", "sentiment", True, "NBER recession indicator, monthly, 1854+ — RETROACTIVE"),
    Series("USRECD", "sentiment", True, "NBER recession indicator, daily, 1854+ — RETROACTIVE"),
    Series("USSLIND", "sentiment", True, "Fed leading index, monthly, 1982+ — model, revised"),
    Series("RECPROUSM156N", "sentiment", True, "smoothed recession probs, monthly, 1967+ (added)"),
    Series("UNRATE", "sentiment", True, "unemployment rate, monthly, 1948+ — revised"),
    Series("ICSA", "sentiment", True, "initial claims SA, weekly, 1967+ — revised"),
    Series("PERMIT", "sentiment", True, "building permits, monthly, 1960+ — revised"),
    Series("INDPRO", "sentiment", True, "industrial production, monthly, 1919+ — revised"),
    Series("PAYEMS", "sentiment", True, "nonfarm payrolls, monthly, 1939+ (added) — revised"),
    Series("GDP", "sentiment", True, "nominal GDP, Q 1947+ (added) — revised"),
    Series("GDPC1", "sentiment", True, "real GDP, Q 1947+ (added) — revised"),
    # --- EQUITY LEVEL / VOL (reference, CAPE cross-check) -------------------
    Series("SP500", "equity", False, "S&P 500 — LICENSE-TRUNCATED to trailing 10y"),
    Series("NASDAQCOM", "equity", False, "Nasdaq Composite, daily, 1971+ — spans the 2000 top"),
    Series("DJIA", "equity", False, "Dow Jones Industrial — LICENSE-TRUNCATED to 10y (added)"),
    Series("VIXCLS", "equity", False, "CBOE VIX close, daily, 1990+ (added)"),
    Series("DTWEXBGS", "equity", False, "broad trade-weighted USD, daily, 2006+ (added)"),
)

# Requested but absent from FRED under these ids — kept so the manifest is honest about them.
KNOWN_MISSING: dict[str, str] = {
    "WILL5000IND": "404 — the Wilshire 5000 ids were retired from FRED; no free replacement "
    "with full history (WILL5000PR / WILL5000INDFC / WILL5000PRFC also 404). "
    "Use NASDAQCOM + SP500 instead.",
    "BOGZ1FA103164103Q": "404 — the FA-prefixed Z.1 code does not resolve on fredgraph. "
    "The same net-issues flow IS available as NCBCEBQ027S and BOGZ1FU103164103Q.",
}

# Verified by probe: FRED serves only a trailing window for these regardless of `cosd`/endpoint.
# This is a vendor licensing restriction, not a bug in this script.
LICENSE_TRUNCATED: dict[str, str] = {
    "SP500": "S&P DJI licence: trailing 10 years only",
    "DJIA": "S&P DJI licence: trailing 10 years only",
    "BAMLH0A0HYM2": "ICE BofA licence: trailing ~3 years only",
    "BAMLC0A0CM": "ICE BofA licence: trailing ~3 years only",
}

_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_ROW_RE = re.compile(
    r'<th scope="row"[^>]*>\s*(\d{4}-\d{2}-\d{2})\s*</th>\s*<td[^>]*>\s*([^<]*?)\s*</td>',
    re.IGNORECASE,
)


def _parse_csv(text: str) -> pd.DataFrame:
    """Parse a fredgraph CSV body into ``[date, value]``.

    The header's first column is ``observation_date`` (current) or ``DATE`` (legacy); the
    second column is named after the series id. FRED writes ``.`` for a missing observation.
    """
    from io import StringIO

    frame = pd.read_csv(StringIO(text), na_values=["."], keep_default_na=True)
    if frame.shape[1] < 2:
        raise ValueError(f"expected >=2 columns, got {list(frame.columns)}")
    frame = frame.iloc[:, :2]
    frame.columns = ["date", "value"]
    return frame


def _parse_html_table(text: str) -> pd.DataFrame:
    """Parse the ``/data/<ID>.txt`` fallback, which redirects to a rendered HTML table."""
    rows = _ROW_RE.findall(text)
    if not rows:
        raise ValueError("no observation rows found in HTML table")
    frame = pd.DataFrame(rows, columns=["date", "value"])
    frame["value"] = frame["value"].replace(".", pd.NA)
    return frame


def _normalise(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce").astype("float64")
    frame = frame.dropna(subset=["date"])
    frame = frame.sort_values("date").reset_index(drop=True)
    return frame[["date", "value"]]


def _guess_frequency(dates: pd.Series) -> str:
    if len(dates) < 3:
        return "unknown"
    days = float(dates.diff().dt.days.dropna().median())
    if days <= 1.5:
        return "daily"
    if days <= 4.0:
        return "business_daily"
    if days <= 10.0:
        return "weekly"
    if days <= 20.0:
        return "biweekly"
    if days <= 45.0:
        return "monthly"
    if days <= 135.0:
        return "quarterly"
    if days <= 400.0:
        return "annual"
    return f"irregular_{days:.0f}d"


def _http_get(url: str, *, timeout: int = TIMEOUT) -> tuple[int, str]:
    """GET ``url`` by shelling out to ``curl``; return ``(status_code, body)``.

    Deliberately NOT ``requests``/``httpx``. From several of our networks urllib3 hangs
    until read-timeout against ``fred.stlouisfed.org`` (and httpx with ``http2=True`` gets
    ``HTTP/2 INTERNAL_ERROR``), while ``curl --http1.1`` returns in ~0.1s. The failure is in
    protocol negotiation, not in FRED, so pinning HTTP/1.1 via curl is the fix. Keep it.
    """
    proc = subprocess.run(
        [
            "curl",
            "--silent",
            "--show-error",
            "--location",
            "--http1.1",
            "--max-time",
            str(timeout),
            "--header",
            f"User-Agent: {USER_AGENT}",
            "--write-out",
            "\n%{http_code}",
            url,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"curl exit {proc.returncode}: {proc.stderr.strip()[:200]}")
    body, _, code = proc.stdout.rpartition("\n")
    try:
        return int(code.strip()), body
    except ValueError as exc:
        raise RuntimeError(f"unparseable curl status {code!r}") from exc


def _fetch_description(sid: str) -> str:
    """Best-effort scrape of the human-readable title from the FRED series page."""
    try:
        status, text = _http_get(PAGE_URL.format(sid=sid))
    except RuntimeError:
        return ""
    if status != 200:
        return ""
    match = _TITLE_RE.search(text)
    if not match:
        return ""
    title = " ".join(match.group(1).split())
    title = title.split("| FRED")[0].strip()
    return re.sub(rf"\s*\({re.escape(sid)}\)\s*$", "", title).strip()


def _download(sid: str) -> tuple[pd.DataFrame, str]:
    """Return ``([date, value], endpoint_used)``; raise on total failure."""
    errors: list[str] = []
    try:
        status, text = _http_get(CSV_URL.format(sid=sid))
        if status == 200 and not text.lstrip().startswith("<"):
            return _normalise(_parse_csv(text)), "fredgraph.csv"
        errors.append(f"fredgraph.csv HTTP {status}")
    except (RuntimeError, ValueError) as exc:
        errors.append(f"fredgraph.csv {type(exc).__name__}: {exc}")

    try:
        status, text = _http_get(TXT_URL.format(sid=sid))
        if status == 200:
            return _normalise(_parse_html_table(text)), "data/<id>.txt"
        errors.append(f"data/<id>.txt HTTP {status}")
    except (RuntimeError, ValueError) as exc:
        errors.append(f"data/<id>.txt {type(exc).__name__}: {exc}")

    raise RuntimeError("; ".join(errors))


def _describe(frame: pd.DataFrame) -> dict[str, object]:
    valid = frame.dropna(subset=["value"])
    return {
        "n_obs": len(frame),
        "n_missing": int(frame["value"].isna().sum()),
        "first_date": frame["date"].iloc[0].strftime("%Y-%m-%d") if len(frame) else None,
        "last_date": frame["date"].iloc[-1].strftime("%Y-%m-%d") if len(frame) else None,
        "first_valid_date": valid["date"].iloc[0].strftime("%Y-%m-%d") if len(valid) else None,
        "last_valid_date": valid["date"].iloc[-1].strftime("%Y-%m-%d") if len(valid) else None,
        "frequency": _guess_frequency(frame["date"]),
    }


def _entry(spec: Series, out_path: Path) -> dict[str, object]:
    return {
        "series_id": spec.sid,
        "axis": spec.axis,
        "revised_risk": spec.revised_risk,
        "note": spec.note,
        "url": CSV_URL.format(sid=spec.sid),
        "page_url": PAGE_URL.format(sid=spec.sid),
        "path": str(out_path.relative_to(REPO_ROOT)),
    }


def run(
    out_dir: Path,
    manifest_path: Path,
    *,
    force: bool = False,
    delay: float = 0.6,
    only: set[str] | None = None,
) -> dict[str, object]:
    out_dir.mkdir(parents=True, exist_ok=True)

    specs = [s for s in SERIES if only is None or s.sid in only]
    entries: dict[str, dict[str, object]] = {}

    for idx, spec in enumerate(specs, start=1):
        out_path = out_dir / f"{spec.sid}.parquet"
        entry = _entry(spec, out_path)

        if out_path.exists() and not force:
            try:
                frame = pd.read_parquet(out_path)
                entry.update(_describe(frame))
                entry["ok"] = True
                entry["cached"] = True
                entry["description"] = ""
                entries[spec.sid] = entry
                print(f"[{idx:3d}/{len(specs)}] {spec.sid:<18} cached ({entry['n_obs']} obs)")
                continue
            except Exception as exc:
                print(f"[{idx:3d}/{len(specs)}] {spec.sid:<18} cache unreadable ({exc}); refetch")

        try:
            frame, endpoint = _download(spec.sid)
        except RuntimeError as exc:
            entry.update({"ok": False, "error": str(exc), "n_obs": 0})
            entries[spec.sid] = entry
            print(f"[{idx:3d}/{len(specs)}] {spec.sid:<18} FAILED: {exc}")
            time.sleep(delay)
            continue

        frame.to_parquet(out_path, index=False)
        time.sleep(delay)
        description = _fetch_description(spec.sid)
        entry.update(_describe(frame))
        entry.update(
            {"ok": True, "cached": False, "endpoint": endpoint, "description": description}
        )
        if spec.sid in LICENSE_TRUNCATED:
            entry["license_truncated"] = LICENSE_TRUNCATED[spec.sid]
        entries[spec.sid] = entry
        print(
            f"[{idx:3d}/{len(specs)}] {spec.sid:<18} ok  {entry['n_obs']:>6} obs  "
            f"{entry['first_date']} -> {entry['last_date']}  ({entry['frequency']})"
        )
        time.sleep(delay)

    for sid, reason in KNOWN_MISSING.items():
        if only is not None and sid not in only:
            continue
        entries[sid] = {
            "series_id": sid,
            "ok": False,
            "error": reason,
            "axis": "unresolved",
            "revised_risk": None,
            "n_obs": 0,
            "url": CSV_URL.format(sid=sid),
        }

    ok = [e for e in entries.values() if e.get("ok")]
    failed = [e for e in entries.values() if not e.get("ok")]

    by_axis: dict[str, dict[str, object]] = {}
    for entry in ok:
        axis = str(entry["axis"])
        first = entry.get("first_valid_date") or entry.get("first_date")
        bucket = by_axis.setdefault(axis, {"n_series": 0, "earliest_date": None})
        bucket["n_series"] = int(bucket["n_series"]) + 1  # type: ignore[arg-type]
        current = bucket["earliest_date"]
        if first is not None and (current is None or str(first) < str(current)):
            bucket["earliest_date"] = first

    manifest: dict[str, object] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "source": "Federal Reserve Bank of St. Louis (FRED)",
        "endpoint": CSV_URL,
        "fallback_endpoint": TXT_URL,
        "api_key_required": False,
        "out_dir": str(out_dir.relative_to(REPO_ROOT)),
        "n_requested": len(entries),
        "n_ok": len(ok),
        "n_failed": len(failed),
        "point_in_time_warning": (
            "revised_risk=true means the file is the LATEST REVISED vintage and is NOT "
            "point-in-time. Route those series through "
            "src/quant/data/macro/sources/alfred_src.py before any backtest. "
            "revised_risk=false series (Treasury/corporate yields, spreads, policy rates, "
            "market prices) are as-published and safe to use directly."
        ),
        "license_truncated": LICENSE_TRUNCATED,
        "coverage_by_axis": by_axis,
        "series": entries,
    }

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n")

    print(f"\n{len(ok)} ok / {len(failed)} failed -> {manifest_path}")
    for axis, bucket in sorted(by_axis.items()):
        print(f"  {axis:<14} {bucket['n_series']:>3} series, earliest {bucket['earliest_date']}")
    if failed:
        print("\nfailed:")
        for entry in failed:
            print(f"  {entry['series_id']}: {entry.get('error')}")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="parquet output dir")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="manifest path")
    parser.add_argument("--force", action="store_true", help="re-download series already on disk")
    parser.add_argument("--delay", type=float, default=0.6, help="seconds between requests")
    parser.add_argument("--only", type=str, default=None, help="comma-separated series ids")
    args = parser.parse_args(argv)

    only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    run(args.out, args.manifest, force=args.force, delay=args.delay, only=only)
    return 0


if __name__ == "__main__":
    sys.exit(main())
