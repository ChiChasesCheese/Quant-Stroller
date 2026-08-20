"""SEC quarterly "Insider Transactions Data Sets" → normalized Form 4 records.

Primary source: ``https://www.sec.gov/files/structureddata/data/
insider-transactions-data-sets/<YYYYqQ>_form345.zip`` (~13 MB/quarter, 2006q1→,
TSV tables). Requests carry a ``User-Agent`` identifying the caller and stay
far below SEC's 10 req/s ceiling (one request per quarter).

The zip's SUBMISSION table has **no acceptance datetime column** — only
``FILING_DATE`` (the EDGAR acceptance *date*; EDGAR rolls post-22:00-ET
acceptances to the next business day). So ``filing_date`` is the PIT anchor at
date granularity and consumers must treat a filing as tradeable no earlier
than the first session after it (see ``pit.net_buyer_ratio``). NEVER align on
``TRANS_DATE`` — the trade predates its public filing by 0-2 days.

Unlike bars (regular time series), an insider record is an *event*: one
non-derivative transaction line reported by one insider in one SEC filing.
``filing_date`` (the EDGAR acceptance date) is the point-in-time anchor — the
market cannot know a trade before its Form 4 was accepted, which happens 0-2
days after ``transaction_date``. Aligning signals on ``transaction_date``
is lookahead; PIT selection lives in :mod:`quant.data.insider.pit`.
"""

from __future__ import annotations

import io
import zipfile

import pandas as pd
import requests

RECORD_COLS = [
    "accession",
    "ticker",
    "issuer_cik",
    "insider_cik",
    "insider_name",
    "form_type",  # "4" or "4/A" (amendment)
    "filing_date",  # EDGAR acceptance date (UTC midnight) — the PIT anchor
    "transaction_date",  # when the insider actually traded (UTC midnight)
    "code",  # SEC transaction code: P (open-market buy), S (sale), ...
    "shares",
    "price",
    "acquired_disposed",  # A / D
]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


_ZIP_URL = (
    "https://www.sec.gov/files/structureddata/data/"
    "insider-transactions-data-sets/{quarter}_form345.zip"
)

# forms that report transactions (3 = initial holdings only; 5 = annual catch-up,
# stale by construction — the tradeable event stream is Form 4 and its amendments)
_FORMS = {"4", "4/A"}

_SUB_COLS = ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"]
_TRANS_COLS = [
    "ACCESSION_NUMBER",
    "TRANS_DATE",
    "TRANS_CODE",
    "TRANS_SHARES",
    "TRANS_PRICEPERSHARE",
    "TRANS_ACQUIRED_DISP_CD",
]
_OWNER_COLS = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME"]


def _read_tsv(zf: zipfile.ZipFile, name: str, usecols: list[str]) -> pd.DataFrame:
    with zf.open(name) as fh:
        return pd.read_csv(fh, sep="\t", dtype=str, usecols=usecols, low_memory=False)


def _utc_dates(s: pd.Series) -> pd.Series:
    # dataset date format is DD-MON-YYYY (e.g. 31-MAR-2025)
    return pd.to_datetime(s, format="%d-%b-%Y", errors="coerce").dt.tz_localize("UTC")


def parse_form345_zip(data: bytes, tickers: list[str] | None = None) -> pd.DataFrame:
    """Normalize one quarterly form345 zip into RECORD_COLS (pure, no network).

    Keeps Form 4 / 4/A non-derivative transactions, one row per reporting owner
    (group filings fan out — insider-count signals need each insider). Rows
    without a parseable ``TRANS_DATE`` or ``TRANS_CODE`` are dropped.
    ``tickers`` (case-insensitive) restricts to a universe at parse time so the
    stored parquet stays small.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        sub = _read_tsv(zf, "SUBMISSION.tsv", _SUB_COLS)
        trans = _read_tsv(zf, "NONDERIV_TRANS.tsv", _TRANS_COLS)
        owner = _read_tsv(zf, "REPORTINGOWNER.tsv", _OWNER_COLS)

    sub = sub[sub["DOCUMENT_TYPE"].isin(_FORMS)]
    sub = sub.assign(ticker=sub["ISSUERTRADINGSYMBOL"].str.upper().str.strip())
    if tickers is not None:
        sub = sub[sub["ticker"].isin({t.upper() for t in tickers})]
    if sub.empty:
        return empty_records()

    df = trans.merge(sub, on="ACCESSION_NUMBER", how="inner").merge(
        owner, on="ACCESSION_NUMBER", how="inner"
    )
    out = pd.DataFrame(
        {
            "accession": df["ACCESSION_NUMBER"],
            "ticker": df["ticker"],
            "issuer_cik": df["ISSUERCIK"],
            "insider_cik": df["RPTOWNERCIK"],
            "insider_name": df["RPTOWNERNAME"],
            "form_type": df["DOCUMENT_TYPE"],
            "filing_date": _utc_dates(df["FILING_DATE"]),
            "transaction_date": _utc_dates(df["TRANS_DATE"]),
            "code": df["TRANS_CODE"],
            "shares": pd.to_numeric(df["TRANS_SHARES"], errors="coerce"),
            "price": pd.to_numeric(df["TRANS_PRICEPERSHARE"], errors="coerce"),
            "acquired_disposed": df["TRANS_ACQUIRED_DISP_CD"],
        }
    )
    out = out.dropna(subset=["filing_date", "transaction_date"])
    out = out[out["code"].notna() & (out["code"].str.strip() != "")]
    return out[RECORD_COLS].reset_index(drop=True)


class SecForm4Source:
    name = "sec"

    def __init__(
        self,
        user_agent: str = "quant-research chizhang2048@gmail.com",
        timeout: float = 60.0,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout

    def fetch_quarter(self, quarter: str, tickers: list[str] | None = None) -> pd.DataFrame:
        """Download and normalize one quarter (e.g. "2025q1"). Raises on HTTP error."""
        resp = requests.get(
            _ZIP_URL.format(quarter=quarter.lower()),
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return parse_form345_zip(resp.content, tickers=tickers)
