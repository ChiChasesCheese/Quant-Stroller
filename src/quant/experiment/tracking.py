"""TrackingSink:实验追踪 sidecar(MLflow / W&B)—— ADR-0004 只做派生投影。

ledger parquet = 写模型 SoT;MLflow / W&B 是**派生**投影,给人浏览/画图用,verdict
权威**绝不**迁到 tracker。接线:仅在 ``ledger.record`` **成功之后**调一次
(:func:`emit_tracking`);任何 sink 失败被吞并 log —— **dead sidecar 绝不阻断研究闸**。

默认 backend = ``null``(no-op)。``mlflow`` / ``wandb`` 需各自 optional extra
(主 env 不强制装),适配体懒导入,所以 import 本模块零成本。复杂度上限:一个
Protocol + Null + 至多两个薄适配(spec §3)。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from loguru import logger


@runtime_checkable
class TrackingSink(Protocol):
    """派生投影出口:把一行 ledger row(+可选 artifacts)投给 tracker。"""

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None: ...


class NullTrackingSink:
    """默认:什么都不做(判决权威仍是 ledger)。"""

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        return None


def _split_params_metrics(
    row: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, float]]:
    """把 ledger row 拆成 params(str/bool/None)与 metrics(数值),供 tracker 分栏。"""
    params: dict[str, Any] = {}
    metrics: dict[str, float] = {}
    for key, val in row.items():
        if isinstance(val, bool) or val is None or isinstance(val, str):
            params[key] = val
        elif isinstance(val, (int, float)):
            metrics[key] = float(val)
    return params, metrics


class MlflowTrackingSink:
    """薄适配:一次 run 一次 ``log_params`` + ``log_metrics``。``mlflow`` 懒导入(optional extra)。"""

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
    """薄适配:一次 run 一次 ``log``。``wandb`` 懒导入(optional extra)。"""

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
    """按 ``Settings.tracking_backend``(或显式 ``backend``)构造 sink。未知值退回 Null 并 warn。"""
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
    """把一行投给 tracker,fire once;吞掉并 log 任何失败(sidecar 不得阻断研究闸)。"""
    active = sink if sink is not None else tracking_sink()
    try:
        active.record_run(row, artifacts=artifacts)
    except Exception as exc:  # a dead sidecar must never break the gate
        logger.warning("tracking sink {} failed (ignored): {}", type(active).__name__, exc)
