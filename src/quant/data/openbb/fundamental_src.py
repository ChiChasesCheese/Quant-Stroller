"""OpenBB fundamentals — exploration only; never production PIT.

Live path calls ``obb.equity.fundamental.ratios`` / ``metrics`` (default
provider=fmp). Records lack reliable ``filed_date`` → exploration axis only;
production PIT stays on :class:`~quant.data.fundamentals.edgar.EdgarFundamentalSource`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd

from quant.data.fundamentals.base import FundamentalSource, empty_records
from quant.data.openbb.client import require_openbb
from quant.data.openbb.to_fundamentals import assert_not_production_pit, to_fundamentals

FetchFn = Callable[..., pd.DataFrame]

# OpenBB FMP column ownership (probe 2026-07-18 / qs-6td). Overlap prefers metrics.
_METRICS_CONCEPTS = frozenset(
    {
        "market_cap",
        "enterprise_value",
        "ev_to_sales",
        "ev_to_operating_cash_flow",
        "ev_to_free_cash_flow",
        "ev_to_ebitda",
        "net_debt_to_ebitda",
        "income_quality",
        "graham_number",
        "graham_net_net",
        "tax_burden",
        "interest_burden",
        "working_capital",
        "invested_capital",
        "return_on_assets",
        "operating_return_on_assets",
        "return_on_tangible_assets",
        "return_on_equity",
        "return_on_invested_capital",
        "return_on_capital_employed",
        "earnings_yield",
        "free_cash_flow_yield",
        "capex_to_operating_cash_flow",
        "capex_to_depreciation",
        "capex_to_revenue",
        "sales_general_and_administrative_to_revenue",
        "stock_based_compensation_to_revenue",
        "intangibles_to_total_assets",
        "average_receivables",
        "average_payables",
        "average_inventory",
        "days_of_sales_outstanding",
        "days_of_payables_outstanding",
        "days_of_inventory_outstanding",
        "operating_cycle",
        "cash_conversion_cycle",
        "free_cash_flow_to_equity",
        "free_cash_flow_to_firm",
        "tangible_asset_value",
        "net_current_asset_value",
    }
)


class OpenBBFundamentalSource(FundamentalSource):
    """Fetch fundamentals via OpenBB. Defaults to non-PIT exploration records."""

    name = "openbb_fundamentals"

    def __init__(
        self,
        provider: str = "fmp",
        *,
        pit: bool = False,
        fetch_fn: FetchFn | None = None,
    ) -> None:
        assert_not_production_pit(pit=pit, has_filed_date=False)
        self.provider = provider
        self.pit = pit
        self._fetch_fn = fetch_fn

    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        _ = start, end
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            for concept in concepts:
                raw = self._fetch_one(ticker=ticker, concept=concept)
                if raw is None or raw.empty:
                    continue
                frames.append(
                    to_fundamentals(
                        raw,
                        ticker=ticker,
                        concept=concept,
                        allow_missing_filed_date=True,
                    )
                )
        if not frames:
            return empty_records()
        return pd.concat(frames, ignore_index=True)

    def _fetch_one(self, *, ticker: str, concept: str) -> pd.DataFrame:
        if self._fetch_fn is not None:
            return self._fetch_fn(ticker=ticker, concept=concept, provider=self.provider)
        return _obb_fundamental_concept(
            ticker=ticker,
            concept=concept,
            provider=self.provider,
        )


def _route_for_concept(concept: str) -> str:
    """Return ``metrics``, ``ratios``, or ``auto`` (try metrics then ratios)."""
    key = concept.lower()
    if key in _METRICS_CONCEPTS:
        return "metrics"
    return "ratios"


def _result_to_df(result: Any) -> pd.DataFrame:
    if hasattr(result, "to_df"):
        return result.to_df()
    if hasattr(result, "to_dataframe"):
        return result.to_dataframe()
    if isinstance(result, pd.DataFrame):
        return result
    raise TypeError(f"unexpected OpenBB fundamental result type: {type(result)!r}")


def _obb_call_route(*, ticker: str, provider: str, route: str) -> pd.DataFrame:
    obb = require_openbb()
    fundamental = getattr(getattr(obb, "equity", None), "fundamental", None)
    if fundamental is None:
        raise RuntimeError("installed OpenBB build has no equity.fundamental")
    fn = getattr(fundamental, route, None)
    if fn is None:
        raise RuntimeError(f"installed OpenBB build has no equity.fundamental.{route}")
    result: Any = fn(symbol=ticker, provider=provider, period="annual", limit=20)
    return _result_to_df(result)


def _obb_fundamental_concept(
    *,
    ticker: str,
    concept: str,
    provider: str,
) -> pd.DataFrame:
    """Live OpenBB FMP ratios/metrics fetch for one ticker x concept (non-PIT)."""
    route = _route_for_concept(concept)
    routes = (route,) if route != "auto" else ("metrics", "ratios")
    key = concept.lower()
    last: pd.DataFrame | None = None
    for r in routes:
        df = _obb_call_route(ticker=ticker, provider=provider, route=r)
        last = df
        cols = {str(c).lower() for c in df.columns}
        if key in cols:
            return df
    if last is None or last.empty:
        return empty_records()
    # Concept missing from preferred route — return empty (caller skips).
    return empty_records()
