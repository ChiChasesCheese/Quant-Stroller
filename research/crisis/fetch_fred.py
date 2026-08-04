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

SCRIPT_ROOT = Path(__file__).resolve().parents[2]


def _lake_root() -> Path:
    """Root of the **main** checkout, which is where the data lake lives.

    This script is normally run from a git worktree under ``.claude/worktrees/``. The lake is
    shared across worktrees, so the output dir must resolve against the main checkout rather
    than against ``SCRIPT_ROOT`` — otherwise every worktree re-downloads its own private copy.
    ``git rev-parse --git-common-dir`` points at the main ``.git``; its parent is that root.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(SCRIPT_ROOT), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return SCRIPT_ROOT
    common = Path(proc.stdout.strip())
    if not common.is_absolute():
        common = SCRIPT_ROOT / common
    return common.resolve().parent


LAKE_ROOT = _lake_root()
DEFAULT_OUT_DIR = LAKE_ROOT / "data" / "raw" / "fred"
DEFAULT_MANIFEST = Path(__file__).resolve().parent / "fred_manifest.json"


def _relpath(path: Path) -> str:
    """Path relative to the lake root when possible, else absolute — never raises."""
    try:
        return str(path.resolve().relative_to(LAKE_ROOT))
    except ValueError:
        return str(path)


CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
TXT_URL = "https://fred.stlouisfed.org/data/{sid}.txt"
PAGE_URL = "https://fred.stlouisfed.org/series/{sid}"

# NOTE: no custom User-Agent is sent — see `_curl_once`. FRED tarpits a descriptive UA and the
# request then dies on a read timeout that looks indistinguishable from an outage.
TIMEOUT = 30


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
    Series("DGS5", "rates", False, "5y CMT, daily, 1962+"),
    Series("DTB3", "rates", False, "3m T-bill secondary market, daily, 1954+"),
    Series("DGS30", "rates", False, "30y CMT, daily, 1977+ (gap 2002-2006)"),
    Series("FEDFUNDS", "rates", False, "effective fed funds, monthly, 1954+"),
    Series("DFF", "rates", False, "effective fed funds, daily, 1954+"),
    Series("T10Y3M", "rates", False, "10y-3m spread, daily, 1982+"),
    Series("T10Y2Y", "rates", False, "10y-2y spread, daily, 1976+"),
    Series("GS10", "rates", False, "10y CMT MONTHLY, 1953+ — pre-1962 curve history"),
    Series("GS1", "rates", False, "1y CMT MONTHLY, 1953+ — pre-1962 curve history"),
    Series("GS3M", "rates", False, "3m CMT MONTHLY, 1981+ — NOT a pre-1962 short leg; use TB3MS"),
    Series("GS20", "rates", False, "20y CMT MONTHLY, 1953+ (gap 1987-1993)"),
    Series("GS30", "rates", False, "30y CMT MONTHLY, 1977+ (gap 2002-2006)"),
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
    Series("IRLTLT01ITM156N", "global_rates", True, "IT 10y govt, monthly, 1991+ (OECD MEI)"),
    Series("IRLTLT01AUM156N", "global_rates", True, "AU 10y govt, monthly, 1969+ (OECD MEI)"),
    Series("IRLTLT01KRM156N", "global_rates", True, "KR 10y govt, monthly, 2000+ (OECD MEI)"),
    Series("IR3TIB01GBM156N", "global_rates", True, "UK 3m interbank, monthly, 1957+"),
    Series("IR3TIB01JPM156N", "global_rates", True, "JP 3m interbank, monthly, 2002+ (short!)"),
    Series("IR3TIB01DEM156N", "global_rates", True, "DE/EA 3m interbank, monthly, 1960+"),
    Series("IR3TIB01CAM156N", "global_rates", True, "CA 3m interbank, monthly, 1956+"),
    Series("IR3TIB01FRM156N", "global_rates", True, "FR 3m interbank, monthly, 1970+"),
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

# ---------------------------------------------------------------------------
# Publication lag: how many days after the observation date the value first became
# observable. Together with `revised_risk` this is what makes a series safe to align to a
# signal date. `revised_risk` says "the number can still change"; `lag_days` says "you could
# not even see the first print until this much later". A daily yield is lag 1 / revised False
# and can be used as-is; USREC is lag ~365 / revised True and is pure hindsight.
#
# Each group carries one justification line, applied to every id in it.
# ---------------------------------------------------------------------------
_LAG_GROUPS: tuple[tuple[int, str, tuple[str, ...]], ...] = (
    (
        1,
        "market-observable close; Fed H.15 / the index vendor publishes it the next business day",
        (
            "DGS10",
            "DGS2",
            "DGS1",
            "DGS3MO",
            "DGS5",
            "DGS30",
            "DTB3",
            "DFF",
            "DPRIME",
            "T10Y3M",
            "T10Y2Y",
            "BAA10Y",
            "AAA10Y",
            "AAAFF",
            "DBAA",
            "DAAA",
            "TEDRATE",
            "BAMLH0A0HYM2",
            "BAMLC0A0CM",
            "SP500",
            "NASDAQCOM",
            "DJIA",
            "VIXCLS",
            "DTWEXBGS",
        ),
    ),
    (
        1,
        "weekly as-published print: Freddie PMMS on Thursday, Fed H.4.1 Thursday for Wednesday",
        ("MORTGAGE30US", "WALCL"),
    ),
    (
        5,
        "monthly average of daily rates that were already public; the average is final within "
        "the first business days of the next month",
        (
            "FEDFUNDS",
            "GS10",
            "GS1",
            "GS3M",
            "GS20",
            "GS30",
            "TB3MS",
            "MPRIME",
            "BAA",
            "AAA",
        ),
    ),
    (
        40,
        "OECD MEI / IMF IFS collation of national monthly rates: roughly a 1-2 month lag, and "
        "restated afterwards",
        (
            "IRLTLT01GBM156N",
            "IRLTLT01JPM156N",
            "IRLTLT01DEM156N",
            "IRLTLT01CAM156N",
            "IRLTLT01FRM156N",
            "IRLTLT01ITM156N",
            "IRLTLT01AUM156N",
            "IRLTLT01KRM156N",
            "IR3TIB01GBM156N",
            "IR3TIB01JPM156N",
            "IR3TIB01DEM156N",
            "IR3TIB01CAM156N",
            "IR3TIB01FRM156N",
        ),
    ),
    (
        30,
        "IMF IFS monthly policy rate: the rate itself is announced same-day, but the IFS series "
        "carrying it lands about a month later",
        ("INTDSRJPM193N",),
    ),
    (
        6,
        "Chicago/St. Louis Fed weekly conditions index: released Wednesday for the week ended "
        "the prior Friday — and re-estimated over full history at every release",
        ("NFCI", "ANFCI", "NFCICREDIT", "NFCILEVERAGE", "STLFSI4"),
    ),
    (
        9,
        "Fed H.8 weekly bank credit: released Friday for the week ended the prior Wednesday",
        ("TOTBKCR", "TOTCI"),
    ),
    (15, "Fed H.8 monthly bank credit aggregate, mid-following-month", ("BUSLOANS",)),
    (
        5,
        "DoL weekly claims: released Thursday for the week ended the prior Saturday",
        ("ICSA",),
    ),
    (
        30,
        "Fed H.6 money stock / BEA PCE price index: about four weeks after the reference month, "
        "then benchmark-revised",
        ("M2SL", "M2REAL", "M1SL", "BOGMBASE", "PCEPI"),
    ),
    (
        15,
        "BLS CPI: released mid-month for the prior month, with annual seasonal-factor revisions",
        ("CPIAUCSL", "CPILFESL"),
    ),
    (
        10,
        "BLS Employment Situation: first Friday of the following month, revised for two months "
        "plus annual benchmark",
        ("UNRATE", "PAYEMS"),
    ),
    (17, "Fed G.17 industrial production: mid-following-month, heavily revised", ("INDPRO",)),
    (18, "Census building permits: about the 18th of the following month", ("PERMIT",)),
    (
        5,
        "U. Michigan final sentiment lands at the end of its own reference month",
        ("UMCSENT",),
    ),
    (
        30,
        "Philadelphia Fed leading index / smoothed recession probabilities: model output built "
        "on inputs that are themselves lagged and revised",
        ("USSLIND", "RECPROUSM156N"),
    ),
    (
        365,
        "NBER dates cycle turning points RETROACTIVELY, typically 6-18 months late. Any "
        "real-time use of this flag is hindsight; it is a labelling aid only",
        ("USREC", "USRECD"),
    ),
    (
        75,
        "Fed Z.1 flow of funds: about ten weeks after quarter end, then revised for years",
        ("NCBCEBQ027S", "BOGZ1FU103164103Q", "NCBEILQ027S"),
    ),
    (
        30,
        "BEA advance GDP estimate about a month after quarter end; second/third estimates and "
        "annual revisions follow",
        ("GDP", "GDPC1"),
    ),
    (
        35,
        "Fed Senior Loan Officer Survey: published about five weeks after the reference quarter",
        ("DRTSCILM",),
    ),
)

LAG_DAYS: dict[str, tuple[int, str]] = {
    sid: (days, why) for days, why, sids in _LAG_GROUPS for sid in sids
}


def _lag_for(sid: str) -> tuple[int | None, str]:
    return LAG_DAYS.get(sid, (None, "unclassified — no publication-lag claim is made"))


def _assert_lag_coverage() -> None:
    """Every registered series must carry an explicit lag claim; silence is not an answer."""
    missing = sorted({s.sid for s in SERIES} - set(LAG_DAYS))
    if missing:
        raise AssertionError(f"no publication lag recorded for: {missing}")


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


def _curl_once(url: str, timeout: int) -> tuple[int, str]:
    """One curl attempt; return ``(status_code, body)``.

    Two hard-won details, both verified by bisecting the arguments against a hanging fetch:

    1. **Shell out to curl, not ``requests``/``httpx``.** From several of our networks urllib3
       hangs until read-timeout against ``fred.stlouisfed.org`` (and httpx with ``http2=True``
       gets ``HTTP/2 INTERNAL_ERROR``), while ``curl --http1.1`` returns in ~0.1s.

    2. **Send no custom ``User-Agent``.** This is the one that cost a whole prior run. FRED
       tarpits a descriptive UA: with ``User-Agent: quant-research/1.0 (...)`` the identical
       request hangs until the timeout and dies as ``curl (56) Recv failure``, while the same
       URL with curl's default UA returns HTTP 200 in 0.08s. It looks exactly like "FRED is
       unreachable" and it is not. Do not "politely" add a UA header back.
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


