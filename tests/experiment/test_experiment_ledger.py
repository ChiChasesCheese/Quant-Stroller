from __future__ import annotations

from quant.data.quality import Severity
from quant.experiment.gates import crowding_warn
from quant.experiment.ledger import load_ledger, record


def test_records_accumulate_without_collision(tmp_path) -> None:  # type: ignore[no-untyped-def]
    record({"exp_id": "a", "family": "bab", "sharpe": 0.4}, root=tmp_path)
    record({"exp_id": "b", "family": "bab", "sharpe": 0.9}, root=tmp_path)
    df = load_ledger(tmp_path)
    assert len(df) == 2
    assert set(df["exp_id"]) == {"a", "b"}


def test_load_empty_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert load_ledger(tmp_path).empty


def test_crowding_warn_triggers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for i in range(6):
        record({"exp_id": f"e{i}", "family": "pairs", "sharpe": 0.1}, root=tmp_path)
    assert crowding_warn("pairs", root=tmp_path, threshold=5).severity is Severity.WARN
    assert crowding_warn("fresh", root=tmp_path, threshold=5).severity is Severity.OK
