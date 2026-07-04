from __future__ import annotations

import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import crowding_warn
from quant.experiment.ledger import (
    cumulative_trials,
    family_sharpe_std,
    load_ledger,
    record,
)


def test_records_accumulate_without_collision(tmp_path) -> None:  # type: ignore[no-untyped-def]
    record({"exp_id": "a", "family": "bab", "sharpe": 0.4}, root=tmp_path)
    record({"exp_id": "b", "family": "bab", "sharpe": 0.9}, root=tmp_path)
    df = load_ledger(tmp_path)
    assert len(df) == 2
    assert set(df["exp_id"]) == {"a", "b"}


def test_load_empty_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert load_ledger(tmp_path).empty


def test_cumulative_trials_grows_with_each_recorded_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # each ledger row is one trial: the family's cumulative N grows monotonically with runs,
    # and other families' rows never count toward it.
    assert cumulative_trials("mom", root=tmp_path) == 0
    record({"exp_id": "a", "family": "mom", "sharpe": 0.4, "n_trials": 1}, root=tmp_path)
    assert cumulative_trials("mom", root=tmp_path) == 1
    record({"exp_id": "b", "family": "mom", "sharpe": 0.9, "n_trials": 1}, root=tmp_path)
    record({"exp_id": "c", "family": "other", "sharpe": 0.1, "n_trials": 1}, root=tmp_path)
    assert cumulative_trials("mom", root=tmp_path) == 2


def test_cumulative_trials_honours_a_larger_recorded_charge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # a run charged n_trials=50 up front (e.g. an aborted sweep, or trials tried off-ledger)
    # left only one row — the cumulative N must keep the 50, not shrink back to the row count.
    record({"exp_id": "a", "family": "mom", "sharpe": 0.4, "n_trials": 50}, root=tmp_path)
    assert cumulative_trials("mom", root=tmp_path) == 50
    # and a legacy row missing n_trials entirely still counts as one trial
    record({"exp_id": "b", "family": "mom", "sharpe": 0.2}, root=tmp_path)
    assert cumulative_trials("mom", root=tmp_path) == 50  # max(rows=2, recorded=50)


def test_cumulative_trials_excludes_the_current_sweep(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # a sweep already charges its full grid size to every combo; the rows it records as it
    # goes must not inflate later combos of the SAME sweep — so its own sweep_id is excluded,
    # while rows from earlier rounds (other sweep ids, or none) still count.
    record({"exp_id": "old", "family": "mom", "sharpe": 0.3, "n_trials": 1}, root=tmp_path)
    record(
        {"exp_id": "s0", "family": "mom", "sharpe": 0.5, "n_trials": 5, "sweep_id": "sw1"},
        root=tmp_path,
    )
    record(
        {"exp_id": "s1", "family": "mom", "sharpe": 0.6, "n_trials": 5, "sweep_id": "sw1"},
        root=tmp_path,
    )
    # mid-sweep sw1: only the pre-sweep row counts as prior
    assert cumulative_trials("mom", root=tmp_path, exclude_sweep="sw1") == 1
    # after the sweep, a fresh round sees everything: max(3 rows, recorded 5) = 5
    assert cumulative_trials("mom", root=tmp_path) == 5


def test_family_sharpe_std_needs_a_minimum_of_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # the measured Sharpe dispersion is only trustworthy with enough history: below
    # min_runs it is None (callers fall back to the null approximation).
    sharpes = [0.1, 0.5, -0.2, 0.9, 0.3]
    for i, s in enumerate(sharpes[:4]):
        record({"exp_id": f"e{i}", "family": "mom", "sharpe": s, "n_trials": 1}, root=tmp_path)
    assert family_sharpe_std("mom", root=tmp_path, min_runs=5) is None
    record({"exp_id": "e4", "family": "mom", "sharpe": sharpes[4], "n_trials": 1}, root=tmp_path)
    measured = family_sharpe_std("mom", root=tmp_path, min_runs=5)
    assert measured is not None
    assert measured == pytest.approx(pd.Series(sharpes).std(ddof=1))
    # a family with no history at all is None too
    assert family_sharpe_std("fresh", root=tmp_path) is None


def test_family_sharpe_std_degenerate_history_is_none(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # identical recorded Sharpes give a zero std — useless as a max-Sharpe dispersion
    # (it would zero the DSR benchmark), so the measured estimate is refused.
    for i in range(6):
        record({"exp_id": f"e{i}", "family": "flat", "sharpe": 0.4, "n_trials": 1}, root=tmp_path)
    assert family_sharpe_std("flat", root=tmp_path, min_runs=5) is None


def test_crowding_warn_triggers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for i in range(6):
        record({"exp_id": f"e{i}", "family": "pairs", "sharpe": 0.1}, root=tmp_path)
    assert crowding_warn("pairs", root=tmp_path, threshold=5).severity is Severity.WARN
    assert crowding_warn("fresh", root=tmp_path, threshold=5).severity is Severity.OK
