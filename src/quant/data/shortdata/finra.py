"""FINRA two-track short data: URL / parsing / normalisation / idempotent archive plan / loading
(schema-on-read).

Pure functions (parse / normalise / plan) are separated from the thin network layer (fetch_*),
so tests need no network. Raw discipline: archive vendor-verbatim text; canonical column names and
derived columns (publication_date) are added at read time.
"""

from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

REGSHO_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt"

_REGSHO_RENAME = {
    "Date": "date",
    "Symbol": "symbol",
    "ShortVolume": "short_volume",
    "ShortExemptVolume": "short_exempt_volume",
    "TotalVolume": "total_volume",
    "Market": "market",
}


def regsho_url(day: date) -> str:
    """CDN URL of the Reg SHO daily CNMS file (pipe-delimited text, published after the close)."""
    return REGSHO_URL.format(ymd=day.strftime("%Y%m%d"))


_SI_RENAME = {
    "symbolCode": "symbol",
    "settlementDate": "settlement_date",
    "issueName": "issue_name",
    "issuerServicesGroupExchangeCode": "exchange_code",
    "marketClassCode": "market_class",
    "currentShortPositionQuantity": "short_interest",
    "previousShortPositionQuantity": "prev_short_interest",
    "changePercent": "change_pct",
    "changePreviousNumber": "change_shares",
    "averageDailyVolumeQuantity": "avg_daily_volume",
    "daysToCoverQuantity": "days_to_cover",
    "revisionFlag": "revision_flag",
    "stockSplitFlag": "stock_split_flag",
}
_SI_NUMERIC = (
    "short_interest",
    "prev_short_interest",
    "change_pct",
    "change_shares",
    "avg_daily_volume",
    "days_to_cover",
)
#: Publication lag of FINRA semi-monthly short interest (published ~8 business days after the
#: settlement date, at 16:00 ET).
PUBLICATION_LAG_BD = 8