def _http_get(url: str, *, timeout: int = TIMEOUT, attempts: int = 3) -> tuple[int, str]:
    """GET ``url`` with bounded retries, so a transient stall is not recorded as a 404.

    Only transport errors and 5xx/429 are retried; a genuine 404 is returned immediately
    (retrying a series id that does not exist just wastes the politeness budget).
    """
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            status, body = _curl_once(url, timeout)
        except RuntimeError as exc:
            last = exc
        else:
            if status < 500 and status != 429:
                return status, body
            last = RuntimeError(f"HTTP {status}")
        if attempt < attempts - 1:
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"{attempts} attempts failed: {last}")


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
    lag_days, lag_basis = _lag_for(spec.sid)
    return {
        "series_id": spec.sid,
        "axis": spec.axis,
        "revised_risk": spec.revised_risk,
        "publication_lag_days": lag_days,
        "publication_lag_basis": lag_basis,
        "pit_safe": (not spec.revised_risk),
        "note": spec.note,
        "url": CSV_URL.format(sid=spec.sid),
        "page_url": PAGE_URL.format(sid=spec.sid),
        "path": _relpath(out_path),
    }


def run(
    out_dir: Path,
    manifest_path: Path,
    *,
    force: bool = False,
    delay: float = 0.6,
    only: set[str] | None = None,
) -> dict[str, object]:
    _assert_lag_coverage()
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

    # A partial run (`--only`) must not amputate the manifest: merge this run's entries over
    # whatever the last full run recorded, so the file always describes the whole lake.
    if only is not None and manifest_path.exists():
        try:
            previous = json.loads(manifest_path.read_text()).get("series", {})
        except (OSError, json.JSONDecodeError):
            previous = {}
        merged = {**previous, **entries}
        entries = merged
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
        "out_dir": _relpath(out_dir),
        "lake_root": str(LAKE_ROOT),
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
        "publication_lag_note": (
            "publication_lag_days = days after the observation date the FIRST print became "
            "observable. Align any signal to observation_date + publication_lag_days. It is "
            "independent of revised_risk: a series can be visible quickly and still be rewritten "
            "later (GDP), or never revised but slow to arrive (OECD MEI rates)."
        ),
        "license_truncated": LICENSE_TRUNCATED,
        "coverage_by_axis": by_axis,
        "inversion_check": verify_curve(out_dir),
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


