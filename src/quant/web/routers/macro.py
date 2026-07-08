"""Macro report endpoint — catalog choices + the selected-series panel + term spread.

Reads the committed git-friendly ``MacroStore`` baseline (offline, no network)."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter

from quant.data.macro.store import MacroStore
from quant.web.schemas import MacroResponse, SeriesFrame
from quant.web.serialize import frame_to_series

router = APIRouter()

# The catalog choices offered to the multiselect (mirrors the committed market_data/macro ids).
_CHOICES = ["VIX", "UST10Y", "UST3M", "DXY", "HYG", "LQD", "SPX"]

_EMPTY_FRAME = SeriesFrame(index=[], series={})


@router.get("/macro", response_model=MacroResponse)
def macro_report(series: str = "VIX,UST10Y,UST3M") -> MacroResponse:
    """Pivot the requested macro series into a chart-ready panel (+ term spread)."""
    picked = [s for s in series.split(",") if s]
    # No explicit root: MacroStore's default is PROJECT_ROOT-anchored (CWD-safe; a
    # relative root would mkdir a stray empty dir when launched outside the repo root).
    long = MacroStore().read(picked)
    panel = (
        long.pivot(index="date", columns="series_id", values="value").sort_index()
        if not long.empty
        else pd.DataFrame()
    )

    term_spread = None
    if {"UST10Y", "UST3M"} <= set(panel.columns):
        ts = (panel["UST10Y"] - panel["UST3M"]).rename("term_spread").to_frame()
        term_spread = SeriesFrame.model_validate(frame_to_series(ts))

    return MacroResponse(
        available=_CHOICES,
        panel=SeriesFrame.model_validate(frame_to_series(panel))
        if not panel.empty
        else _EMPTY_FRAME,
        term_spread=term_spread,
    )
