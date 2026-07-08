"""Data-lab endpoints — bounded slices of the repo's datasets for the workbench."""

from __future__ import annotations

from fastapi import APIRouter

from quant.web import datasets
from quant.web.schemas import DataCatalogResponse, SymbolsResponse

router = APIRouter()


@router.get("/catalog", response_model=DataCatalogResponse)
def data_catalog() -> DataCatalogResponse:
    """All registered datasets with per-host availability (fornax panels vs baseline)."""
    return DataCatalogResponse(datasets=datasets.catalog())


@router.get("/symbols", response_model=SymbolsResponse)
def data_symbols(dataset: str, q: str = "", limit: int = 50) -> SymbolsResponse:
    """Search symbols within one dataset; bars entries carry coverage dates."""
    return SymbolsResponse(symbols=datasets.list_symbols(dataset, q=q, limit=limit))
