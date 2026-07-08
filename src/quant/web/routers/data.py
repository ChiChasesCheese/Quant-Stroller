"""Data-lab endpoints — bounded slices of the repo's datasets for the workbench."""

from __future__ import annotations

from fastapi import APIRouter, Response

from quant.web import datasets
from quant.web.arrow import arrow_response
from quant.web.schemas import Bar, BarsJsonResponse, DataCatalogResponse, SymbolsResponse

router = APIRouter()


@router.get("/catalog", response_model=DataCatalogResponse)
def data_catalog() -> DataCatalogResponse:
    """All registered datasets with per-host availability (fornax panels vs baseline)."""
    return DataCatalogResponse(datasets=datasets.catalog())


@router.get("/symbols", response_model=SymbolsResponse)
def data_symbols(dataset: str, q: str = "", limit: int = 50) -> SymbolsResponse:
    """Search symbols within one dataset; bars entries carry coverage dates."""
    return SymbolsResponse(symbols=datasets.list_symbols(dataset, q=q, limit=limit))


@router.get("/panel", include_in_schema=False)
def data_panel(market: str, start: str, end: str, codes: str | None = None) -> Response:
    """Bounded L2 panel slice as a long-format Arrow IPC stream."""
    code_list = [c.strip() for c in codes.split(",") if c.strip()] if codes else None
    return arrow_response(datasets.read_panel(market, start, end, codes=code_list))


@router.get("/macro", include_in_schema=False)
def data_macro(series: str, start: str, end: str) -> Response:
    """Committed macro series as a long-format Arrow IPC stream."""
    ids = [s.strip() for s in series.split(",") if s.strip()]
    return arrow_response(datasets.read_macro(ids, start, end))


@router.get("/bars", include_in_schema=False)
def data_bars(symbol: str, start: str | None = None, end: str | None = None) -> Response:
    """Single-symbol committed bars as an Arrow IPC stream (Perspective food)."""
    return arrow_response(datasets.read_bars(symbol, start=start, end=end))


@router.get("/bars/json", response_model=BarsJsonResponse)
def data_bars_json(
    symbol: str, start: str | None = None, end: str | None = None
) -> BarsJsonResponse:
    """Single-symbol committed bars as JSON — the candle page's typed path."""
    df = datasets.read_bars(symbol, start=start, end=end)
    bars = [
        Bar(
            time=ts.date().isoformat(),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )
        for ts, row in df.iterrows()
    ]
    return BarsJsonResponse(symbol=symbol, timeframe="1d", bars=bars)
