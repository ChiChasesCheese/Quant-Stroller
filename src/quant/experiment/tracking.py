"""TrackingSink: experiment-tracking sidecar (MLflow / W&B) -- ADR-0004, derived projection only.

ledger parquet = the write-model SoT; MLflow / W&B are **derived** projections for humans to
browse/plot, and verdict authority is **never** moved to a tracker. Wiring: called exactly once
only **after** ``ledger.record`` **succeeds** (:func:`emit_tracking`); any sink failure is
swallowed and logged -- **a dead sidecar never blocks the research gate**.

Default backend = ``null`` (no-op). ``mlflow`` / ``wandb`` each need their own optional extra
(not forced into the main env); the adapters import lazily, so importing this module costs
nothing. Complexity cap: one Protocol + Null + at most two thin adapters (spec §3).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from loguru import logger


@runtime_checkable
class TrackingSink(Protocol):
    """Derived-projection outlet: hand one ledger row (+ optional artifacts) to the tracker."""

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None: ...


class NullTrackingSink:
    """Default: do nothing (verdict authority remains the ledger)."""

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        return None


def _split_params_metrics(
    row: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, float]]:
    """Split a ledger row into params (str/bool/None) and metrics (numeric), so the tracker can lay them out in columns."""
    params: dict[str, Any] = {}
    metrics: dict[str, float] = {}
    for key, val in row.items():
        if isinstance(val, bool) or val is None or isinstance(val, str):
            params[key] = val
        elif isinstance(val, (int, float)):
            metrics[key] = float(val)
    return params, metrics


class MlflowTrackingSink:
    """Thin adapter: one ``log_params`` + ``log_metrics`` per run. ``mlflow`` is lazily imported (optional extra)."""

    def __init__(self, *, experiment: str = "quant", tracking_uri: str | None = None) -> None:
        self._experiment = experiment
        self._tracking_uri = tracking_uri

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        import mlflow  # optional extra, lazy-imported (not in the main env)

        if self._tracking_uri:
            mlflow.set_tracking_uri(self._tracking_uri)
        mlflow.set_experiment(self._experiment)
        run_name = str(row.get("exp_id", "")) or None
        params, metrics = _split_params_metrics(row)
        with mlflow.start_run(run_name=run_name):
            if params:
                mlflow.log_params(params)
            if metrics:
                mlflow.log_metrics(metrics)
            for path in (artifacts or {}).values():
                mlflow.log_artifact(str(path))


class WandbTrackingSink:
    """Thin adapter: one ``log`` per run. ``wandb`` is lazily imported (optional extra)."""

    def __init__(self, *, project: str = "quant") -> None:
        self._project = project

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        import wandb  # optional extra, lazy-imported (not in the main env)

        params, metrics = _split_params_metrics(row)
        run = wandb.init(
            project=self._project, name=str(row.get("exp_id", "")) or None, reinit=True
        )
        try:
            run.log({**params, **metrics})
            for path in (artifacts or {}).values():
                run.save(str(path))
        finally:
            run.finish()


def tracking_sink(backend: str | None = None) -> TrackingSink:
    """Build the sink from ``Settings.tracking_backend`` (or an explicit ``backend``). An unknown value falls back to Null and warns."""
    from quant.config import settings

    name = (backend or settings().tracking_backend or "null").lower()
    if name == "mlflow":
        return MlflowTrackingSink()
    if name == "wandb":
        return WandbTrackingSink()
    if name not in {"null", "", "none", "off"}:
        logger.warning(
            "unknown tracking_backend={!r}; falling back to NullTrackingSink "
            "(known: null|mlflow|wandb)",
            name,
        )
    return NullTrackingSink()


def emit_tracking(
    row: Mapping[str, Any],
    *,
    artifacts: Mapping[str, Path] | None = None,
    sink: TrackingSink | None = None,
) -> None:
    """Hand one row to the tracker, fire once; swallow and log any failure (the sidecar must not block the research gate)."""
    active = sink if sink is not None else tracking_sink()
    try:
        active.record_run(row, artifacts=artifacts)
    except Exception as exc:  # a dead sidecar must never break the gate
        logger.warning("tracking sink {} failed (ignored): {}", type(active).__name__, exc)
