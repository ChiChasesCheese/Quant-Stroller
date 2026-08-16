from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import SignalFn
from quant.data.quality import Severity
from quant.experiment.ledger import load_ledger
from quant.experiment.search import _plateau_gate, best, sweep


def _panel(n: int = 600, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _trending_panel(n: int = 600, cols: int = 6, seed: int = 7) -> pd.DataFrame:
    """Persistent cross-sectional drift spread + small noise: a strong, real momentum
    edge that should survive even the multiple-testing haircut."""
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    drift = np.linspace(-0.0015, 0.0015, cols)  # asset i drifts more than asset i-1
    rets = drift[None, :] + rng.normal(0.0, 0.005, (n, cols))
    return pd.DataFrame(
        100 * np.cumprod(1 + rets, axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def make_momentum(lookback: int, top: int) -> SignalFn:
    """Causal cross-sectional momentum: long the ``top`` names by trailing return."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(lookback, fill_method=None)
        sel = (r.rank(axis=1, ascending=False) <= top).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    return signal


def test_sweep_runs_grid_and_bakes_in_the_haircut(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A 4-combo grid runs 4 experiments, one row each, sorted by sharpe descending,
    # and — the whole point — every run is charged n_trials == grid size (4).
    bundle = {"close": _panel()}
    res = sweep(
        make_momentum,
        bundle,
        grid={"lookback": [20, 40], "top": [1, 2]},
        family="mom",
        lookback=40,
        holding=21,
        ledger_root=tmp_path,
    )

    assert len(res) == 4
    assert list(res["sharpe"]) == sorted(res["sharpe"], reverse=True)
    # the mechanical haircut: N == the size of the search, on every single run
    assert (res["n_trials"] == 4).all()
    # each row carries its own params + verdict + sharpe + the failing gate
    assert {"lookback", "top", "verdict", "sharpe", "n_trials", "failing_gate"} <= set(res.columns)
    assert set(zip(res["lookback"], res["top"], strict=True)) == {
        (20, 1),
        (20, 2),
        (40, 1),
        (40, 2),
    }

    # cross-check the honest haircut at the source of truth: the ledger parquet
    led = load_ledger(tmp_path)
    assert len(led) == 4
    assert (led["n_trials"] == 4).all()


def test_best_is_none_when_nothing_survives_the_haircut(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Pure noise -> every combo REJECTs under the deflated-Sharpe gate -> best() is None.
    bundle = {"close": _panel()}
    res = sweep(
        make_momentum,
        bundle,
        grid={"lookback": [20, 40], "top": [1, 2]},
        family="mom",
        lookback=40,
        holding=21,
        ledger_root=tmp_path,
    )
    assert (res["verdict"] == "REJECT").all()
    assert best(res) is None


def test_best_returns_top_row_only_if_it_passed() -> None:
    # best() is a pure function over the sweep frame's contract: the highest-Sharpe row
    # IF it survived, else None (no cherry-picking a passing combo from lower down).
    frame = pd.DataFrame(
        [
            {"lookback": 20, "sharpe": 2.0, "verdict": "PASS", "n_trials": 2, "failing_gate": ""},
            {
                "lookback": 40,
                "sharpe": 1.0,
                "verdict": "REJECT",
                "n_trials": 2,
                "failing_gate": "deflated_sharpe",
            },
        ]
    )
    top = best(frame)
    assert top is not None
    assert top["verdict"] == "PASS"
    assert top["sharpe"] == 2.0

    rejected = frame.copy()
    rejected.loc[0, "verdict"] = "REJECT"
    assert best(rejected) is None

    assert best(pd.DataFrame()) is None


def test_best_surfaces_the_survivor_on_a_strong_edge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A genuine persistent cross-sectional edge clears even the deflated bar -> best()
    # returns the PASS row, and the haircut is still the full grid size on every run.
    bundle = {"close": _trending_panel()}
    res = sweep(
        make_momentum,
        bundle,
        grid={"lookback": [40, 60], "top": [1]},
        family="strong",
        lookback=60,
        holding=21,
        ledger_root=tmp_path,
    )
    assert (res["n_trials"] == 2).all()
    winner = best(res)
    assert winner is not None
    assert winner["verdict"] == "PASS"


def test_plateau_gate_skips_all_nan_sharpe_grid() -> None:
    """Advisory diagnostic must never crash a sweep: all-NaN Sharpe → OK-skip, no idxmax."""
    frame = pd.DataFrame(
        [
            {"fast": 5, "slow": 20, "sharpe": float("nan"), "exp_id": "a"},
            {"fast": 10, "slow": 30, "sharpe": float("nan"), "exp_id": "b"},
        ]
    )
    gate = _plateau_gate(frame, grid={"fast": [5, 10], "slow": [20, 30]})
    assert gate.severity is Severity.OK
    assert np.isnan(gate.detail["plateau_ratio"])


def test_plateau_gate_warns_on_synthetic_spike_grid() -> None:
    frame = pd.DataFrame(
        [
            {"fast": 10, "slow": 30, "sharpe": 4.0, "exp_id": "spike"},
            {"fast": 10, "slow": 20, "sharpe": 0.2, "exp_id": "n"},
            {"fast": 10, "slow": 40, "sharpe": 0.1, "exp_id": "n"},
            {"fast": 5, "slow": 30, "sharpe": 0.0, "exp_id": "n"},
            {"fast": 15, "slow": 30, "sharpe": 0.3, "exp_id": "n"},
            {"fast": 5, "slow": 20, "sharpe": 0.1, "exp_id": "n"},
            {"fast": 5, "slow": 40, "sharpe": 0.0, "exp_id": "n"},
            {"fast": 15, "slow": 20, "sharpe": 0.2, "exp_id": "n"},
            {"fast": 15, "slow": 40, "sharpe": 0.1, "exp_id": "n"},
        ]
    )

    gate = _plateau_gate(frame, grid={"fast": [5, 10, 15], "slow": [20, 30, 40]})

    assert gate.severity is Severity.WARN
    assert gate.detail["plateau_ratio"] < 0.1
    assert gate.detail["neighbor_mean_sharpe"] == 0.125


def test_plateau_gate_ok_on_synthetic_plateau_grid() -> None:
    frame = pd.DataFrame(
        [
            {"fast": 10, "slow": 30, "sharpe": 4.0, "exp_id": "plateau"},
            {"fast": 10, "slow": 20, "sharpe": 3.6, "exp_id": "n"},
            {"fast": 10, "slow": 40, "sharpe": 3.7, "exp_id": "n"},
            {"fast": 5, "slow": 30, "sharpe": 3.8, "exp_id": "n"},
            {"fast": 15, "slow": 30, "sharpe": 3.5, "exp_id": "n"},
            {"fast": 5, "slow": 20, "sharpe": 3.9, "exp_id": "n"},
            {"fast": 5, "slow": 40, "sharpe": 3.6, "exp_id": "n"},
            {"fast": 15, "slow": 20, "sharpe": 3.7, "exp_id": "n"},
            {"fast": 15, "slow": 40, "sharpe": 3.8, "exp_id": "n"},
        ]
    )

    gate = _plateau_gate(frame, grid={"fast": [5, 10, 15], "slow": [20, 30, 40]})

    assert gate.severity is Severity.OK
    assert gate.detail["plateau_ratio"] > 0.9


def test_plateau_nan_carries_the_reason_it_was_skipped() -> None:
    # Reproduction: the qs-jms / qs-5cu sweeps reported plateau_ratio = NaN on EVERY row and
    # gate severity "ok", with nothing anywhere saying why — a diagnostic that failed silently
    # is indistinguishable from one that ran. The ratio is genuinely undefined here (dividing
    # a neighbor mean by a NEGATIVE best Sharpe flips its sign), so the fix is to say so.
    frame = pd.DataFrame(
        [
            {"anchor": 126, "frac": 0.2, "sharpe": -0.0978, "exp_id": "a"},
            {"anchor": 126, "frac": 0.1, "sharpe": -0.1261, "exp_id": "b"},
            {"anchor": 252, "frac": 0.2, "sharpe": -0.1379, "exp_id": "c"},
            {"anchor": 252, "frac": 0.1, "sharpe": -0.1498, "exp_id": "d"},
        ]
    )
    gate = _plateau_gate(frame, grid={"anchor": [126, 252], "frac": [0.1, 0.2]})
    assert gate.severity is Severity.OK  # still advisory-only, never a verdict
    assert np.isnan(gate.detail["plateau_ratio"])
    assert gate.detail["plateau_reason"] == "best_sharpe_not_positive"


@pytest.mark.parametrize(
    ("frame", "grid", "expected"),
    [
        (pd.DataFrame(), {"fast": [5, 10]}, "empty_grid"),
        (pd.DataFrame([{"sharpe": 1.0, "exp_id": "a"}]), {}, "no_parameter_axes"),
        (
            pd.DataFrame([{"fast": 5, "sharpe": float("nan"), "exp_id": "a"}]),
            {"fast": [5, 10]},
            "no_finite_sharpe",
        ),
        (
            pd.DataFrame([{"fast": 5, "sharpe": 2.0, "exp_id": "a"}]),
            {"fast": [5]},
            "no_neighbors",
        ),
    ],
    ids=["empty", "no_axes", "all_nan", "single_cell"],
)
def test_every_plateau_skip_path_names_itself(frame, grid, expected) -> None:  # type: ignore[no-untyped-def]
    # Each way the gate can decline must be distinguishable from "measured and fine".
    gate = _plateau_gate(frame, grid=grid)
    assert gate.severity is Severity.OK
    assert gate.detail["plateau_reason"] == expected


def test_measured_plateau_reason_is_ok() -> None:
    frame = pd.DataFrame(
        [
            {"fast": 10, "sharpe": 4.0, "exp_id": "best"},
            {"fast": 5, "sharpe": 3.8, "exp_id": "n"},
            {"fast": 15, "sharpe": 3.9, "exp_id": "n"},
        ]
    )
    gate = _plateau_gate(frame, grid={"fast": [5, 10, 15]})
    assert gate.detail["plateau_reason"] == "measured"
    assert not np.isnan(gate.detail["plateau_ratio"])


def test_sweep_and_pbo_returns_frame_and_pbo(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment.search import sweep_and_pbo

    frame, report = sweep_and_pbo(
        make_momentum,
        {"close": _trending_panel()},
        grid={"lookback": [20, 40, 60], "top": [1, 2]},
        family="mom_pbo",
        lookback=60,
        holding=21,
        ledger_root=tmp_path,
        n_splits=8,
    )
    assert len(frame) == 6 and "sharpe" in frame.columns  # same ranked frame as sweep
    assert set(report) >= {"pbo", "n_splits", "n_configs", "plateau_ratio", "gate_plateau"}
    assert report["n_configs"] == 6 and 0.0 <= report["pbo"] <= 1.0
    assert {"plateau_ratio", "gate_plateau"} <= set(frame.columns)
    assert (frame["gate_plateau"].isin({"ok", "warn"})).all()
    led = load_ledger(tmp_path)
    assert {"plateau_ratio", "gate_plateau"} <= set(led.columns)
    assert led["plateau_ratio"].notna().all()


def test_sweep_accepts_the_typed_ledger_root_run_experiment_itself_takes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A ``LedgerRoot`` must survive the whole sweep, including the plateau backfill.

    ``run_experiment`` has accepted ``LedgerRoot | Path | str`` since qs-ldg, so callers
    naturally hand a sweep the typed root. ``_record_plateau`` indexed it with ``/``
    directly and blew up with ``TypeError: unsupported operand type(s) for /: 'LedgerRoot'
    and 'str'`` — AFTER every experiment had run and every ledger row had been written.
    The cost was not a crash, it was silent-looking: hours of completed compute discarded
    at the last bookkeeping step, with the ranked frame and PBO report never returned.
    """
    from quant.experiment.ledger import LedgerRoot

    frame = sweep(
        make_momentum,
        {"close": _panel()},
        grid={"lookback": [20, 60], "top": [2]},
        family="typed_root",
        lookback=60,
        holding=5,
        ledger_root=LedgerRoot.scratch(tmp_path),
    )

    assert len(frame) == 2
    assert "plateau_ratio" in frame.columns
    # the backfill actually reached the rows rather than being skipped
    stored = load_ledger(LedgerRoot.scratch(tmp_path))
    assert "plateau_ratio" in stored.columns