def parse_regsho(text: str) -> pd.DataFrame:
    """CNMS pipe text -> typed frame with canonical column names (short volume can be fractional,
    so it stays float).

    Real files end with a bare row-count trailer (single-field line) and historical files use
    \\r\\n line endings; both are absorbed here.
    """
    df = pd.read_csv(io.StringIO(text), sep="|")
    df = df[df["Symbol"].notna()]  # the trailer row has only a Date field, Symbol is NaN
    df = df.rename(columns=_REGSHO_RENAME)[list(_REGSHO_RENAME.values())]
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    for c in ("short_volume", "short_exempt_volume", "total_volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["symbol"] = df["symbol"].astype(str)
    return df


def parse_short_interest_csv(text: str) -> pd.DataFrame:
    """consolidatedShortInterest vendor-verbatim CSV -> frame (vendor column names unchanged)."""
    return pd.read_csv(io.StringIO(text))


def normalize_short_interest(
    df: pd.DataFrame, *, publication_lag_bd: int = PUBLICATION_LAG_BD
) -> pd.DataFrame:
    """Vendor column names -> canonical columns, and derive ``publication_date`` (the only legal
    date for PIT alignment).

    FINRA semi-monthly short interest is published ~8 business days after settlementDate (16:00
    ET); aligning to prices by settlementDate = lookahead. Consumers must take the first trading
    day after ``publication_date`` as the signal's effective day (see
    :func:`quant.data.shortdata.panels.pit_align`).
    """
    out = df.rename(columns=_SI_RENAME)
    cols = [
        "symbol",
        "settlement_date",
        "publication_date",
        "short_interest",
        "prev_short_interest",
        "change_pct",
        "change_shares",
        "avg_daily_volume",
        "days_to_cover",
        "exchange_code",
        "market_class",
    ]
    # coerce + drop rows whose settlement date does not parse: the real archive has a handful of
    # malformed vendor rows (2018 DOD ETN, garbled quotes shift the columns); do not let 4 of
    # 3.86M rows poison the whole load
    out["settlement_date"] = pd.to_datetime(
        out["settlement_date"], format="%Y-%m-%d", errors="coerce"
    )
    out = out[out["settlement_date"].notna()].copy()
    for c in _SI_NUMERIC:
        # always float64 (an int column with NaN drifts to float; pin it so the contract schema
        # stays stable)
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    out["symbol"] = out["symbol"].astype(str)
    out["publication_date"] = out["settlement_date"] + pd.offsets.BusinessDay(publication_lag_bd)
    return out[cols]


# --------------------------------------------------------------------- archive layout
# <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.txt          track B vendor-verbatim
# <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.unavailable  marker: outside retention window
#                                                          (403) / long missing
# <root>/raw/finra/short_interest/consolidated_{Y-m-d}.csv track A vendor-verbatim
#                                                          (partition = settlement date)


def regsho_dir(root: Path | str) -> Path:
    return Path(root) / "raw" / "finra" / "regsho"


def short_interest_dir(root: Path | str) -> Path:
    return Path(root) / "raw" / "finra" / "short_interest"


def _business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def plan_regsho_days(root: Path | str, start: date, end: date) -> list[date]:
    """Business days still to fetch = [start, end] minus archived minus marked-unavailable.

    Idempotent: a cron re-run generates zero traffic."""
    d = regsho_dir(root)
    plan = []
    for day in _business_days(start, end):
        ymd = day.strftime("%Y%m%d")
        if (d / f"CNMSshvol{ymd}.txt").exists() or (d / f"CNMSshvol{ymd}.unavailable").exists():
            continue
        plan.append(day)
    return plan


def plan_short_interest(root: Path | str, partitions: list[str]) -> list[str]:
    """Settlement-date partitions still to fetch = vendor-available minus archived. Idempotent."""
    d = short_interest_dir(root)
    return [p for p in partitions if not (d / f"consolidated_{p}.csv").exists()]


# ------------------------------------------------------------------- network transport
# Structural duck typing: tests inject a FakeSession, production uses requests.Session.


class _HttpResponse(Protocol):
    status_code: int
    text: str
    content: bytes


class HttpSession(Protocol):
    """Minimal HTTP surface the archiver needs (requests.Session satisfies it natively)."""

    def get(self, url: str, timeout: float = 30.0) -> _HttpResponse: ...


class PostSession(Protocol):
    """Data-fetching surface of the FINRA Query API (requests.Session satisfies it natively)."""

    def post(self, url: str, json: dict[str, Any], timeout: float = 60.0) -> _HttpResponse: ...


FINRA_API = "https://api.finra.org"
_SI_DATASET = "/data/group/otcMarket/name/consolidatedShortInterest"
_SI_PARTITIONS = "/partitions/group/otcMarket/name/consolidatedShortInterest"
#: Per-page cap of the FINRA Query API without auth (measured: limit>5000 still returns only 5000
#: rows).
SI_PAGE_SIZE = 5000


#: After how many consecutive days of 404 a file counts as permanently missing (holiday / no file
#: that day); write an .unavailable marker and stop retrying.
MISSING_GRACE_DAYS = 7


def archive_regsho_day(
    root: Path | str,
    day: date,
    *,
    session: HttpSession,
    asof: date | None = None,
) -> str:
    """Archive one day's CNMS file (vendor-verbatim, atomic write). Idempotent: already archived
    or already marked means skip.

    Returns ``archived`` / ``skip`` / ``unavailable`` (403 outside the retention window, or a
    long-standing 404) / ``missing`` (404 in the last few days = possibly not yet published,
    the next cron run retries) / ``error``.
    """
    d = regsho_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    ymd = day.strftime("%Y%m%d")
    out, marker = d / f"CNMSshvol{ymd}.txt", d / f"CNMSshvol{ymd}.unavailable"
    if out.exists() or marker.exists():
        return "skip"
    resp = session.get(regsho_url(day), timeout=30.0)
    if resp.status_code == 200:
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(out)
        return "archived"
    if resp.status_code == 403:
        marker.touch()  # outside the retention window, never retry
        return "unavailable"
    if resp.status_code == 404:
        # a 404 in the last few days = file may not be published yet (it appears after the close);
        # do not mark yet
        if ((asof or date.today()) - day).days <= MISSING_GRACE_DAYS:
            return "missing"
        marker.touch()  # holiday / permanently missing
        return "unavailable"
    return "error"


def list_short_interest_partitions(*, session: HttpSession) -> list[str]:
    """Settlement-date partitions available on the vendor side (ISO dates, ascending); the
    /partitions endpoint."""
    resp = session.get(FINRA_API + _SI_PARTITIONS, timeout=30.0)
    if resp.status_code != 200:
        raise RuntimeError(f"FINRA partitions endpoint HTTP {resp.status_code}")
    doc = json.loads(resp.text)
    return sorted(p["partitions"][0] for p in doc["availablePartitions"])


def archive_short_interest_partition(
    root: Path | str,
    settlement: str,
    *,
    session: PostSession,
    page_size: int = SI_PAGE_SIZE,
) -> str:
    """Archive one settlement-date partition: fetch CSV pages via limit/offset and merge them into
    a single-header file (atomic write).

    Idempotent: already archived means skip (``skip``). 204 / empty page = the partition has no
    rows (``empty``, no file written).
    """
    d = short_interest_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"consolidated_{settlement}.csv"
    if out.exists():
        return "skip"
    lines: list[str] = []
    offset = 0
    while True:
        body = {
            "limit": page_size,
            "offset": offset,
            "compareFilters": [
                {"compareType": "EQUAL", "fieldName": "settlementDate", "fieldValue": settlement}
            ],
        }
        resp = session.post(FINRA_API + _SI_DATASET, json=body, timeout=60.0)
        if resp.status_code == 204:
            rows: list[str] = []
        elif resp.status_code == 200:
            page = resp.text.strip().splitlines()
            if offset == 0 and page:
                lines.append(page[0])  # keep the header only once
            rows = page[1:] if page else []
        else:
            raise RuntimeError(f"FINRA SI partition {settlement} HTTP {resp.status_code}")
        lines.extend(rows)
        if len(rows) < page_size:
            break
        offset += page_size
    if len(lines) <= 1:
        return "empty"
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.replace(out)
    return "archived"


# ------------------------------------------------------------ loaders (schema-on-read)


def _symbol_clause(symbols: list[str] | None, col: str) -> str:
    if not symbols:
        return ""
    quoted = ", ".join("'" + s.replace("'", "''") + "'" for s in symbols)
    return f"where {col} in ({quoted})"


def _and_symbol_clause(symbols: list[str] | None, col: str) -> str:
    clause = _symbol_clause(symbols, col)
    return clause.replace("where", "and", 1) if clause else ""


def load_short_volume(
    root: Path | str,
    *,
    symbols: list[str] | None = None,
) -> pd.DataFrame:
    """Whole Reg SHO archive -> canonical long table (duckdb scans the pipe text; even thousands of
    files take seconds)."""
    import duckdb

    glob = str(regsho_dir(root) / "CNMSshvol*.txt")
    q = f"""
        select
            strptime(cast("Date" as varchar), '%Y%m%d')  as date,
            "Symbol"                                     as symbol,
            cast("ShortVolume" as double)                as short_volume,
            cast("ShortExemptVolume" as double)          as short_exempt_volume,
            cast("TotalVolume" as double)                as total_volume,
            "Market"                                     as market
        from read_csv(
            '{glob}', delim='|', header=true, union_by_name=true,
            strict_mode=false, null_padding=true, all_varchar=true
        )
        where "Symbol" is not null {_and_symbol_clause(symbols, '"Symbol"')}
        order by date, symbol
    """
    return duckdb.sql(q).df()


def load_short_interest(
    root: Path | str,
    *,
    symbols: list[str] | None = None,
    publication_lag_bd: int = PUBLICATION_LAG_BD,
) -> pd.DataFrame:
    """Whole semi-monthly short interest archive -> canonical table (with derived
    publication_date)."""
    import duckdb

    glob = str(short_interest_dir(root) / "consolidated_*.csv")
    # Explicit RFC dialect: vendor data mixes doubled quotes ("") and literal backslashes (A\/S),
    # and duckdb's auto-sniffing blows up; pin delim/quote/escape and keep backslashes as content.
    q = f"""
        select * from read_csv(
            '{glob}', header=true, all_varchar=true, union_by_name=true,
            delim=',', quote='"', escape='"', strict_mode=false
        )
        {_symbol_clause(symbols, '"symbolCode"')}
    """
    raw = duckdb.sql(q).df()
    out = normalize_short_interest(raw, publication_lag_bd=publication_lag_bd)
    return out.sort_values(["settlement_date", "symbol"]).reset_index(drop=True)


def export_warehouse_snapshots(root: Path | str, out_dir: Path | str) -> dict[str, Path]:
    """Archive directory -> two canonical parquet snapshots (the warehouse dbt staging vars point
    at them).

    This is the "sealed snapshot" step of ADR-0003: raw text stays vendor-verbatim, the canonical
    schema is materialised once here, and dbt only does declarative SQL. Returns
    ``{"short_interest": ..., "short_volume": ...}``.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "short_interest": out / "short_interest.parquet",
        "short_volume": out / "short_volume.parquet",
    }
    load_short_interest(root).to_parquet(paths["short_interest"], index=False)
    load_short_volume(root).to_parquet(paths["short_volume"], index=False)
    return paths
