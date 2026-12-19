"""Market backtest and data-health endpoints — SMA-crossover backtest + store-wide health audit.

Mirrors the retired Streamlit ``tab_market`` block (qs-6yyk.6): reads the
``CsvBarStore`` baseline cache (offline, no network), runs the vectorized research
backtest (``quant.reports.sma_backtest`` — next-bar close-to-close fills, the cloud
fallback; the execution-realistic verdict stays with ``NautilusEngine`` locally) and the
per-symbol health audit (``quant.reports.data_health_table``). The health audit walks
every baseline symbol (~90) and takes a few seconds — cached with ``lru_cache`` like
``quant.web.deps.get_baseline``.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd
from fastapi import APIRouter, HTTPException

from quant.web.schemas import (
    BacktestResponse,
    BacktestSummary,
    DataHealthResponse,
    SeriesFrame,
    Table,
)
from quant.web.serialize import frame_to_series, frame_to_table

router = APIRouter()


@lru_cache(maxsize=1)
def _health_table() -> pd.DataFrame:
    from quant.reports import data_health_table

    return data_health_table()


@router.get("/market/backtest", response_model=BacktestResponse)
def market_backtest(symbol: str, fast: int = 20, slow: int = 50) -> BacktestResponse:
    """Vectorized SMA-crossover backtest on the baseline cache for one symbol."""
    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore
    from quant.reports import sma_backtest

    if fast >= slow:
        raise HTTPException(status_code=422, detail="fast must be < slow")

    try:
        sym = Symbol.parse(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    bars = CsvBarStore().read_bars(sym, "1d").sort_values("ts").reset_index(drop=True)
    if bars.empty:
        raise HTTPException(status_code=404, detail=f"no bars for {symbol!r} in the baseline cache")

    bt = sma_backtest(bars, fast=fast, slow=slow, periods_per_year=252)
    summary = bt["summary"]
    assert isinstance(summary, dict)
    equity = bt["equity"]
    assert isinstance(equity, pd.Series)

    def _or_none(key: str) -> float | None:
        value = summary.get(key, float("nan"))
        return None if pd.isna(value) else float(value)

    return BacktestResponse(
        equity=SeriesFrame.model_validate(frame_to_series(equity.to_frame("equity"))),
        summary=BacktestSummary(
            total_return=float(summary["total_return"]),
            cagr=_or_none("cagr"),
            sharpe=float(summary["sharpe"]),
            sortino=_or_none("sortino"),
            max_drawdown=float(summary["max_drawdown"]),
        ),
    )


@router.get("/market/health", response_model=DataHealthResponse)
def market_health() -> DataHealthResponse:
    """Store-wide data-health table for the baseline cache (cached, offline)."""
    table = _health_table()
    n_ok = int((table["verdict"] == "ok").sum()) if "verdict" in table.columns else 0
    return DataHealthResponse(table=Table.model_validate(frame_to_table(table)), n_ok=n_ok)
