# /// script
# requires-python = ">=3.11"
# dependencies = ["pandas>=2", "pyarrow", "requests>=2.31", "openpyxl", "xlrd"]
# ///
"""Acquire free, long-history LEVERAGE / POSITIONING / CONSENSUS series.

Why these axes
--------------
A price-only crisis model cannot see *who is holding the position and with how much
borrowed money*. The bubble literature (Fisher, Minsky, Kindleberger) says the market
gets fragile when leverage is highest and disagreement is lowest. The three observable
axes are:

* **leverage**  - FINRA customer margin debt (monthly, 1997+), extended before 1997 by the
  Federal Reserve Z.1 broker/dealer customer receivables level (quarterly, 1945+, a PROXY);
* **positioning** - Cboe put/call ratios (daily, 2006+) and the Cboe SKEW index (daily,
  1990+, the price of tail insurance);
* **consensus**  - AAII individual-investor bull/neutral/bear survey (weekly, 1987+);

plus two "supply / valuation" context series that Fisher treats as the top-calling axis:

* **issuance**  - Jay Ritter's IPO counts (monthly, 1960+, and deal level 1975+);
* **valuation** - Shiller's ``ie_data`` (monthly, 1871+): CAPE, long rates, dividends.

PUBLICATION-LAG HONESTY (the point of this script)
--------------------------------------------------
Every dataset carries ``publication_lag_days`` in the manifest plus a written
justification. The ``date`` column in each parquet is the *observation* date - the date the
number refers to - NOT the date it became knowable. Anything built on these series must
shift by at least ``publication_lag_days`` before it touches a backtest, or the study is
silently look-ahead-biased. Two offenders are severe:

* FINRA margin debt for month M posts in the third week of month M+1;
* Ritter's IPO file is republished on no fixed schedule - the copy fetched here is months
  stale relative to "today" and the manifest records the measured staleness.

``revised`` marks series whose history is rewritten after first publication (FINRA, Z.1,
Ritter, Shiller). For those, even a correct lag shift only gives you the *latest* vintage,
not the point-in-time vintage. Treat them as upper bounds on what was knowable.

Sources that are NOT free and are deliberately absent are recorded in ``failures`` with the
reason - never substituted by an invented series. Where a legitimate free proxy exists it is
fetched under an explicit ``is_proxy: true`` flag with measured correlation evidence.

Usage
-----
    uv run python research/crisis/fetch_positioning.py           # everything
    uv run research/crisis/fetch_positioning.py                  # same (PEP 723 env)
    uv run python research/crisis/fetch_positioning.py --refresh # ignore _src cache
    uv run python research/crisis/fetch_positioning.py --no-putcall-extend
    uv run python research/crisis/fetch_positioning.py --only aaii_sentiment cboe_skew

Raw downloads are cached under ``data/raw/positioning/_src/`` before parsing, so re-runs are
cheap and the parse step is reproducible offline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------------------
# dependency bootstrap: openpyxl / xlrd are not in the project env, and several of these
# sources publish only Excel. Re-exec once through `uv run --with ...` rather than making
# the caller remember the flags. Guarded by an env var so it can never loop.
# --------------------------------------------------------------------------------------
_EXTRA_DEPS = ("openpyxl", "xlrd")
_BOOTSTRAP_FLAG = "QUANT_POSITIONING_BOOTSTRAPPED"


def _bootstrap() -> None:
    missing = []
    for mod in _EXTRA_DEPS:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if not missing:
        return
    if os.environ.get(_BOOTSTRAP_FLAG):
        raise SystemExit(f"missing required modules after bootstrap: {missing}")
    cmd = ["uv", "run", "--quiet"]
    for mod in _EXTRA_DEPS:
        cmd += ["--with", mod]
    cmd += ["python", str(Path(__file__).resolve()), *sys.argv[1:]]
    env = {**os.environ, _BOOTSTRAP_FLAG: "1"}
    print(f"[bootstrap] pulling {missing} via: {' '.join(cmd)}", flush=True)
    raise SystemExit(subprocess.call(cmd, env=env))


_bootstrap()

import pandas as pd  # noqa: E402
import requests  # noqa: E402

# --------------------------------------------------------------------------------------
# paths / constants
# --------------------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data" / "raw" / "positioning"
SRC_DIR = DATA_DIR / "_src"
MANIFEST_PATH = Path(__file__).resolve().parent / "positioning_manifest.json"

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

FINRA_XLSX = "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
FINRA_PAGE = "https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics"
AAII_XLS = "https://www.aaii.com/files/surveys/sentiment.xls"
CBOE_SKEW = "https://cdn.cboe.com/api/global/us_indices/daily_prices/SKEW_History.csv"
CBOE_EQUITY_PC = "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/equitypc.csv"
CBOE_TOTAL_PC = "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv"
CBOE_INDEX_PC = (
    "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/indexpcarchive.csv"
)
CBOE_DAILY_PAGE = "https://www.cboe.com/us/options/market_statistics/daily/?dt={date}"
CBOE_DAILY_START = "2019-10-07"  # exactly where the frozen archive stops
RITTER_MONTHLY = "https://site.warrington.ufl.edu/ritter/files/IPOALL.xlsx"
RITTER_DEALS = "https://site.warrington.ufl.edu/ritter/files/IPO-age.xlsx"
SHILLER_MIRROR = (
    "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/"
    "downloads/165d8a6e-26bf-44ec-a26c-a35f7f993480/ie_data.xls"
)
SHILLER_YALE = "http://www.econ.yale.edu/~shiller/data/ie_data.xls"
FED_Z1_ZIP = "https://www.federalreserve.gov/releases/z1/current/z1_csv_files.zip"
FED_Z1_TABLE = "csv/F4_6_s.csv"
FED_Z1_SERIES = "FL663067003.Q"  # brokers/dealers; receivables due from customers; level, NSA


# --------------------------------------------------------------------------------------
# download helper - always cache raw bytes under _src/ before parsing
# --------------------------------------------------------------------------------------
def _session() -> requests.Session:
    sess = requests.Session()
    sess.headers.update(
        {
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return sess


def cached_download(
    sess: requests.Session,
    url: str,
    filename: str,
    *,
    refresh: bool = False,
    referer: str | None = None,
    timeout: float = 120.0,
) -> tuple[bytes, str]:
    """Return ``(payload, provenance)``; cache under ``_src/`` keyed by *filename*.

    ``provenance`` is one of ``downloaded`` / ``cache`` / ``cache_after_fetch_failure`` so the
    manifest can never claim a live fetch that did not happen.
    """
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    path = SRC_DIR / filename
    if path.exists() and not refresh:
        return path.read_bytes(), "cache"
    headers = {"Referer": referer} if referer else {}
    try:
        resp = sess.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        path.write_bytes(resp.content)
        return resp.content, "downloaded"
    except Exception as exc:
        if path.exists():
            print(f"  ! {url} failed ({exc}); using cached {path.name}", flush=True)
            return path.read_bytes(), "cache_after_fetch_failure"
        raise


# --------------------------------------------------------------------------------------
# manifest helpers
# --------------------------------------------------------------------------------------
def _infer_frequency(dates: pd.Series) -> str:
    uniq = pd.Series(pd.to_datetime(dates).dropna().unique()).sort_values()
    if len(uniq) < 3:
        return "unknown"
    med = uniq.diff().dropna().dt.days.median()
    if med <= 1.5:
        return "daily (business)"
    if med <= 4:
        return "daily (business, gappy)"
    if med <= 9:
        return "weekly"
    if med <= 20:
        return "biweekly"
    if med <= 45:
        return "monthly"
    if med <= 130:
        return "quarterly"
    return "annual"


def describe(frame: pd.DataFrame, date_col: str = "date") -> dict[str, Any]:
    dates = pd.to_datetime(frame[date_col]).dropna()
    return {
        "rows": len(frame),
        "columns": list(frame.columns),
        "date_min": dates.min().date().isoformat() if len(dates) else None,
        "date_max": dates.max().date().isoformat() if len(dates) else None,
        "frequency": _infer_frequency(dates),
        "non_null_counts": {c: int(frame[c].notna().sum()) for c in frame.columns},
    }


def _staleness_days(frame: pd.DataFrame, date_col: str = "date") -> int | None:
    dates = pd.to_datetime(frame[date_col]).dropna()
    if not len(dates):
        return None
    return int((pd.Timestamp.utcnow().tz_localize(None).normalize() - dates.max()).days)


def write_parquet(frame: pd.DataFrame, name: str) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / f"{name}.parquet"
    frame.to_parquet(out, index=False)
    return out


# --------------------------------------------------------------------------------------
# 1. FINRA customer margin debt (monthly, 1997+)
# --------------------------------------------------------------------------------------
def fetch_finra_margin(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "finra_margin_debt"
    payload, prov = cached_download(
        sess,
        FINRA_XLSX,
        "finra_margin_statistics.xlsx",
        refresh=refresh,
        referer=FINRA_PAGE,
    )
    raw = pd.read_excel(BytesIO(payload), sheet_name=0, header=0, engine="openpyxl")
    raw.columns = [
        "year_month",
        "debit_balances_margin_musd",
        "free_credit_cash_musd",
        "free_credit_margin_musd",
    ]
    raw = raw[raw["year_month"].astype(str).str.match(r"^\d{4}-\d{2}$", na=False)].copy()
    # observation date = last calendar day of the reference month (FINRA reports the
    # balance as of the month's last business day)
    period = pd.PeriodIndex(raw["year_month"].astype(str), freq="M")
    out = pd.DataFrame({"date": period.to_timestamp(how="end").normalize()})
    for col in raw.columns[1:]:
        out[col] = pd.to_numeric(raw[col], errors="coerce")
    out["total_free_credit_musd"] = out["free_credit_cash_musd"].add(
        out["free_credit_margin_musd"], fill_value=0.0
    )
    out["net_margin_debt_musd"] = out["debit_balances_margin_musd"] - out["total_free_credit_musd"]
    out = out.sort_values("date").reset_index(drop=True)
    path = write_parquet(out, name)

    entry = {
        "name": name,
        "status": "ok",
        "axis": "leverage",
        "is_proxy": False,
        "source": "FINRA - Margin Statistics",
        "url": FINRA_XLSX,
        "landing_page": FINRA_PAGE,
        "fetch_method": (
            "requests (Cloudflare bot-challenge blocks plain HTTP; the cached copy in "
            "_src/ was captured through a real browser session on the FINRA landing page). "
            f"this run: {prov}"
        ),
        "units": "millions of USD",
        "publication_lag_days": 30,
        "publication_lag_justification": (
            "FINRA states it 'generally publishes updates to the Margin Statistics on the "
            "third week of the month following the reference month'. The observation date "
            "stored here is the reference month-end, so the first knowable date is ~15-21 "
            "days later; 30 is used as a conservative round-up that also absorbs the "
            "occasional late posting."
        ),
        "revised": True,
        "revised_note": (
            "FINRA restates prior months when member firms refile; the file always shows "
            "the latest vintage, not the point-in-time vintage."
        ),
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }
    return entry


# --------------------------------------------------------------------------------------
# 1b. Fed Z.1 broker/dealer customer receivables - PROXY that extends margin debt to 1945
# --------------------------------------------------------------------------------------
def fetch_fed_z1_margin(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    import zipfile

    name = "fed_z1_broker_customer_receivables"
    payload, prov = cached_download(sess, FED_Z1_ZIP, "fed_z1_csv_files.zip", refresh=refresh)
    with zipfile.ZipFile(BytesIO(payload)) as zf, zf.open(FED_Z1_TABLE) as fh:
        raw = pd.read_csv(fh, usecols=["date", FED_Z1_SERIES])
    raw["value"] = pd.to_numeric(raw[FED_Z1_SERIES], errors="coerce")
    raw = raw.dropna(subset=["value"])

    # dates come as "1945:Q4" (and plain years in the earliest annual block)
    def _to_ts(token: str) -> pd.Timestamp | None:
        token = str(token).strip()
        if ":" in token:
            return pd.Period(token.replace(":", ""), freq="Q").to_timestamp(how="end").normalize()
        if token.isdigit():
            return pd.Timestamp(f"{token}-12-31")
        return None

    out = pd.DataFrame(
        {
            "date": [_to_ts(d) for d in raw["date"]],
            "broker_customer_receivables_musd": raw["value"].to_numpy(),
        }
    ).dropna(subset=["date"])
    out = out.sort_values("date").reset_index(drop=True)
    path = write_parquet(out, name)

    entry = {
        "name": name,
        "status": "ok",
        "axis": "leverage",
        "is_proxy": True,
        "proxy_for": "FINRA customer margin debt before 1997-01",
        "source": "Federal Reserve Z.1 Financial Accounts, table F.4.6 (levels)",
        "series_id": FED_Z1_SERIES,
        "series_label": (
            "Security brokers and dealers; receivables due from customers (margin loans and "
            "other receivables); asset - amounts outstanding end of period, NSA"
        ),
        "url": FED_Z1_ZIP,
        "fetch_method": f"requests ({prov})",
        "units": "millions of USD",
        "publication_lag_days": 75,
        "publication_lag_justification": (
            "Z.1 is released roughly 10 weeks after quarter end (Q1 lands mid-June); 75 days "
            "covers the release schedule with a small margin."
        ),
        "revised": True,
        "revised_note": "Z.1 revises several years of history at every quarterly release.",
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }
    return entry


def proxy_correlation(margin: pd.DataFrame, z1: pd.DataFrame) -> dict[str, Any]:
    """Measure how well the Z.1 level tracks FINRA margin debt over the shared window."""
    a = margin.set_index("date")["debit_balances_margin_musd"].resample("QE").last()
    b = z1.set_index("date")["broker_customer_receivables_musd"].resample("QE").last()
    joined = pd.concat([a.rename("finra"), b.rename("z1")], axis=1).dropna()
    if len(joined) < 8:
        return {"overlap_quarters": len(joined), "note": "overlap too short to score"}
    lvl = float(joined["finra"].corr(joined["z1"]))
    dlog = joined.apply(lambda s: pd.Series(s).pipe(lambda x: (x / x.shift(1)).apply("log")))
    dlog = dlog.dropna()
    chg = float(dlog["finra"].corr(dlog["z1"]))
    yoy = joined.apply(lambda s: s / s.shift(4) - 1.0).dropna()
    yoy_corr = float(yoy["finra"].corr(yoy["z1"]))
    return {
        "overlap_quarters": len(joined),
        "overlap_start": joined.index.min().date().isoformat(),
        "overlap_end": joined.index.max().date().isoformat(),
        "corr_levels": round(lvl, 4),
        "corr_qoq_log_change": round(chg, 4),
        "corr_yoy_pct_change": round(yoy_corr, 4),
        "level_ratio_finra_over_z1_last": round(
            float(joined["finra"].iloc[-1] / joined["z1"].iloc[-1]), 3
        ),
        "interpretation": (
            "The two are NOT the same number - the Z.1 aggregate is a different accounting "
            "boundary and sits well below FINRA's debit balances. Use it only for the SHAPE "
            "of the leverage cycle before 1997, never spliced level-on-level."
        ),
    }


# --------------------------------------------------------------------------------------
# 2. AAII investor sentiment survey (weekly, 1987+)
# --------------------------------------------------------------------------------------
def fetch_aaii(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "aaii_sentiment"
    payload, prov = cached_download(sess, AAII_XLS, "aaii_sentiment.xls", refresh=refresh)
    raw = pd.read_excel(
        BytesIO(payload), sheet_name="SENTIMENT", header=None, engine="xlrd", skiprows=4
    )
    cols = [
        "date",
        "bullish",
        "neutral",
        "bearish",
        "total",
        "bullish_8wk_ma",
        "bull_bear_spread",
        "bullish_average",
        "bullish_avg_plus_sd",
        "bullish_avg_minus_sd",
        "sp500_weekly_high",
        "sp500_weekly_low",
        "sp500_weekly_close",
    ]
    raw = raw.iloc[:, : len(cols)]
    raw.columns = cols
    raw["date"] = pd.to_datetime(raw["date"], errors="coerce")
    out = raw.dropna(subset=["date"]).copy()
    for col in cols[1:]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["bullish", "bearish"], how="all")
    out = out.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    path = write_parquet(out, name)

    weekday = out["date"].dt.day_name().mode()
    modal_day = str(weekday.iloc[0]) if len(weekday) else "unknown"

    entry = {
        "name": name,
        "status": "ok",
        "axis": "consensus",
        "is_proxy": False,
        "source": "AAII Investor Sentiment Survey",
        "url": AAII_XLS,
        "landing_page": "https://www.aaii.com/sentimentsurvey",
        "fetch_method": f"requests ({prov})",
        "units": "fractions of respondents (0-1) for bullish/neutral/bearish",
        "date_semantics": (
            f"'Reported Date' - modal weekday {modal_day}; the survey week runs Thursday "
            "through Wednesday and results are posted that Thursday."
        ),
        "publication_lag_days": 1,
        "publication_lag_justification": (
            "AAII posts the week's result on the reported Thursday itself, but during that "
            "session. A signal is only safely tradable from the next session, so 1 day."
        ),
        "revised": False,
        "revised_note": "Survey tallies are not restated after publication.",
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }
    return entry


# --------------------------------------------------------------------------------------
# 3a. Cboe SKEW index (daily, 1990+)
# --------------------------------------------------------------------------------------
def fetch_cboe_skew(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "cboe_skew"
    payload, prov = cached_download(sess, CBOE_SKEW, "cboe_skew_history.csv", refresh=refresh)
    raw = pd.read_csv(StringIO(payload.decode("utf-8-sig")))
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(raw.iloc[:, 0], errors="coerce"),
            "skew": pd.to_numeric(raw.iloc[:, -1], errors="coerce"),
        }
    ).dropna()
    out = out.sort_values("date").reset_index(drop=True)
    path = write_parquet(out, name)
    return {
        "name": name,
        "status": "ok",
        "axis": "positioning (price of tail insurance)",
        "is_proxy": False,
        "source": "Cboe SKEW Index daily history",
        "url": CBOE_SKEW,
        "fetch_method": f"requests ({prov})",
        "units": "index level (100 = lognormal-implied tail)",
        "publication_lag_days": 0,
        "publication_lag_justification": (
            "SKEW is computed from the same SPX option quotes that set VIX and is published "
            "on the close of date t. It is knowable that evening; a strategy still cannot "
            "trade on it before the t+1 session."
        ),
        "revised": False,
        "not_duplicated_note": (
            "The repo's src/quant/data/macro/sources/cboe_src.py already serves VIX9D/VIX3M/"
            "VIX6M/VVIX from the same CDN (catalog entries carry a `cboe` file stem); SKEW "
            "is the addition, not a re-fetch."
        ),
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }


# --------------------------------------------------------------------------------------
# 3b. Cboe put/call ratios - frozen archive (2006-2019) + daily-page extension (2019+)
# --------------------------------------------------------------------------------------
_PC_RE = re.compile(
    r"(TOTAL|INDEX|EQUITY) PUT/CALL RATIO</td><td[^>]*>([0-9]*\.?[0-9]+)", re.IGNORECASE
)
_PC_EXT_CACHE = "cboe_putcall_daily_pages.csv"


def _parse_pc_archive(payload: bytes, product: str) -> pd.DataFrame:
    raw = pd.read_csv(
        StringIO(payload.decode("utf-8", errors="replace")), skiprows=2, engine="python"
    )
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    date_col = raw.columns[0]
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(raw[date_col].astype(str).str.strip(), errors="coerce"),
            f"{product}_call_volume": pd.to_numeric(raw.iloc[:, 1], errors="coerce"),
            f"{product}_put_volume": pd.to_numeric(raw.iloc[:, 2], errors="coerce"),
            f"{product}_pc_ratio": pd.to_numeric(raw.iloc[:, 4], errors="coerce"),
        }
    ).dropna(subset=["date"])
    return frame.sort_values("date").drop_duplicates("date").reset_index(drop=True)


def _scrape_pc_day(sess: requests.Session, day: str) -> dict[str, Any]:
    try:
        resp = sess.get(CBOE_DAILY_PAGE.format(date=day), timeout=45)
        if resp.status_code != 200:
            return {"date": day, "status": f"http_{resp.status_code}"}
        hits = {m.group(1).lower(): float(m.group(2)) for m in _PC_RE.finditer(resp.text)}
    except Exception:
        return {}
    if not hits:
        return {"date": day, "status": "nodata"}
    return {
        "date": day,
        "status": "ok",
        "total_pc_ratio": hits.get("total"),
        "index_pc_ratio": hits.get("index"),
        "equity_pc_ratio": hits.get("equity"),
    }


def _extend_putcall(sess: requests.Session, workers: int) -> pd.DataFrame:
    """Incrementally scrape the Cboe daily-statistics pages that replaced the CSV archive."""
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = SRC_DIR / _PC_EXT_CACHE
    known = pd.DataFrame(columns=["date", "status"])
    if cache_path.exists():
        known = pd.read_csv(cache_path)
    have = set(known["date"].astype(str)) if len(known) else set()
    today = pd.Timestamp.utcnow().tz_localize(None).normalize()
    wanted = pd.bdate_range(CBOE_DAILY_START, today).strftime("%Y-%m-%d")
    todo = [d for d in wanted if d not in have]
    if todo:
        print(f"  scraping {len(todo)} Cboe daily pages ({workers} workers)...", flush=True)
        rows: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, row in enumerate(pool.map(lambda d: _scrape_pc_day(sess, d), todo), 1):
                if row:
                    rows.append(row)
                if i % 250 == 0:
                    print(f"    {i}/{len(todo)}", flush=True)
        if rows:
            known = pd.concat([known, pd.DataFrame(rows)], ignore_index=True)
            known = known.drop_duplicates("date", keep="last").sort_values("date")
            known.to_csv(cache_path, index=False)
    good = known[known["status"] == "ok"].copy() if len(known) else known
    if not len(good):
        return pd.DataFrame(columns=["date"])
    good["date"] = pd.to_datetime(good["date"])
    keep = ["date", "total_pc_ratio", "index_pc_ratio", "equity_pc_ratio"]
    return good[[c for c in keep if c in good.columns]].sort_values("date").reset_index(drop=True)


def fetch_cboe_putcall(
    sess: requests.Session, refresh: bool, extend: bool, workers: int
) -> dict[str, Any]:
    name = "cboe_putcall"
    eq_payload, eq_prov = cached_download(
        sess, CBOE_EQUITY_PC, "cboe_equitypc.csv", refresh=refresh
    )
    tot_payload, tot_prov = cached_download(
        sess, CBOE_TOTAL_PC, "cboe_totalpc.csv", refresh=refresh
    )
    idx_payload, idx_prov = cached_download(
        sess, CBOE_INDEX_PC, "cboe_indexpcarchive.csv", refresh=refresh
    )
    eq = _parse_pc_archive(eq_payload, "equity")
    tot = _parse_pc_archive(tot_payload, "total")
    idx = _parse_pc_archive(idx_payload, "index")
    archive = eq.merge(tot, on="date", how="outer").merge(idx, on="date", how="outer")
    archive = archive.sort_values("date").reset_index(drop=True)
    archive_end = archive["date"].max()

    extension = pd.DataFrame(columns=["date"])
    if extend:
        extension = _extend_putcall(sess, workers)

    if len(extension):
        # ratios only from the extension; the archive keeps its volume columns
        out = pd.concat([archive, extension], ignore_index=True)
        out = out.sort_values("date").drop_duplicates("date", keep="first").reset_index(drop=True)
    else:
        out = archive
    path = write_parquet(out, name)

    entry = {
        "name": name,
        "status": "ok",
        "axis": "positioning",
        "is_proxy": False,
        "source": "Cboe Volume and Put/Call Ratio archives + Cboe daily market statistics",
        "url": [CBOE_EQUITY_PC, CBOE_TOTAL_PC, CBOE_INDEX_PC],
        "extension_url_template": CBOE_DAILY_PAGE if extend else None,
        "fetch_method": (
            f"requests: equitypc({eq_prov}) totalpc({tot_prov}) indexpcarchive({idx_prov})"
            + (f" + HTML scrape of {len(extension)} daily pages" if len(extension) else "")
        ),
        "units": "option contracts (volumes); ratio = puts / calls",
        "coverage_seams": {
            "equity_and_total_csv_archive": "2006-11-01 .. 2019-10-04 (frozen by Cboe)",
            "index_csv_archive": "2003-10-17 .. 2012-06-07 (frozen by Cboe)",
            "daily_page_extension": (
                f"{CBOE_DAILY_START} .. present, ratios only (no volume columns)"
                if extend
                else "not fetched (--no-putcall-extend)"
            ),
            "index_pc_gap": "2012-06-08 .. 2019-10-04 has no free index P/C source",
            "archive_end_observed": (
                archive_end.date().isoformat() if pd.notna(archive_end) else None
            ),
        },
        "publication_lag_days": 0,
        "publication_lag_justification": (
            "Cboe posts the day's volume and ratios after the close of date t, so the value "
            "is knowable that evening but only tradable from the t+1 session."
        ),
        "revised": True,
        "revised_note": (
            "Cboe's own header: 'The volume data reflected below is based upon preliminary "
            "reported volume rather than cleared volume' - same-day numbers can move."
        ),
        "overlaps_existing_repo_adapter": (
            "src/quant/data/macro/sources/cboe_volume_src.py already pulls the same "
            "totalpc.csv to serve PCR_TOTAL / CBOE_OPT_VOL. Cboe froze that CSV on "
            "2019-10-04, so those two catalog series have been silently stale for years "
            "with nothing flagging it. This dataset carries the daily-page extension that "
            "closes the gap; the macro adapter does not."
        ),
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }
    return entry


# --------------------------------------------------------------------------------------
# 4. Jay Ritter IPO data (monthly counts 1960+, deal level 1975+)
# --------------------------------------------------------------------------------------
def fetch_ritter_monthly(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "ritter_ipo_monthly"
    payload, prov = cached_download(sess, RITTER_MONTHLY, "ritter_IPOALL.xlsx", refresh=refresh)
    raw = pd.read_excel(
        BytesIO(payload),
        sheet_name=0,
        header=None,
        usecols=[0, 1, 2, 3, 4, 5],
        engine="openpyxl",
    )
    raw.columns = [
        "month",
        "year2",
        "avg_first_day_return_pct",
        "n_ipos_gross",
        "n_ipos_net",
        "pct_priced_above_midpoint",
    ]
    month = pd.to_numeric(raw["month"], errors="coerce")
    year2 = pd.to_numeric(raw["year2"], errors="coerce")
    ok = month.between(1, 12) & year2.between(0, 99)
    raw = raw[ok].copy()
    year = year2[ok].astype(int).map(lambda y: 1900 + y if y >= 60 else 2000 + y)
    out = pd.DataFrame(
        {"date": pd.to_datetime({"year": year, "month": month[ok].astype(int), "day": 1})}
    )
    for col in raw.columns[2:]:
        out[col] = pd.to_numeric(raw[col].replace({".": None, "na": None}), errors="coerce")
    out = out.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    path = write_parquet(out, name)

    return {
        "name": name,
        "status": "ok",
        "axis": "issuance / supply of paper",
        "is_proxy": False,
        "source": "Jay R. Ritter (Univ. of Florida) - IPOALL.xlsx",
        "url": RITTER_MONTHLY,
        "landing_page": "https://site.warrington.ufl.edu/ritter/ipo-data/",
        "fetch_method": f"requests ({prov})",
        "units": "counts of IPOs per month; percentages for returns and pricing",
        "granularity_note": (
            "MONTHLY counts back to 1960-01, better than the annual granularity the brief "
            "allowed. Ritter's free files carry COUNTS only - gross proceeds appear solely "
            "in the IPO-Statistics.pdf narrative, not in any machine-readable free file."
        ),
        "publication_lag_days": 365,
        "publication_lag_justification": (
            "Ritter republishes on no fixed schedule. The copy fetched here ends 2025-12 "
            "while the run date is well into 2026, so the measured staleness of the live "
            "file is itself several months (see observed_staleness_days). 365 days is the "
            "defensible conservative lag for a monthly observation."
        ),
        "revised": True,
        "revised_note": (
            "Historical counts and first-day returns are restated between file versions."
        ),
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }


def fetch_ritter_deals(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "ritter_ipo_deals"
    payload, prov = cached_download(sess, RITTER_DEALS, "ritter_IPO-age.xlsx", refresh=refresh)
    raw = pd.read_excel(BytesIO(payload), sheet_name=0, header=0, engine="openpyxl")
    raw = raw.iloc[:, :12]
    raw.columns = [
        "offer_date",
        "ipo_name",
        "ticker",
        "cusip",
        "adr_flag",
        "vc_backed",
        "dual_class",
        "post_issue_shares",
        "internet",
        "crsp_permno",
        "founding_year",
        "rollup",
    ]
    dates = pd.to_datetime(raw["offer_date"], format="%Y%m%d", errors="coerce")
    out = raw.assign(date=dates).dropna(subset=["date"])
    out = out.drop(columns=["offer_date"])
    for col in ("post_issue_shares", "crsp_permno", "founding_year"):
        out[col] = pd.to_numeric(out[col].replace({".": None}), errors="coerce")
    # Excel coerces the ticker "TRUE" to a bool, which poisons the parquet column dtype
    for col in ("ipo_name", "ticker", "cusip", "rollup"):
        out[col] = out[col].map(lambda v: None if pd.isna(v) else str(v))
    for col in ("adr_flag", "vc_backed", "dual_class", "internet"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out[["date", *[c for c in out.columns if c != "date"]]]
    out = out.sort_values("date").reset_index(drop=True)
    path = write_parquet(out, name)

    return {
        "name": name,
        "status": "ok",
        "axis": "issuance / supply of paper",
        "is_proxy": False,
        "source": "Jay R. Ritter (Univ. of Florida) - IPO-age.xlsx (deal level)",
        "url": RITTER_DEALS,
        "fetch_method": f"requests ({prov})",
        "units": "one row per US IPO; shares in units",
        "publication_lag_days": 365,
        "publication_lag_justification": (
            "Same republication cadence as IPOALL.xlsx - no fixed schedule, current file "
            "ends in the prior calendar year."
        ),
        "revised": True,
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }


# --------------------------------------------------------------------------------------
# 5. Shiller ie_data (monthly, 1871+)
# --------------------------------------------------------------------------------------
_SHILLER_COLS = {
    1: "sp_comp_price",
    2: "dividend",
    3: "earnings",
    4: "cpi",
    5: "date_fraction",
    6: "long_rate_gs10",
    7: "real_price",
    8: "real_dividend",
    9: "real_total_return_price",
    10: "real_earnings",
    11: "real_tr_scaled_earnings",
    12: "cape",
    14: "tr_cape",
    16: "excess_cape_yield",
    17: "monthly_total_bond_returns",
    18: "real_total_bond_returns",
    19: "annualized_stock_real_return_10y",
    20: "annualized_bond_real_return_10y",
    21: "excess_annualized_returns_10y",
}


def fetch_shiller(sess: requests.Session, refresh: bool) -> dict[str, Any]:
    name = "shiller_ie_data"
    used_url = SHILLER_MIRROR
    try:
        payload, prov = cached_download(
            sess, SHILLER_MIRROR, "shiller_ie_data.xls", refresh=refresh
        )
    except Exception:
        used_url = SHILLER_YALE
        payload, prov = cached_download(sess, SHILLER_YALE, "shiller_ie_data.xls", refresh=refresh)
    raw = pd.read_excel(BytesIO(payload), sheet_name="Data", header=None, engine="xlrd")
    body = raw.iloc[8:].copy()
    stamp = body.iloc[:, 0].astype(str).str.strip()
    ok = stamp.str.match(r"^\d{4}\.\d{1,2}$", na=False)
    body = body[ok]
    stamp = stamp[ok]
    year = stamp.str.split(".").str[0].astype(int)
    month = stamp.str.split(".").str[1].str.ljust(2, "0").astype(int)
    out = pd.DataFrame({"date": pd.to_datetime({"year": year, "month": month, "day": 1})})
    for idx, col in _SHILLER_COLS.items():
        out[col] = pd.to_numeric(body.iloc[:, idx], errors="coerce").to_numpy()
    out = out.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    path = write_parquet(out, name)

    return {
        "name": name,
        "status": "ok",
        "axis": "valuation context",
        "is_proxy": False,
        "source": "Robert J. Shiller - ie_data.xls (Irrational Exuberance data)",
        "url": used_url,
        "landing_page": "https://shillerdata.com/",
        "yale_mirror": SHILLER_YALE,
        "fetch_method": f"requests ({prov})",
        "units": "index points, USD, and percent for rates/yields",
        "date_semantics": (
            "Monthly. Shiller's price for month M is the AVERAGE of that month's daily "
            "closes, not the month-end close - it is not a tradable price."
        ),
        "publication_lag_days": 60,
        "publication_lag_justification": (
            "CAPE for month M needs month-M CPI (released mid-M+1) and trailing S&P earnings "
            "that arrive with a further reporting lag; Shiller refreshes the sheet roughly "
            "monthly. The Yale copy is frequently much staler than the shillerdata.com "
            "mirror used here - 60 days is the conservative floor, not a guarantee."
        ),
        "revised": True,
        "revised_note": (
            "CPI seasonal revisions and S&P earnings restatements rewrite recent history; "
            "the earnings column for the last few months is Shiller's own estimate."
        ),
        "path": str(path.relative_to(REPO_ROOT)),
        "observed_staleness_days": _staleness_days(out),
        **describe(out),
    }


# --------------------------------------------------------------------------------------
# sources that are NOT free - recorded, never faked
# --------------------------------------------------------------------------------------
KNOWN_FAILURES: list[dict[str, Any]] = [
    {
        "name": "finra_margin_debt_pre_1997",
        "axis": "leverage",
        "status": "unavailable",
        "reason": (
            "FINRA's file starts 1997-01. The 1959-2009 NYSE 'Securities Market Credit' "
            "archive that carried the older history lived on nyxdata.com, which NYSE retired; "
            "no free machine-readable replacement was found."
        ),
        "proxy_used": "fed_z1_broker_customer_receivables (quarterly, 1945+) - see its entry",
    },
    {
        "name": "naaim_exposure_index",
        "axis": "positioning (active manager equity exposure)",
        "status": "login_required",
        "reason": (
            "naaim.org publishes the weekly exposure index only behind a subscriber login "
            "(index.naaim.org); the public page renders a chart on a three-month delay with "
            "no download endpoint."
        ),
        "proxy_used": None,
    },
    {
        "name": "investors_intelligence_advisor_sentiment",
        "axis": "consensus (newsletter writers)",
        "status": "paid",
        "reason": "Investors Intelligence bull/bear is a commercial Chartcraft product.",
        "proxy_used": "aaii_sentiment covers the same contrarian axis for retail investors",
    },
    {
        "name": "fred_keyless_csv",
        "axis": "(various)",
        "status": "unreachable_from_this_host",
        "reason": (
            "https://fred.stlouisfed.org/graph/fredgraph.csv and /data/<ID>.txt both fail "
            "with an HTTP/2 INTERNAL_ERROR from this network, sandboxed or not, while the "
            "FRED site root returns 200. Z.1 data was taken straight from "
            "federalreserve.gov instead, which is reachable."
        ),
        "proxy_used": "fed_z1_broker_customer_receivables via federalreserve.gov",
    },
    {
        "name": "ipo_gross_proceeds",
        "axis": "issuance / supply of paper",
        "status": "not_machine_readable",
        "reason": (
            "Ritter's free spreadsheets carry IPO COUNTS only. Dollar proceeds appear in "
            "IPO-Statistics.pdf as prose/tables, and the SDC-derived proceeds series behind "
            "it is licensed."
        ),
        "proxy_used": (
            "ritter_ipo_monthly counts + ritter_ipo_deals post_issue_shares give an "
            "issuance-intensity read without dollar amounts"
        ),
    },
]


# --------------------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------------------
def run(
    *,
    refresh: bool = False,
    extend_putcall: bool = True,
    workers: int = 8,
    only: list[str] | None = None,
) -> dict[str, Any]:
    sess = _session()
    # a partial (--only) run must not silently drop the other datasets from the manifest
    datasets: dict[str, Any] = {}
    if only and MANIFEST_PATH.exists():
        try:
            datasets = json.loads(MANIFEST_PATH.read_text()).get("datasets", {})
        except json.JSONDecodeError:
            datasets = {}
    failures: list[dict[str, Any]] = list(KNOWN_FAILURES)

    jobs = [
        ("finra_margin_debt", lambda: fetch_finra_margin(sess, refresh)),
        ("fed_z1_broker_customer_receivables", lambda: fetch_fed_z1_margin(sess, refresh)),
        ("aaii_sentiment", lambda: fetch_aaii(sess, refresh)),
        ("cboe_skew", lambda: fetch_cboe_skew(sess, refresh)),
        (
            "cboe_putcall",
            lambda: fetch_cboe_putcall(sess, refresh, extend_putcall, workers),
        ),
        ("ritter_ipo_monthly", lambda: fetch_ritter_monthly(sess, refresh)),
        ("ritter_ipo_deals", lambda: fetch_ritter_deals(sess, refresh)),
        ("shiller_ie_data", lambda: fetch_shiller(sess, refresh)),
    ]
    for key, job in jobs:
        if only and key not in only:
            continue
        print(f"[{key}]", flush=True)
        try:
            datasets[key] = job()
            entry = datasets[key]
            print(
                f"  ok  {entry['rows']:>7} rows  {entry['date_min']} .. {entry['date_max']}"
                f"  ({entry['frequency']})",
                flush=True,
            )
        except Exception as exc:
            print(f"  FAILED: {exc}", flush=True)
            failures.append(
                {
                    "name": key,
                    "status": "fetch_failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                    "proxy_used": None,
                }
            )

    # proxy evidence: only meaningful when both leverage series were built this run
    if "finra_margin_debt" in datasets and "fed_z1_broker_customer_receivables" in datasets:
        margin = pd.read_parquet(DATA_DIR / "finra_margin_debt.parquet")
        z1 = pd.read_parquet(DATA_DIR / "fed_z1_broker_customer_receivables.parquet")
        evidence = proxy_correlation(margin, z1)
        datasets["fed_z1_broker_customer_receivables"]["proxy_correlation_evidence"] = evidence
        print(f"  proxy evidence: {evidence}", flush=True)

    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "purpose": (
            "Free, keyless, long-history leverage / positioning / consensus data for crisis "
            "and bubble turning-point research."
        ),
        "data_dir": str(DATA_DIR.relative_to(REPO_ROOT)),
        "raw_cache_dir": str(SRC_DIR.relative_to(REPO_ROOT)),
        "date_column_semantics": (
            "Every parquet's `date` column is the OBSERVATION date - the period the number "
            "describes. It is NOT the date the number became knowable. Shift by at least "
            "`publication_lag_days` before any backtest use."
        ),
        "revised_flag_semantics": (
            "`revised: true` means the vendor rewrites history after first publication. A "
            "lag shift alone does not make such a series point-in-time; it only removes the "
            "most blatant look-ahead."
        ),
        "n_datasets": len(datasets),
        "datasets": datasets,
        "failures": failures,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    print(f"\nmanifest -> {MANIFEST_PATH.relative_to(REPO_ROOT)}", flush=True)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--refresh", action="store_true", help="ignore the _src/ cache")
    parser.add_argument(
        "--no-putcall-extend",
        dest="extend_putcall",
        action="store_false",
        help="skip the ~1700-page Cboe daily scrape that extends put/call past 2019-10-04",
    )
    parser.add_argument("--workers", type=int, default=8, help="threads for the Cboe scrape")
    parser.add_argument("--only", nargs="*", default=None, help="dataset keys to build")
    args = parser.parse_args(argv)
    run(
        refresh=args.refresh,
        extend_putcall=args.extend_putcall,
        workers=args.workers,
        only=args.only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
