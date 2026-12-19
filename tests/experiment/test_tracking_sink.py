"""TrackingSink unit tests: Null default + settings routing + sidecar failures are swallowed.

Fully hermetic: no mlflow/wandb installed; real adapters are covered by a fake sink verifying the
error-swallowing semantics of ``emit_tracking``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from quant.config import settings
from quant.experiment.tracking import (
    NullTrackingSink,
    TrackingSink,
    _split_params_metrics,
    emit_tracking,
    tracking_sink,
)


def test_null_sink_is_noop_and_satisfies_protocol() -> None:
    sink = NullTrackingSink()
    assert isinstance(sink, TrackingSink)
    assert sink.record_run({"exp_id": "e1", "sharpe": 1.2}) is None


def test_default_backend_is_null() -> None:
    settings.cache_clear()
    assert settings().tracking_backend == "null"
    assert isinstance(tracking_sink(), NullTrackingSink)


def test_tracking_sink_unknown_backend_falls_back_to_null(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment import tracking as tracking_mod

    warned: list[str] = []

    def _capture(msg: str, *args: object, **kwargs: object) -> None:
        warned.append(msg)

    monkeypatch.setattr(tracking_mod.logger, "warning", _capture)
    sink = tracking_sink("bogus")
    assert isinstance(sink, NullTrackingSink)
    assert any("unknown tracking_backend" in w for w in warned)


def test_split_params_metrics() -> None:
    params, metrics = _split_params_metrics(
        {"exp_id": "e1", "family": "f", "blocked": True, "sharpe": 1.5, "n": 3, "empty": None}
    )
    assert params == {"exp_id": "e1", "family": "f", "blocked": True, "empty": None}
    assert metrics == {"sharpe": 1.5, "n": 3.0}
    # bool must not leak into metrics even though it is int-like
    assert "blocked" not in metrics


class _RecordingSink:
    def __init__(self) -> None:
        self.rows: list[Mapping[str, Any]] = []

    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        self.rows.append(row)


class _BrokenSink:
    def record_run(
        self, row: Mapping[str, Any], *, artifacts: Mapping[str, Path] | None = None
    ) -> None:
        raise RuntimeError("tracker down")


def test_emit_tracking_uses_injected_sink() -> None:
    sink = _RecordingSink()
    emit_tracking({"exp_id": "e1", "sharpe": 0.9}, sink=sink)
    assert len(sink.rows) == 1
    assert sink.rows[0]["exp_id"] == "e1"


def test_emit_tracking_swallows_sink_failure() -> None:
    # a dead sidecar must never propagate — the research gate keeps going
    emit_tracking({"exp_id": "e1"}, sink=_BrokenSink())
