"""Report endpoints — call the reporting module, serialize, return the typed schema."""

from __future__ import annotations

from typing import Literal, cast

import pandas as pd
from fastapi import APIRouter

from quant.reports import factor_lab
from quant.web.deps import get_baseline
from quant.web.schemas import (
    Deployability,
    FactorLabResponse,
    FactorSummary,
    Heatmap,
    SeriesFrame,
    Transient,
)
from quant.web.serialize import frame_to_series, matrix_to_heatmap

router = APIRouter()


def build_factor_lab_response(lab: dict[str, object]) -> FactorLabResponse:
    """Map the ``factor_lab`` dict onto the wire schema."""
    summary = cast("dict[str, object]", lab["summary"])
    dep = cast("dict[str, object]", lab["deployability"])
    tf = cast("dict[str, object] | None", lab["transient"])

    share = summary["factor_share"]
    factor_share = (
        None if share is None or pd.isna(cast("float", share)) else float(cast("float", share))
    )

    return FactorLabResponse(
        n_names=int(cast("int", lab["n_names"])),
        start=pd.Timestamp(cast("pd.Timestamp", lab["start"])).date().isoformat(),
        end=pd.Timestamp(cast("pd.Timestamp", lab["end"])).date().isoformat(),
        factor_names=[str(x) for x in cast("list[object]", lab["factor_names"])],
        summary=FactorSummary(
            total=float(cast("float", summary["total"])),
            factor=float(cast("float", summary["factor"])),
            specific=float(cast("float", summary["specific"])),
            factor_share=factor_share,
        ),
        deployability=Deployability(
            annual_turnover=float(cast("float", dep["annual_turnover"])),
            capacity_usd=(
                float(cast("float", dep["capacity_usd"])) if "capacity_usd" in dep else None
            ),
        ),
        decay_gate=str(lab["decay_gate"]),
        attribution_cum=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["attribution_cum"]))
        ),
        attribution_cum_raw=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["attribution_cum_raw"]))
        ),
        by_factor=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["by_factor"]))
        ),
        by_factor_raw=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["by_factor_raw"]))
        ),
        factor_cov=Heatmap.model_validate(
            matrix_to_heatmap(cast("pd.DataFrame", lab["factor_cov"]))
        ),
        factor_corr=Heatmap.model_validate(
            matrix_to_heatmap(cast("pd.DataFrame", lab["factor_corr"]))
        ),
        transient=(
            None
            if tf is None
            else Transient(
                name=str(tf["name"]),
                oos_explained=float(cast("float", tf["oos_explained"])),
                baseline=float(cast("float", tf["baseline"])),
            )
        ),
    )


@router.get("/factor-lab", response_model=FactorLabResponse)
def factor_lab_report(fit: Literal["ols", "gls"] = "ols", lookback: int = 252) -> FactorLabResponse:
    """F1/F3/F4/F5 on the committed US-stock baseline (offline)."""
    panels = get_baseline()
    lab = factor_lab(panels["close"], volume=panels.get("volume"), fit=fit, lookback=lookback)
    return build_factor_lab_response(lab)
