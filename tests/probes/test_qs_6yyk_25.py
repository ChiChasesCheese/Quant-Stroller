"""Add a source_script column to ledger rows so the script<->verdict link no longer relies solely
on reverse lookup by exp_id/family literals (qs-6yyk.25, shrink epic qs-6yyk).

Status quo (audit R5/R6, executed): none of the 68 columns of ``research/ledger_snapshot.parquet``
records "which script produced this row" -- the reverse lookup relies entirely on grepping
``exp_id``/``family`` literals in ``research/**/*.py``, and the 33 scripts in this audit kept
their attribution only thanks to that fragile chain. ``quant.experiment.harness.run_experiment``
is the mandatory checkpoint of every backtest (see its module docstring) and is the right place
to record the calling script into the ledger row automatically -- without any caller writing it
by hand.

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
so **no** xfail marker -- its role is a permanent regression guard (if anyone later removes
``source_script`` from ledger_row, this goes red immediately).

The positive control pins two things: ``record`` itself is still importable/callable (the probe
measures the harness's write behaviour, not spelling); and the existing assertions of
``tests/experiment/test_ledger_integrity`` still hold as-is after adding the new column (a
schema-tolerant change must not quietly break the existing hard gate).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

_REPO = Path(__file__).resolve().parents[2]
_MIRROR = _REPO / "research" / "ledger_snapshot.parquet"


def _panel(n: int = 60, cols: int = 4, seed: int = 11) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0002, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _equal_weight(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def test_a_run_through_run_experiment_records_source_script(tmp_path: Path) -> None:
    """The produced ledger row must carry a source_script key -- the caller does not have to write a
    word.
    """
    from quant.experiment.harness import run_experiment

    run_experiment(
        _equal_weight,
        {"close": _panel()},
        family="qs_6yyk_25_probe",
        lookback=5,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id="probe_run",
        use_ledger_trials=False,
    )
    row = pd.read_parquet(tmp_path / "probe_run.parquet").iloc[0]
    assert "source_script" in row.index, (
        "the run_experiment ledger row has no source_script column -- the script<->verdict link "
        "can still only be reverse-looked-up via exp_id/family literals"
    )


def test_the_committed_mirror_carries_the_column() -> None:
    """The backfilled committed mirror (``research/ledger_snapshot.parquet``) must carry this
    column -- not only does the new code path write it, the 459 existing rows must also be
    readable (even if the value is None)."""
    if not _MIRROR.is_file():  # a checkout without the research zone
        return
    df = pd.read_parquet(_MIRROR)
    assert "source_script" in df.columns


def test_record_is_still_importable_and_callable_positive_control() -> None:
    """Positive control: the probe measures the harness's write behaviour, not a misspelled
    quant.experiment.ledger.
    """
    from quant.experiment.ledger import record

    assert callable(record)


def test_ledger_integrity_assertions_still_hold_on_the_mirror_positive_control() -> None:
    """Positive control: the new column is schema-tolerant -- the existing assertions of
    test_ledger_integrity (required columns / verdict values / finite sharpe / non-empty exp_id
    and family) still hold afterwards, and are not accidentally broken by the new column."""
    from tests.experiment.test_ledger_integrity import (
        test_ledger_exp_id_and_family_never_null,
        test_ledger_exp_id_unique,
        test_ledger_loads_without_error,
        test_ledger_required_columns_present,
        test_ledger_sharpe_is_finite,
        test_ledger_verdict_is_pass_or_reject,
    )

    if not _MIRROR.is_file():
        return
    test_ledger_loads_without_error()
    test_ledger_required_columns_present()
    test_ledger_verdict_is_pass_or_reject()
    test_ledger_sharpe_is_finite()
    test_ledger_exp_id_and_family_never_null()
    test_ledger_exp_id_unique()
