"""CFTC Commitments of Traders (COT) — Socrata fetch, normalization, PIT features.

Data: weekly futures positioning reports off the CFTC's public Socrata API
(``publicreporting.cftc.gov``, keyless). Three report families are exposed;
the *legacy* futures-only dataset reaches back to 1986:

* ``legacy``        — ``6dca-aqww`` (non-commercial / commercial split, 1986→)
* ``disaggregated`` — ``72hh-3qpy`` (producer / swap / managed-money, 2006→)
* ``tff``           — ``gpe5-46if`` (Traders in Financial Futures, 2006→)

**Publication lag is contractual** (``config/data_contracts/cftc_cot.yaml``):
the report snapshots Tuesday's open interest but is released **Friday 15:30
ET** — a 3-day lag. Every normalized row carries ``published_at``; research
must align on it (:func:`as_of_daily`). Aligning on ``report_date`` reads the
positions three days before the market could — a classic lookahead.

Layer discipline: :func:`fetch_cot` returns the vendor payload *verbatim* (the
raw stage — the archiver ``scripts/cot_archive.py`` persists it untouched plus
the ``published_at`` stamp); :func:`normalize_cot` is the schema-on-read
canonical view; :func:`net_positioning_z` / :func:`as_of_daily` are the panel
features research consumes. No API key, no new dependencies.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import requests
from loguru import logger

#: report family -> Socrata dataset id (publicreporting.cftc.gov)
COT_DATASETS: dict[str, str] = {
    "legacy": "6dca-aqww",
    "disaggregated": "72hh-3qpy",
    "tff": "gpe5-46if",
}

_BASE = "https://publicreporting.cftc.gov/resource/{dataset}.json"
_DATE_COL = "report_date_as_yyyy_mm_dd"

#: Friday release: days from the Tuesday report date, and the ET wall-clock time.
RELEASE_LAG_DAYS = 3
RELEASE_TIME_ET = "15:30"

# vendor -> canonical column names (legacy dataset)
_CANONICAL = {
    "cftc_contract_market_code": "contract_code",
    "contract_market_name": "market_name",
    _DATE_COL: "report_date",
    "open_interest_all": "open_interest",
    "noncomm_positions_long_all": "noncomm_long",
    "noncomm_positions_short_all": "noncomm_short",
    "comm_positions_long_all": "comm_long",
    "comm_positions_short_all": "comm_short",
}


def cot_published_at(report_date: pd.Timestamp) -> pd.Timestamp:
    """UTC publication timestamp for a COT ``report_date``.

    Tuesday data is released the following **Friday at 15:30 ET** (CFTC release
    schedule). Holiday-shifted report dates (e.g. a Wednesday snapshot) roll to
    the next Friday at least :data:`RELEASE_LAG_DAYS` days out. ET wall-clock is
    converted through ``America/New_York`` so DST is handled."""
    rd = pd.Timestamp(report_date)
    if rd.tzinfo is not None:
        rd = rd.tz_convert(None)
    candidate = rd.normalize() + pd.Timedelta(days=RELEASE_LAG_DAYS)
    candidate += pd.Timedelta(days=(4 - candidate.weekday()) % 7)  # roll forward to Friday
    et = pd.Timestamp(f"{candidate.date()} {RELEASE_TIME_ET}", tz="America/New_York")
    return et.tz_convert("UTC")


def fetch_cot(
    dataset: str = "legacy",
    start: pd.Timestamp | str | None = None,
    end: pd.Timestamp | str | None = None,
    contract_codes: list[str] | None = None,
    *,
    page_size: int = 50_000,
    timeout: float = 60.0,
) -> pd.DataFrame:
    """Fetch vendor-verbatim COT rows from the Socrata API (keyless, paginated).

    Returns the raw payload untouched (all-string values, vendor column names) —
    the raw-stage discipline; use :func:`normalize_cot` for the typed view."""
    dataset_id = COT_DATASETS[dataset]
    url = _BASE.format(dataset=dataset_id)
    clauses: list[str] = []
    if start is not None:
        clauses.append(f"{_DATE_COL} >= '{pd.Timestamp(start).date().isoformat()}'")
    if end is not None:
        clauses.append(f"{_DATE_COL} <= '{pd.Timestamp(end).date().isoformat()}'")
    if contract_codes:
        codes = ", ".join(f"'{c}'" for c in contract_codes)
        clauses.append(f"cftc_contract_market_code in ({codes})")

    frames: list[pd.DataFrame] = []
    offset = 0
    while True:
        params: dict[str, str | int] = {
            "$limit": page_size,
            "$offset": offset,
            "$order": f"{_DATE_COL}, cftc_contract_market_code",
        }
        if clauses:
            params["$where"] = " AND ".join(clauses)
        resp = requests.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        rows = resp.json()
        if rows:
            frames.append(pd.DataFrame(rows))
        logger.debug("cot fetch {} offset={} rows={}", dataset, offset, len(rows))
        if len(rows) < page_size:
            break
        offset += page_size
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def normalize_cot(raw: pd.DataFrame) -> pd.DataFrame:
    """Vendor-verbatim rows -> canonical typed frame, grain ``contract_code x report_date``.

    Adds ``published_at`` (the Friday 15:30 ET release, in UTC), ``net_noncomm``
    (non-commercial long - short) and ``net_noncomm_frac`` (net over open
    interest; NaN when open interest is 0). Sorted by contract then report date."""
    df = raw[list(_CANONICAL)].rename(columns=_CANONICAL).copy()
    df["report_date"] = pd.to_datetime(df["report_date"], utc=True)
    for col in ("open_interest", "noncomm_long", "noncomm_short", "comm_long", "comm_short"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df["published_at"] = df["report_date"].map(cot_published_at)
    df["net_noncomm"] = df["noncomm_long"] - df["noncomm_short"]
    df["net_noncomm_frac"] = df["net_noncomm"] / df["open_interest"].replace(0.0, np.nan)
    cols = [
        "contract_code",
        "market_name",
        "report_date",
        "published_at",
        "open_interest",
        "noncomm_long",
        "noncomm_short",
        "comm_long",
        "comm_short",
        "net_noncomm",
        "net_noncomm_frac",
    ]
    return (
        df[cols]
        .drop_duplicates(subset=["contract_code", "report_date"], keep="last")
        .sort_values(["contract_code", "report_date"])
        .reset_index(drop=True)
    )


def net_positioning_z(
    df: pd.DataFrame,
    *,
    window: int = 156,
    min_periods: int = 52,
    column: str = "net_noncomm_frac",
) -> pd.DataFrame:
    """Trailing z-score of net positioning, per contract: a ``report_date x contract_code`` panel.

    The z at report ``r`` uses only reports at or before ``r`` (rolling trailing
    window, default 3 years of weeklies) — causal at the *report* grain. It still
    publishes with the report's own 3-day lag: project onto trading days with
    :func:`as_of_daily`, never by ``report_date``."""
    wide = df.pivot_table(index="report_date", columns="contract_code", values=column)
    mean = wide.rolling(window, min_periods=min_periods).mean()
    std = wide.rolling(window, min_periods=min_periods).std(ddof=0)
    z = (wide - mean) / std.replace(0.0, np.nan)
    return z.astype(float)


def as_of_daily(
    df: pd.DataFrame,
    index: pd.DatetimeIndex,
    value_col: str,
) -> pd.DataFrame:
    """Project weekly COT values onto a daily index, visible only from ``published_at``.

    For each contract, the value at day ``t`` is the latest report whose
    ``published_at`` ≤ ``t`` (then carried forward). By construction nothing is
    visible before its release — the PIT guarantee the tests pin down."""
    if index.tz is None:
        raise ValueError("as_of_daily requires a tz-aware daily index (UTC)")
    out: dict[str, pd.Series] = {}
    for code, grp in df.groupby("contract_code"):
        s = grp.set_index("published_at")[value_col].sort_index()
        s = s[~s.index.duplicated(keep="last")]
        merged = s.reindex(s.index.union(index)).ffill()
        out[str(code)] = merged.reindex(index)
    return pd.DataFrame(out, index=index)
