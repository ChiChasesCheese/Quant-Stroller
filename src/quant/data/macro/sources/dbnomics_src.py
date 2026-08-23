"""DBnomics — one keyless aggregator for ECB / NBS / IMF / BIS statistical series.

The OECD money-supply mirrors on FRED (``MANMM101*``, ``MYAGM2*``) stopped updating in
2023-11 when OECD MEI was discontinued, so non-US money aggregates need the publishers'
own feeds. DBnomics (https://db.nomics.world) re-serves them through a single JSON API,
``/v22/series/{PROVIDER}/{DATASET}/{SERIES}?observations=1``, which is what the catalog's
``dbnomics=`` field addresses. Probed 2026-08-23: ECB BSI euro-area M1/M2 to 2026-06, NBS
China M0/M1/M2 to 2026-02, IMF IFS Japan broad money to 2025-02 — the mirror lag is why
those catalog rows carry conservative ``pub_lag_bdays``.

Periods arrive as ``YYYY-MM`` for monthly data; they are stamped on the **first day of the
period** (ECB/IMF convention) and the PIT layer pushes visibility forward by the catalog lag.
Values come back as floats or ``"NA"``; NA is dropped, never zero-filled.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_BASE = "https://api.db.nomics.world/v22/series"


def parse_dbnomics_payload(payload: dict[str, Any], series_id: str) -> pd.DataFrame:
    """``{"series": {"docs": [{"period": [...], "value": [...]}]}}`` → long macro records."""
    docs = (payload.get("series") or {}).get("docs") or []
    if not docs:
        return empty_series()
    doc = docs[0]
    periods = doc.get("period") or []
    values = doc.get("value") or []
    if not periods or len(periods) != len(values):
        return empty_series()
    frame = pd.DataFrame({"period": periods, "value": values})
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["value"])
    if frame.empty:
        return empty_series()
    frame["date"] = pd.to_datetime(frame["period"].astype(str), utc=True, errors="coerce")
    frame = frame.dropna(subset=["date"])
    frame["series_id"] = series_id
    return frame.loc[:, MACRO_COLS].sort_values("date").reset_index(drop=True)


class DBnomicsSource(MacroSource):
    """Serve catalog ids carrying a ``dbnomics`` address; skip everything else."""

    name = "dbnomics"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = []
        for sid in series_ids:
            spec = SERIES.get(sid)
            if spec is None or not spec.dbnomics:
                continue
            payload = self._get(spec.dbnomics)
            frame = parse_dbnomics_payload(payload, sid)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            return empty_series()
        out = pd.concat(frames, ignore_index=True)
        lo, hi = _utc(start), _utc(end)
        out = out[(out["date"] >= lo) & (out["date"] <= hi)]
        return out.sort_values(["series_id", "date"]).reset_index(drop=True)

    def _get(self, address: str) -> dict[str, Any]:
        url = f"{_BASE}/{address}"
        try:
            resp = requests.get(url, params={"observations": 1}, timeout=self.timeout)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        except (requests.RequestException, ValueError) as exc:
            logger.warning("DBnomics {} unreachable: {}", address, exc)
            return {}


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
