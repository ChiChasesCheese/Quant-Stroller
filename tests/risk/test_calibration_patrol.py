"""Calibration patrol — predicted↔realized deviation alerts + notify sink (qs-1yp.8).

Hermetic: synthetic tables / tiny panels; zero network. Mirrors DecayMonitor test shape.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.notify import Level
from quant.risk.calibration_patrol import (
    BookCalibrationInput,
    CalibrationMonitor,
    CalibrationReport,
    CalibrationSink,
    DefaultCalibrationMonitor,
    NotifyCalibrationSink,
    NullCalibrationSink,
    calibration_notification,
    evaluate_from_table,
    file_calibration_sink,
)


def _table(ratios: list[float]) -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=len(ratios), name="date")
    return pd.DataFrame(
        {
            "predicted_vol": [0.01] * len(ratios),
            "realized_vol": [0.01 * r for r in ratios],
            "ratio": ratios,
            "n_realized": [21] * len(ratios),
        },
        index=idx,
    )


def test_well_calibrated_table_is_ok() -> None:
    rep = evaluate_from_table("bk1", _table([1.0, 0.95, 1.05, 1.1]))
    assert isinstance(rep, CalibrationReport)
    assert rep.verdict == "ok"
    assert rep.blocked_by == ()
    assert rep.next_action == "OK — continue track"
    assert 0.9 < float(rep.median_ratio) < 1.2
    assert rep.frac_outside_band == 0.0


def test_median_outside_band_fails() -> None:
    # Persistent understatement: realized >> predicted
    rep = evaluate_from_table("bk2", _table([1.8, 2.0, 1.9, 2.1]), band=(0.7, 1.3))
    assert rep.verdict == "fail"
    assert "median_ratio" in rep.blocked_by
    assert "understates" in rep.who_loses.lower() or "understate" in rep.who_loses.lower()
    assert "FactorModel" in rep.next_action or "transient" in rep.next_action.lower()


def test_high_frac_outside_band_fails() -> None:
    # Median near 1 but half the points wildly outside → fail on frac
    ratios = [1.0, 1.0, 2.5, 0.3, 1.0, 2.4]
    rep = evaluate_from_table("bk3", _table(ratios), band=(0.7, 1.3), fail_frac=0.4)
    assert rep.verdict == "fail"
    assert "frac_outside_band" in rep.blocked_by


def test_sparse_outside_band_warns() -> None:
    ratios = [1.0, 1.0, 1.0, 1.5]  # 1/4 outside, median still ~1
    rep = evaluate_from_table("bk4", _table(ratios), band=(0.7, 1.3), fail_frac=0.5)
    assert rep.verdict == "warn"
    assert "outside_band" in rep.blocked_by
    assert "monitor" in rep.next_action.lower()


def test_empty_table_warns_insufficient_history() -> None:
    empty = pd.DataFrame(columns=["predicted_vol", "realized_vol", "ratio", "n_realized"])
    rep = evaluate_from_table("bk5", empty)
    assert rep.verdict == "warn"
    assert rep.blocked_by == ("insufficient_history",)
    assert rep.n_periods == 0


def test_calibration_notification_maps_verdict_level() -> None:
    fail = evaluate_from_table("bk", _table([2.0, 2.1, 1.9]))
    note = calibration_notification(fail)
    assert note.kind == "calibration"
    assert note.level is Level.ERROR
    assert note.data["book_id"] == "bk"
    assert note.data["verdict"] == "fail"
    assert "median_ratio" in note.data


def test_file_calibration_sink_writes_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "calibration_alerts.jsonl"
    sink = file_calibration_sink(path)
    assert isinstance(sink, (NotifyCalibrationSink, CalibrationSink))
    rep = evaluate_from_table("bk9", _table([2.0, 2.2]))
    sink.emit(rep)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["kind"] == "calibration"
    assert rows[0]["data"]["book_id"] == "bk9"
    assert rows[0]["data"]["verdict"] == "fail"


def test_null_sink_is_noop() -> None:
    NullCalibrationSink().emit(evaluate_from_table("bk", _table([1.0])))


def test_default_monitor_protocol_on_tiny_panel() -> None:
    """End-to-end: DefaultCalibrationMonitor runs predicted_vs_realized on a tiny panel."""
    rng = np.random.default_rng(0)
    n_days, n_names = 80, 4
    dates = pd.bdate_range("2020-01-01", periods=n_days, name="date")
    names = [f"N{i}" for i in range(n_names)]
    returns = pd.DataFrame(
        rng.normal(scale=0.01, size=(n_days, n_names)), index=dates, columns=names
    )
    exposures = {
        "mkt": pd.DataFrame(rng.normal(size=(n_days, n_names)), index=dates, columns=names)
    }
    weights = pd.DataFrame(1.0 / n_names, index=dates, columns=names)

    mon: CalibrationMonitor = DefaultCalibrationMonitor()
    rep = mon.evaluate(
        book_id="tiny",
        returns=returns,
        exposures=exposures,
        weights=weights,
        window=5,
        min_train=30,
    )
    assert rep.book_id == "tiny"
    assert rep.verdict in {"ok", "warn", "fail"}
    assert rep.n_periods >= 1
    assert "summary" in rep.detail


def test_book_calibration_input_fields() -> None:
    inp = BookCalibrationInput(
        book_id="b",
        returns=pd.DataFrame(),
        exposures={},
        weights=pd.DataFrame(),
        family="xs_mom",
    )
    assert inp.family == "xs_mom"
    assert inp.book_id == "b"
