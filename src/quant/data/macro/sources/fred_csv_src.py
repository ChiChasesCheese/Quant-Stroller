"""FRED via the public CSV endpoint — no API key, no entitlement, no vendor account.

Every other macro adapter here needs a key or a plan (``alfred_src`` wants ``FRED_API_KEY``;
``eodhd_src`` wants a live EODHD subscription, which expired 2026-07-31). FRED also serves
every series it publishes as a plain CSV at ``fredgraph.csv?id=<SERIES>``, unauthenticated.
That is enough for any research use that does not need *vintages*, and it means a macro series
can enter the system without a procurement decision.

**What it is not.** This endpoint returns the series *as it stands today*, not as it stood on
some past date. Revised series read as if the revisions were always known. For genuinely
point-in-time work — anything where the publication lag is part of the signal — use
``alfred_src`` with a key instead. The series this adapter was added for (short-term interbank
rates) are market rates: they are observable the day they happen and are effectively never
revised, so the distinction does not bite. Callers of *revised* macro (GDP, payrolls) must not
route through here without thinking about it, which is why this is a named adapter rather than
a silent default.

Missing observations arrive as ``"."`` in the CSV and are dropped, not zero-filled.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from urllib.request import Request, urlopen

import pandas as pd

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}"


def parse_fred_csv(text: str, series_id: str) -> pd.DataFrame:
    """FRED's two-column CSV (``DATE,<ID>``) → long-format macro records."""
    rows: list[dict[str, object]] = []
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header is None or len(header) < 2:
        return empty_series()
    for row in reader:
        if len(row) < 2:
            continue
        raw = row[1].strip()
        if raw in (".", "", "NA"):  # FRED's missing marker — drop, never zero-fill
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        rows.append({"series_id": series_id, "date": row[0].strip(), "value": value})
    if not rows:
        return empty_series()
    out = pd.DataFrame(rows)
    out["date"] = pd.to_datetime(out["date"], utc=True)
    return out.loc[:, MACRO_COLS].sort_values("date").reset_index(drop=True)


class FredCsvMacroSource(MacroSource):
    """Keyless FRED reader. Skips ids the catalog has no ``fred`` mapping for."""

    name = "fred_csv"

    def __init__(self, *, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch(
        self,
        series_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        frames = []
        for sid in series_ids:
            spec = SERIES.get(sid)
            if spec is None or not spec.fred:
                continue  # not ours — a composite source fills it
            try:
                req = Request(
                    _URL.format(fred_id=spec.fred), headers={"User-Agent": "quant-research"}
                )
                with urlopen(req, timeout=self.timeout) as resp:
                    text = resp.read().decode("utf-8", errors="replace")
            except Exception:
                continue
            frame = parse_fred_csv(text, sid)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            return empty_series()
        out = pd.concat(frames, ignore_index=True)
        lo = (
            pd.Timestamp(start, tz="UTC")
            if pd.Timestamp(start).tzinfo is None
            else pd.Timestamp(start)
        )
        hi = pd.Timestamp(end, tz="UTC") if pd.Timestamp(end).tzinfo is None else pd.Timestamp(end)
        out = out[(out["date"] >= lo) & (out["date"] <= hi)]
        return out.sort_values(["series_id", "date"]).reset_index(drop=True)
