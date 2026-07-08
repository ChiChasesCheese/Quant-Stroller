"""Ensemble+optimizer endpoint — F2 signal blend + the constrained neutral target book.

Reads the committed US-stock baseline (offline, no network)."""

from __future__ import annotations

from typing import cast

import pandas as pd
from fastapi import APIRouter

from quant.reports import ensemble_lab
from quant.web.deps import get_baseline
from quant.web.schemas import BarData, EnsembleResponse, SeriesFrame
from quant.web.serialize import frame_to_series, series_to_bar

router = APIRouter()

_TOP_N = 15


@router.get("/ensemble", response_model=EnsembleResponse)
def ensemble_report(lookback: int = 252, window: int = 252) -> EnsembleResponse:
    """Blend the momentum+reversal signals and the optimizer's latest neutral target."""
    panels = get_baseline()
    lab = ensemble_lab(
        panels["close"], volume=panels.get("volume"), lookback=lookback, window=window
    )

    tw = cast("pd.Series", lab["target_weights"]).dropna()
    target_top = tw.reindex(tw.abs().sort_values(ascending=False).head(_TOP_N).index)

    return EnsembleResponse(
        equity=SeriesFrame.model_validate(frame_to_series(cast("pd.DataFrame", lab["equity"]))),
        blend_weights=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["blend_weights"]))
        ),
        target_top=BarData.model_validate(series_to_bar(target_top)),
        sum_w=float(tw.sum()),
        gross=float(tw.abs().sum()),
    )
