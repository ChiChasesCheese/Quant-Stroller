"""KenFrenchSource — monthly factor returns from the Ken French Data Library.

The library ships each dataset as a zip at a stable URL
(``.../ftp/<dataset>_CSV.zip``) whose single member is ``<dataset>.csv``. Each CSV
opens with a free-text header, then a monthly table (``YYYYMM`` stamps, values in
**percent**), then — after a blank line — an annual table with the same columns.
We parse only the monthly block (rows whose first token is a 6-digit ``YYYYMM``),
divide by 100 to a decimal return, and stamp each observation at the **month end**
in UTC (the return is realized only once the month closes — the causal timestamp).

Free and keyless. In a network-restricted sandbox the fetch raises the underlying
network error; callers wanting graceful degradation should catch it (the store's
cache-first path means a committed baseline serves offline)."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime

import pandas as pd
import requests

from quant.core.clock import to_utc
from quant.data.factors.base import FACTOR_COLS, FactorReturnSource, empty_factors
from quant.data.factors.catalog import get_factor

_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp"
_YYYYMM = re.compile(r"^\d{6}$")
_TIMEOUT = 30


def _month_end(yyyymm: str) -> pd.Timestamp:
    ts = pd.Timestamp(f"{yyyymm[:4]}-{yyyymm[4:6]}-01", tz="UTC") + pd.offsets.MonthEnd(0)
    return ts


def parse_ken_french_csv(text: str) -> pd.DataFrame:
    """Parse the *monthly* block of a Ken French CSV into a wide ``date x column`` frame.

    Robust to the free-text header and the trailing annual table: it locks onto the
    first header row (a line beginning with ``,`` that names the factor columns) and
    reads consecutive ``YYYYMM`` rows until the block ends."""
    lines = text.splitlines()
    header_idx = None
    columns: list[str] = []
    for i, line in enumerate(lines):
        if line.startswith(",") and any(c.strip() for c in line.split(",")[1:]):
            columns = [c.strip() for c in line.split(",")][1:]
            header_idx = i
            break
    if header_idx is None:
        return pd.DataFrame()
    records: list[tuple[pd.Timestamp, list[float]]] = []
    for line in lines[header_idx + 1 :]:
        tok = line.split(",")
        stamp = tok[0].strip()
        if not _YYYYMM.match(stamp):
            if records:  # first gap after data = end of the monthly block
                break
            continue
        vals = [float(x) for x in tok[1 : 1 + len(columns)]]
        records.append((_month_end(stamp), vals))
    if not records:
        return pd.DataFrame()
    idx = pd.DatetimeIndex([r[0] for r in records], name="date")
    return pd.DataFrame([r[1] for r in records], index=idx, columns=columns)


class KenFrenchSource(FactorReturnSource):
    """Fetch monthly factor returns from the Ken French Data Library (decimal returns)."""

    name = "ken_french"

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session

    def _download(self, dataset: str) -> str:
        url = f"{_BASE}/{dataset}_CSV.zip"
        getter = self._session.get if self._session is not None else requests.get
        resp = getter(url, timeout=_TIMEOUT, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            member = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            return z.read(member).decode("latin-1")

    def fetch(
        self,
        factor_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        start_ts, end_ts = to_utc(pd.Timestamp(start)), to_utc(pd.Timestamp(end))
        # Group requested ids by their source dataset so each zip is pulled at most once.
        # Each entry is (factor_id, columns): a single-column series carries one column,
        # a Hi-Lo spread carries two (the second is subtracted).
        by_dataset: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
        for fid in factor_ids:
            spec = get_factor(fid)
            if spec.ken_french is not None:
                dataset, column = spec.ken_french
                by_dataset.setdefault(dataset, []).append((fid, (column,)))
            elif spec.ken_french_spread is not None:
                dataset, hi, lo = spec.ken_french_spread
                by_dataset.setdefault(dataset, []).append((fid, (hi, lo)))
            # else: not served by Ken French — silently skip (composite fallback)

        frames: list[pd.DataFrame] = []
        for dataset, requests_ in by_dataset.items():
            wide = parse_ken_french_csv(self._download(dataset))
            if wide.empty:
                continue
            for fid, columns in requests_:
                if any(c not in wide.columns for c in columns):
                    continue
                sub = wide[list(columns)]
                # Ken French uses -99.99 / -999 as missing sentinels — drop any month
                # where any leg is missing before differencing.
                sub = sub[(sub.index >= start_ts) & (sub.index <= end_ts)]
                sub = sub[(sub > -99.0).all(axis=1)]
                if sub.empty:
                    continue
                ser = sub[columns[0]] if len(columns) == 1 else sub[columns[0]] - sub[columns[1]]
                frames.append(
                    pd.DataFrame(
                        {
                            "factor_id": fid,
                            "date": ser.index,
                            "ret": (ser.to_numpy() / 100.0),
                        }
                    )
                )
        if not frames:
            return empty_factors()
        out = pd.concat(frames, ignore_index=True)
        return out.sort_values(["factor_id", "date"]).reset_index(drop=True)[FACTOR_COLS]
