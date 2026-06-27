"""SEC EDGAR fundamentals via the free companyfacts JSON API (point-in-time).

v1 hits `data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json` directly: each fact
carries `filed` (the PIT anchor) and `form`. The same period appears once per
filing (as-reported versions), all preserved. NOTE: never collapse to a single
"latest" value here — that would be a restatement and reintroduce lookahead;
point-in-time selection happens in `pit.as_of_panel`."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import pandas as pd
import requests  # type: ignore[import-untyped]

from quant.data.fundamentals.base import RECORD_COLS, FundamentalSource, empty_records

_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def parse_companyfacts(
    payload: dict[str, Any], ticker: str, cik: str, concepts: list[str]
) -> pd.DataFrame:
    facts = (payload.get("facts") or {}).get("us-gaap") or {}
    rows: list[dict[str, Any]] = []
    for concept in concepts:
        node = facts.get(concept)
        if not node:
            continue
        for unit, items in node.get("units", {}).items():
            for it in items:
                if not all(k in it for k in ("end", "filed", "val")):
                    continue
                rows.append(
                    {
                        "ticker": ticker,
                        "cik": cik,
                        "concept": concept,
                        "period_start": (
                            pd.Timestamp(it["start"], tz="UTC") if it.get("start") else pd.NaT
                        ),
                        "period_end": pd.Timestamp(it["end"], tz="UTC"),
                        "filed_date": pd.Timestamp(it["filed"], tz="UTC"),
                        "value": float(it["val"]),
                        "form": it.get("form", ""),
                        "unit": unit,
                    }
                )
    if not rows:
        return empty_records()
    return pd.DataFrame(rows, columns=RECORD_COLS)


class EdgarFundamentalSource(FundamentalSource):
    name = "edgar"

    def __init__(
        self,
        cik_map: dict[str, str] | None = None,
        user_agent: str = "quant-research chizhang2048@gmail.com",
        timeout: float = 15.0,
    ) -> None:
        self._cik_map = cik_map
        self.user_agent = user_agent
        self.timeout = timeout

    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            cik = self._cik_for(ticker)
            if cik is None:
                continue
            try:
                payload = self._fetch_companyfacts(cik)
            except requests.RequestException:
                continue  # no companyfacts (ETF/trust/foreign filer, 404) → skip ticker
            frames.append(parse_companyfacts(payload, ticker, cik, concepts))
            time.sleep(0.12)  # EDGAR ~10 req/s politeness
        if not frames:
            return empty_records()
        out = pd.concat(frames, ignore_index=True)
        if start is not None:
            out = out[out["filed_date"] >= pd.Timestamp(start)]
        if end is not None:
            out = out[out["filed_date"] <= pd.Timestamp(end)]
        return out.reset_index(drop=True)

    def _cik_for(self, ticker: str) -> str | None:
        if self._cik_map is None:
            self._cik_map = self._load_cik_map()
        return self._cik_map.get(ticker.upper())

    def _fetch_companyfacts(self, cik: str) -> dict[str, Any]:
        resp = requests.get(
            _FACTS_URL.format(cik=cik),
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    def _load_cik_map(self) -> dict[str, str]:
        resp = requests.get(
            _TICKERS_URL, headers={"User-Agent": self.user_agent}, timeout=self.timeout
        )
        resp.raise_for_status()
        return {
            row["ticker"].upper(): f"{int(row['cik_str']):010d}" for row in resp.json().values()
        }