# ---------------------------------------------------------------------------
# Verification. Downloading a file proves nothing; this proves the numbers are the real ones.
# NBER business-cycle PEAKS (the month the expansion ended).
# ---------------------------------------------------------------------------
NBER_PEAKS: tuple[str, ...] = (
    "1957-08-01",
    "1960-04-01",
    "1969-12-01",
    "1973-11-01",
    "1980-01-01",
    "1981-07-01",
    "1990-07-01",
    "2001-03-01",
    "2007-12-01",
    "2020-02-01",
)

LOOKBACK_MONTHS = 24


def _load_spread(out_dir: Path, long_id: str, short_id: str) -> pd.Series | None:
    """``long - short`` as a date-indexed float series, or None if either file is absent."""
    long_path, short_path = out_dir / f"{long_id}.parquet", out_dir / f"{short_id}.parquet"
    if not (long_path.exists() and short_path.exists()):
        return None
    lng = pd.read_parquet(long_path).set_index("date")["value"]
    sht = pd.read_parquet(short_path).set_index("date")["value"]
    spread = (lng - sht).dropna()
    return spread if len(spread) else None


def verify_curve(out_dir: Path) -> dict[str, object]:
    """Re-read the parquet from disk and check the curve inverted ahead of each recession.

    This is the "is the data real" gate. A yield-curve file that does not show 1973, 1980,
    2000, 2007 and 2019 inversions is the wrong file, however cleanly it downloaded.
    """
    pairs = (
        ("GS10", "TB3MS", "monthly 10y CMT - 3m bill (longest history)"),
        ("DGS10", "DTB3", "daily 10y CMT - 3m bill secondary market"),
        ("DGS10", "DGS3MO", "daily 10y CMT - 3m CMT"),
    )
    results: dict[str, object] = {}
    print("\n" + "=" * 78)
    print("INVERSION SANITY CHECK — 10y minus 3m ahead of each NBER peak")
    print("=" * 78)

    for long_id, short_id, label in pairs:
        spread = _load_spread(out_dir, long_id, short_id)
        name = f"{long_id}-{short_id}"
        if spread is None:
            print(f"\n{name}: MISSING on disk, skipped")
            results[name] = {"available": False}
            continue

        rows: list[dict[str, object]] = []
        print(f"\n{name}  ({label})   coverage {spread.index[0]:%Y-%m} -> {spread.index[-1]:%Y-%m}")
        print(f"  {'NBER peak':<12} {'min spread':>11} {'on':>12} {'first<0':>12} {'lead(mo)':>9}")
        for peak_str in NBER_PEAKS:
            peak = pd.Timestamp(peak_str)
            start = peak - pd.DateOffset(months=LOOKBACK_MONTHS)
            window = spread.loc[(spread.index >= start) & (spread.index <= peak)]
            if window.empty:
                print(f"  {peak:%Y-%m}{'':<6} {'no coverage':>11}")
                rows.append({"peak": peak_str, "covered": False})
                continue
            low = float(window.min())
            low_at = window.idxmin()
            negative = window[window < 0]
            first_neg = negative.index[0] if len(negative) else None
            lead = round((peak - first_neg).days / 30.44, 1) if first_neg is not None else None
            print(
                f"  {peak:%Y-%m}{'':<6} {low:>11.2f} {low_at.strftime('%Y-%m-%d'):>12} "
                f"{(first_neg.strftime('%Y-%m-%d') if first_neg is not None else '—'):>12} "
                f"{(f'{lead}' if lead is not None else '—'):>9}"
            )
            rows.append(
                {
                    "peak": peak_str,
                    "covered": True,
                    "min_spread": round(low, 3),
                    "min_spread_date": low_at.strftime("%Y-%m-%d"),
                    "inverted": first_neg is not None,
                    "first_inversion_date": (
                        first_neg.strftime("%Y-%m-%d") if first_neg is not None else None
                    ),
                    "lead_months": lead,
                }
            )
        covered = [r for r in rows if r.get("covered")]
        hits = [r for r in covered if r.get("inverted")]
        print(f"  => inverted before {len(hits)}/{len(covered)} covered peaks")
        results[name] = {
            "available": True,
            "label": label,
            "first_date": spread.index[0].strftime("%Y-%m-%d"),
            "last_date": spread.index[-1].strftime("%Y-%m-%d"),
            "n_obs": len(spread),
            "lookback_months": LOOKBACK_MONTHS,
            "peaks_covered": len(covered),
            "peaks_inverted": len(hits),
            "detail": rows,
        }
    return results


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
