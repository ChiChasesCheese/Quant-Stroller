"""EODHD macro-*indicator* source — paved today, dormant until the plan is upgraded.

The ``macro-indicator`` (GDP, unemployment, ...) and ``economic-events``
(calendar) endpoints 403 on the current plan. Rather than leave a TODO, this
source is fully wired: it builds the right request and *parses the 200 branch*,
but on the 403 it raises :class:`MacroAccessError` naming the endpoint so the
gap is self-explanatory. When the plan is upgraded, no code changes — the calls
simply start returning data, and the ``xfail`` tests flip to pass.

Returned shape: ``gdp``/``unemployment`` -> DataFrame[date, value] (tz-aware UTC);
``economic_events`` -> the raw events DataFrame.

Every failure a caller sees from here is a :class:`MacroAccessError` naming the
endpoint — including an unreachable host, whose transport exception is redacted
before it is quoted. This module authenticates by query string, so its request
URL contains the credential and its exceptions must never be quoted raw
(qs-e1nu.18 N2; the sibling EODHD modules have done this since qs-wm55)."""

from __future__ import annotations

import pandas as pd
import requests

from quant.config import redact_exception_chain, settings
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
        try:
            resp = requests.get(f"{_BASE}/{path}", params=full, timeout=self.timeout)
        except requests.RequestException as exc:
            # The module that holds the credential owns keeping it out of prose. The other
            # three EODHD modules already do; this one had no ``try`` at all, so a transport
            # failure escaped verbatim with ``api_token=<key>`` in the query string, and a
            # transport failure fires while the key is still LIVE (qs-e1nu.18 N2).
            #
            # Redact the chain before re-raising: urllib3's original hangs off
            # ``__context__`` and carries the same URL. ``MacroAccessError`` rather than a
            # bare re-raise keeps this module's one contract — every failure a caller sees
            # from here names the endpoint — and ``from exc`` keeps the (now redacted)
            # transport detail for whoever has to diagnose it.
            raise MacroAccessError(
                f"EODHD {endpoint} unreachable: {redact_exception_chain(exc)}"
            ) from exc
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
