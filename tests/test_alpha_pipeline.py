"""alpha_pipeline orchestrator — the adaptive-cadence logic.

The loop polls fast while the archive is still landing data (ledger growing each pass)
and backs off exponentially once caught up, so it neither hammers idle nor lags behind
fresh data. Pure function, loaded via importlib (scripts/ is not a package).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "alpha_pipeline", Path(__file__).resolve().parent.parent / "scripts" / "alpha_pipeline.py"
)
assert _SPEC and _SPEC.loader
pipeline = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(pipeline)


def test_interval_stays_short_while_ledger_grows() -> None:
    assert pipeline.next_interval(grew=True, current=7200, short=1200, long_=7200) == 1200


def test_interval_backs_off_exponentially_when_idle() -> None:
    assert pipeline.next_interval(grew=False, current=1200, short=1200, long_=7200) == 2400
    assert pipeline.next_interval(grew=False, current=2400, short=1200, long_=7200) == 4800


def test_backoff_is_capped_at_long() -> None:
    assert pipeline.next_interval(grew=False, current=6000, short=1200, long_=7200) == 7200


def test_ledger_count_missing_dir_is_zero(tmp_path: Path) -> None:
    assert pipeline._ledger_count(tmp_path / "nope") == 0
    (tmp_path / "a.parquet").write_bytes(b"")
    (tmp_path / "b.parquet").write_bytes(b"")
    assert pipeline._ledger_count(tmp_path) == 2
