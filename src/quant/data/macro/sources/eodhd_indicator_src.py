"""EODHD macro-*indicator* source — paved today, dormant until the plan is upgraded.

The ``macro-indicator`` (GDP, unemployment, ...) and ``economic-events``
(calendar) endpoints 403 on the current plan. Rather than leave a TODO, this
source is fully wired: it builds the right request and *parses the 200 branch*,
but on the 403 it raises :class:`MacroAccessError` naming the endpoint so the
gap is self-explanatory. When the plan is upgraded, no code changes — the calls
simply start returning data, and the ``xfail`` tests flip to pass.

Returned shape: ``gdp``/``unemployment`` -> DataFrame[date, value] (tz-aware UTC);
``economic_events`` -> the raw events DataFrame."""

from __future__ import annotations

import pandas as pd
import requests  # type: ignore[import-untyped]

from quant.config import settings
from quant.data.macro.base import MacroAccessError

_BASE = "https://eodhd.com/api"


class EODHDIndicatorSource:
    name = "eodhd_indicator"

    def __init__(self, api_key: str | None = None, timeout: float = 20.0) -> None:
        self.api_key = api_key if api_key is not None else settings().eodhd_api_key
        self.timeout = timeout

    def gdp(self, country: str = "USA") -> pd.DataFrame:
        return self._indicator(country, "gdp_current_usd")

    def unemployment(self, country: str = "USA") -> pd.DataFrame:
        return self._indicator(country, "unemployment_total_percent")

    def _indicator(self, country: str, indicator: str) -> pd.DataFrame:
        rows = self._get(
            f"macro-indicator/{country}",
            {"indicator": indicator},
            endpoint="macro-indicator",
        )
        df = pd.DataFrame(rows)
        if df.empty:
            return pd.DataFrame(columns=["date", "value"])
        return pd.DataFrame(
            {
                "date": pd.to_datetime(df["Date"], utc=True),
                "value": pd.to_numeric(df["Value"], errors="coerce"),
            }
        ).dropna(subset=["value"])

    def economic_events(
        self, country: str | None = None, start: str | None = None, end: str | None = None
    ) -> pd.DataFrame:
        params: dict[str, str] = {}
        if country:
            params["country"] = country
        if start:
            params["from"] = start
        if end:
            params["to"] = end
        rows = self._get("economic-events", params, endpoint="economic-events")
        return pd.DataFrame(rows)

    def _get(self, path: str, params: dict[str, str], *, endpoint: str) -> list[dict]:  # type: ignore[type-arg]
        if not self.api_key:
            raise MacroAccessError(
                f"EODHD {endpoint} needs an api key (set EODHD_API_KEY); none configured"
            )
        full = {**params, "api_token": self.api_key, "fmt": "json"}
        resp = requests.get(f"{_BASE}/{path}", params=full, timeout=self.timeout)
        if resp.status_code == 403:
            raise MacroAccessError(
                f"EODHD {endpoint} is Forbidden on the current plan — requires a plan "
                f"upgrade. Available today: EOD GBOND/INDX/US + sentiments."
            )
        if resp.status_code != 200:
            raise MacroAccessError(f"EODHD {endpoint} -> HTTP {resp.status_code}")
        try:
            data: list[dict] = resp.json()  # type: ignore[type-arg]
        except ValueError as exc:
            raise MacroAccessError(f"EODHD {endpoint} returned non-JSON") from exc
        return data
