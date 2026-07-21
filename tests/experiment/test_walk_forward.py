"""Rolling re-estimate walk-forward (qs-rp0): purged-window param refit + drift curve.

Acceptance (scout / beads): on synthetic parameter-drift data, one-shot fit can PASS
while rolling re-estimation exposes OOS decay — and emits a param_drift series.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import SignalFn
from quant.experiment.harness import run_experiment


def make_window_signal(window: int) -> SignalFn:
    """Long asset 0 iff its trailing ``window`` return is positive (else flat)."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        edge = (close["S0"].pct_change(window, fill_method=None) > 0).astype(float)
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        w["S0"] = edge
        return w

    return signal


def _drifting_panel(
    n: int = 1200,
    seed: int = 0,
    *,
    split: float = 0.58,
    a_early: float = 0.012,
    a_late: float = 0.0025,
    noise: float = 0.009,
) -> pd.DataFrame:
    """Regime panel: early sample pays short-window longs; late pays long-window weakly.

    Expanding-window IS therefore locks onto ``window=10`` early (once-fit stays there and
    can still PASS on the strong early OOS), while later folds eventually prefer longer
    windows — param drift — and the weaker late edge makes stitched OOS decay.
    """
    idx = pd.date_range("2014-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    prices = np.full(n, 100.0)
    for t in range(1, n):
        r = float(rng.normal(0.0, noise))
        s10 = 1.0 if (t > 10 and prices[t - 1] / prices[t - 1 - 10] - 1.0 > 0) else 0.0
        s40 = 1.0 if (t > 40 and prices[t - 1] / prices[t - 1 - 40] - 1.0 > 0) else 0.0
        s60 = 1.0 if (t > 60 and prices[t - 1] / prices[t - 1 - 60] - 1.0 > 0) else 0.0
        frac = t / n
        if frac < split:
            if s10 > 0:
                r += a_early
        elif s60 > 0:
            r += a_late
        elif s40 > 0:
            r += a_late * 0.5
        prices[t] = prices[t - 1] * (1.0 + r)
    rets2 = rng.normal(0.0002, 0.01, n)
    p2 = 100.0 * np.cumprod(1.0 + rets2)
    return pd.DataFrame({"S0": prices, "S1": p2}, index=idx)


def _factory(**params: Any) -> SignalFn:
    return make_window_signal(int(params["window"]))


def test_reestimate_requires_factory_and_grid(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _drifting_panel(n=400)
    with pytest.raises(ValueError, match="signal_factory"):
        run_experiment(
            None,
            {"close": close},
            family="wf_bad",
            lookback=40,
            holding=5,
            n_trials=3,
            ledger_root=tmp_path,
            reestimate="rolling",
            param_grid={"window": [10, 20]},
        )


def test_reestimate_rejects_dishonest_n_trials(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Honest n_trials: every grid combination is a trial the DSR gate is charged for."""
    close = _drifting_panel(n=400)
    with pytest.raises(ValueError, match="grid size"):
        run_experiment(
            None,
            {"close": close},
            family="wf_dishonest",
            lookback=40,
            holding=5,
            n_trials=1,
            ledger_root=tmp_path,
            reestimate="rolling",
            signal_factory=_factory,
            param_grid={"window": [10, 20, 40]},
        )


def test_rolling_emits_param_drift_curve(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _drifting_panel()
    grid = {"window": [10, 20, 40, 60]}
    res = run_experiment(
        None,
        {"close": close},
        family="wf_drift",
        lookback=60,
        holding=5,
        n_trials=len(grid["window"]),
        ledger_root=tmp_path,
        reestimate="rolling",
        signal_factory=_factory,
        param_grid=grid,
        n_folds=5,
        use_ledger_trials=False,
    )
    drift = res.detail["param_drift"]
    assert isinstance(drift, pd.DataFrame)
    assert len(drift) >= 3
    assert "window" in drift.columns
    assert "fold" in drift.columns
    # Rolling must actually move — otherwise we are not re-estimating.
    assert drift["window"].nunique() >= 2
    assert "oos_returns" in res.detail
    assert len(res.detail["oos_returns"]) > 50


def test_once_fit_passes_while_rolling_exposes_decay(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """AC: synthetic drift → once PASS, rolling exposes decay (WARN/FAIL or is_decaying)."""
    close = _drifting_panel()
    grid = {"window": [10, 20, 40, 60]}
    common: dict[str, Any] = dict(
        family="wf_ac",
        lookback=60,
        holding=5,
        n_trials=len(grid["window"]),
        signal_factory=_factory,
        param_grid=grid,
        n_folds=5,
        use_ledger_trials=False,
        periods_per_year=252,
    )
    once = run_experiment(
        None,
        {"close": close},
        ledger_root=tmp_path / "once",
        reestimate="once",
        **common,
    )
    rolling = run_experiment(
        None,
        {"close": close},
        ledger_root=tmp_path / "rolling",
        reestimate="rolling",
        **common,
    )

    assert once.verdict == "PASS", (
        f"once-fit should PASS on early-locked params; gates="
        f"{[(g.name, g.severity.value, g.message) for g in once.gates]}"
    )
    decay = rolling.detail["sharpe_decay"]
    assert isinstance(decay, dict)
    rolling_decay_gate = next(g for g in rolling.gates if g.name == "decay")
    exposed = bool(decay.get("is_decaying")) or rolling_decay_gate.severity.value in {
        "warn",
        "fail",
    }
    assert exposed, (
        f"rolling should expose decay; decay={decay} "
        f"once_sharpe={once.sharpe:.3f} rolling_sharpe={rolling.sharpe:.3f} "
        f"drift=\n{rolling.detail['param_drift']}"
    )
    # Once locks a single window; rolling's drift curve must differ from that freeze.
    once_windows = set(once.detail["param_drift"]["window"].tolist())
    assert len(once_windows) == 1
    assert rolling.detail["param_drift"]["window"].nunique() >= 2


def test_reestimate_gates_every_grid_candidate_for_lookahead(tmp_path) -> None:
    """A leaky non-first grid candidate must not bypass truncation invariance."""
    close = _drifting_panel(n=400)

    def factory(kind: str) -> SignalFn:
        if kind == "causal":
            return make_window_signal(10)

        def leaky(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
            future = bundle["close"]["S0"].pct_change(fill_method=None).shift(-1)
            weights = pd.DataFrame(0.0, index=future.index, columns=bundle["close"].columns)
            weights["S0"] = (future > 0).astype(float)
            return weights

        return leaky

    result = run_experiment(
        None,
        {"close": close},
        family="wf_grid_gate",
        lookback=10,
        holding=5,
        n_trials=2,
        ledger_root=tmp_path,
        reestimate="rolling",
        signal_factory=factory,
        param_grid={"kind": ["causal", "leaky"]},
    )

    truncation_gates = [gate for gate in result.gates if gate.name == "truncation_invariance"]
    assert len(truncation_gates) == 2
    assert any(gate.severity.value == "fail" for gate in truncation_gates)
    assert result.verdict == "REJECT"


def test_reestimate_rejects_empty_grid_dimension(tmp_path) -> None:
    close = _drifting_panel(n=400)
    with pytest.raises(ValueError, match="non-empty"):
        run_experiment(
            None,
            {"close": close},
            family="wf_empty_grid",
            lookback=10,
            holding=5,
            n_trials=1,
            ledger_root=tmp_path,
            reestimate="rolling",
            signal_factory=_factory,
            param_grid={"window": []},
        )


def test_default_path_unchanged_without_reestimate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Byte-stable default: fixed signal_fn, no param_drift key."""

    def mom(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(20, fill_method=None)
        sel = (r.rank(axis=1, ascending=False) <= 1).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    idx = pd.date_range("2018-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (400, 3)), axis=0),
        index=idx,
        columns=["A", "B", "C"],
    )
    res = run_experiment(
        mom,
        {"close": close},
        family="mom_default",
        lookback=20,
        holding=5,
        n_trials=2,
        ledger_root=tmp_path,
    )
    assert "param_drift" not in res.detail
    assert res.verdict in {"PASS", "REJECT"}


def test_factory_type_alias() -> None:
    # Keep the public Callable contract importable / matchable for typing users.
    factory: Callable[..., SignalFn] = _factory
    assert callable(factory)
