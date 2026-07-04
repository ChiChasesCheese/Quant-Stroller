"""Cumulative DSR: ledger-driven n_trials (the multiple-testing memory across rounds).

Contract under test:
- ledger.family_trials returns the honest cumulative trial count for a family:
  max(row count, max recorded n_trials) — correct under BOTH recording patterns
  (a sweep recording every row, or only the best row carrying the grid size) —
  plus the realized Sharpe std once the family has enough history (>= 5 rows).
- deflated_sharpe_gate accepts trials_sr_std and never gets LOOSER than the
  analytic null (max(analytic, realized) guard).
- run_experiment charges n_trials = max(passed, ledger cumulative + 1): the second
  identical run of a family is judged against a larger N than the first.
- scoreboard exposes the cumulative count as cum_trials.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment import ledger
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment


def _record(root: Path, exp_id: str, family: str, sharpe: float, n_trials: int) -> None:
    ledger.record(
        {
            "exp_id": exp_id,
            "family": family,
            "verdict": "REJECT",
            "sharpe": sharpe,
            "lookback": 20,
            "holding": 21,
            "n_trials": n_trials,
        },
        root=root,
    )


def test_family_trials_empty(tmp_path: Path) -> None:
    ft = ledger.family_trials(tmp_path, "nope")
    assert ft.count == 0
    assert ft.sr_std is None
    assert ft.charge(4) == 4  # fresh family: only the declared sweep size


def test_family_trials_row_count_pattern(tmp_path: Path) -> None:
    # sweep recorded every row with its grid size: rows=3, max n_trials=3 -> 3
    for i in range(3):
        _record(tmp_path, f"e{i}", "fam", 0.1 * i, 3)
    ft = ledger.family_trials(tmp_path, "fam")
    assert ft.count == 3
    assert ft.sr_std is None  # < 5 rows: not enough history for a realized spread
    assert ft.charge(1) == 4  # a new single run is one more trial than the 3 recorded


def test_family_trials_best_row_pattern(tmp_path: Path) -> None:
    # only the best row was recorded, carrying the full grid size
    _record(tmp_path, "e0", "fam", 0.9, 150)
    ft = ledger.family_trials(tmp_path, "fam")
    assert ft.count == 150
    # in-sweep peers declaring the same grid stay flat at the grid size (no creep)
    assert ft.charge(150) == 150


def test_family_trials_sr_std_after_five_rows(tmp_path: Path) -> None:
    for i in range(5):
        _record(tmp_path, f"e{i}", "fam", 0.2 * i, 1)
    ft = ledger.family_trials(tmp_path, "fam")
    assert ft.count == 5
    assert ft.sr_std is not None and ft.sr_std > 0
    # other families don't leak in
    _record(tmp_path, "x0", "other", 5.0, 999)
    assert ledger.family_trials(tmp_path, "fam").count == 5


def _returns(seed: int = 0, n: int = 2000, mu: float = 0.0008) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mu, 0.01, n))


def test_dsr_gate_realized_std_never_loosens() -> None:
    r = _returns()
    base = deflated_sharpe_gate(r, 10)
    # a tiny realized spread must NOT lower the benchmark below the analytic null
    tiny = deflated_sharpe_gate(r, 10, trials_sr_std=1e-6)
    assert tiny.detail["benchmark_sr"] >= base.detail["benchmark_sr"] - 1e-12
    # a wide realized spread raises the bar (lower prob)
    wide = deflated_sharpe_gate(r, 10, trials_sr_std=1.0)
    assert wide.detail["benchmark_sr"] > base.detail["benchmark_sr"]
    assert wide.detail["prob"] < base.detail["prob"]


def _bundle(n: int = 600, k: int = 5, seed: int = 1) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, (n, k)), axis=0)),
        index=idx,
        columns=[f"S{i}" for i in range(k)],
    )
    return {"close": close}


def _signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = b["close"]
    mom = c.pct_change(20, fill_method=None)
    w = mom.rank(axis=1, pct=True).sub(0.5).fillna(0.0)
    return w.div(w.abs().sum(axis=1), axis=0).fillna(0.0)


def test_run_experiment_accumulates_family_trials(tmp_path: Path) -> None:
    bundle = _bundle()
    first = run_experiment(
        _signal, bundle, family="cumfam", lookback=20, holding=5, n_trials=1, ledger_root=tmp_path
    )
    second = run_experiment(
        _signal, bundle, family="cumfam", lookback=20, holding=5, n_trials=1, ledger_root=tmp_path
    )
    led = ledger.load_ledger(tmp_path)
    charged = dict(zip(led["exp_id"], led["n_trials"], strict=True))
    assert charged[first.exp_id] == 1  # fresh family: only the passed value
    assert charged[second.exp_id] == 2  # remembers the first run
    # an explicit larger sweep size still wins over the cumulative count
    third = run_experiment(
        _signal, bundle, family="cumfam", lookback=20, holding=5, n_trials=50, ledger_root=tmp_path
    )
    led = ledger.load_ledger(tmp_path)
    assert int(led.set_index("exp_id").loc[third.exp_id, "n_trials"]) == 50


def test_scoreboard_has_cum_trials(tmp_path: Path) -> None:
    for i in range(3):
        _record(tmp_path, f"e{i}", "famA", 0.1 * i, 3)
    _record(tmp_path, "b0", "famB", 0.5, 40)
    sb = ledger.scoreboard(ledger.load_ledger(tmp_path))
    by_family = sb.set_index("family")
    assert int(by_family.loc["famA", "cum_trials"]) == 3
    assert int(by_family.loc["famB", "cum_trials"]) == 40
