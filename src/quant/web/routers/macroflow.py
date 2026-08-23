"""macroflow endpoints — the global liquidity monitor panel + the published model snapshot.

Both read committed artifacts (``market_data/macro`` CSVs, ``research/macroflow/latest.json``),
so the page renders offline and a checkout that never trained still gets a 200.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from quant.config import PROJECT_ROOT
from quant.web.schemas import MacroflowLatest, MacroflowPanel, MacroflowState, SeriesFrame
from quant.web.serialize import frame_to_series

router = APIRouter()

SNAPSHOT = PROJECT_ROOT / "research" / "macroflow" / "latest.json"
CORR_SNAPSHOT = PROJECT_ROOT / "research" / "macroflow" / "corr.json"

DEFAULT_FEATURES = "netliq_chg_63,gm2_chg_252,credit_z,move_z,dxy_chg_21,stable_chg_90"
_EMPTY_FRAME = SeriesFrame(index=[], series={})


@router.get("/macroflow/panel", response_model=MacroflowPanel)
def macroflow_panel(features: str = DEFAULT_FEATURES) -> MacroflowPanel:
    """Chart-ready frame for the requested liquidity features (grouped catalog in ``groups``)."""
    from quant.macroflow.features import FEATURE_GROUPS, FEATURE_IDS, build_features, load_levels
    from quant.macroflow.targets import TARGET_IDS

    picked = [f for f in features.split(",") if f]
    known = {c for cols in FEATURE_GROUPS.values() for c in cols}
    picked = [f for f in picked if f in known]
    if not picked:
        return MacroflowPanel(groups=FEATURE_GROUPS, panel=_EMPTY_FRAME)
    levels = load_levels(sorted(set(FEATURE_IDS) | set(TARGET_IDS)))
    frame = build_features(levels)[picked].dropna(how="all")
    return MacroflowPanel(
        groups=FEATURE_GROUPS,
        panel=SeriesFrame.model_validate(frame_to_series(frame))
        if not frame.empty
        else _EMPTY_FRAME,
    )


@router.get("/macroflow/state", response_model=MacroflowState)
def macroflow_state() -> MacroflowState:
    """Where money is right now: gauge levels + trailing percentile + realized flow legs.

    Reads the committed macro store only. Nothing here forecasts — the predictive arm is
    REJECT (research/macroflow/README.md), and this endpoint is the part that survives it.
    """
    from quant.macroflow.features import FEATURE_IDS, load_levels
    from quant.macroflow.state import flow_state, realized_flows
    from quant.macroflow.targets import TARGET_IDS

    levels = load_levels(sorted(set(FEATURE_IDS) | set(TARGET_IDS)))
    if levels.empty:
        return MacroflowState(asof="", gauges={}, realized=[])
    st = flow_state(levels)
    return MacroflowState(
        asof=st.asof,
        gauges={k: {kk: _clean(vv) for kk, vv in v.items()} for k, v in st.gauges.items()},
        realized=[{k: _clean(v) for k, v in row.items()} for row in realized_flows(levels)],
    )


@router.get("/macroflow/latest", response_model=MacroflowLatest)
def macroflow_latest() -> MacroflowLatest:
    """The published rolling-OOS snapshot (run id, metric matrix, latest features/predictions)."""
    if not SNAPSHOT.exists():
        return MacroflowLatest(
            run_id=None,
            generated_at=None,
            latest_date=None,
            sample={},
            n_trials=0,
            models=[],
            metrics=[],
            yearly_ic={},
            importance={},
            latest_features={},
            latest_predictions={},
            target_names={},
            corr=None,
        )
    raw: dict[str, Any] = json.loads(SNAPSHOT.read_text())
    cfg = raw.get("config", {})
    corr = json.loads(CORR_SNAPSHOT.read_text()) if CORR_SNAPSHOT.exists() else None
    return MacroflowLatest(
        run_id=raw.get("run_id"),
        generated_at=raw.get("generated_at"),
        latest_date=raw.get("latest_date"),
        sample=raw.get("sample", {}),
        n_trials=int(cfg.get("n_trials", 0)),
        models=list(cfg.get("models", [])),
        metrics=[{k: _clean(v) for k, v in row.items()} for row in raw.get("metrics", [])],
        yearly_ic=raw.get("yearly_ic", {}),
        importance=raw.get("importance", {}),
        latest_features={k: _clean(v) for k, v in raw.get("latest_features", {}).items()},
        latest_predictions={k: _clean(v) for k, v in raw.get("latest_predictions", {}).items()},
        target_names=raw.get("target_names", {}),
        corr=corr,
    )


def _clean(v: Any) -> Any:
    """NaN/inf are not JSON — the snapshot may hold them for a metric with too little history."""
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def snapshot_path() -> Path:
    return SNAPSHOT
