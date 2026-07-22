"""qs-ctdi: pins BOTH multiple-testing bypass paths an adversarial audit found in the
``run_experiment`` chokepoint's mandatory DSR gate closed.

1. **Frozen-signal path had no floor at all.** PR #416's ``n_trials >= grid_size`` hard guard
   only fired for the walk-forward ``reestimate != 'none'`` path
   (``quant.experiment.walk_forward``). A signal frozen from a grid explored OUTSIDE the
   harness (hand-picked in a notebook, or any caller that doesn't route through
   ``quant.experiment.search.sweep``) could declare any ``n_trials`` — including 1 — with
   nothing checking it against the grid it was actually chosen from.
2. **``stack='overlay'`` + ``benchmark=`` skipped DSR entirely.** ``overlay_net_gain_gate``
   replaced ``deflated_sharpe_gate`` and took no ``n_trials`` at all — ``dsr_prob`` was written
   as NaN and an overlay family with a benchmark bought a complete free pass from multiple
   testing, regardless of how many variants were actually tried.

Both are red-teamed here: construct the exact shape of experiment the audit reproduced,
confirm the (already fixed) code now REJECTs / raises where it used to silently pass.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import SignalFn
from quant.data.quality import Severity
from quant.experiment.gates import overlay_net_gain_gate
from quant.experiment.harness import run_experiment

# ---------------------------------------------------------------------------
# Bypass #1: frozen-signal path had no n_trials >= grid_size floor at all.
# ---------------------------------------------------------------------------


def _window_signal(window: int) -> SignalFn:
    """Long S0 iff its trailing ``window`` return is positive (else flat) — a minimal
    parameterized signal standing in for "the winner of a grid search"."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        edge = (close["S0"].pct_change(window, fill_method=None) > 0).astype(float)
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        w["S0"] = edge
        return w

    return signal


def _window_factory(**params: object) -> SignalFn:
    return _window_signal(int(params["window"]))  # type: ignore[arg-type]


def _bundle(n: int = 300, seed: int = 0) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2019-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    close = pd.DataFrame(
        {
            "S0": 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, n)),
            "S1": 100 * np.cumprod(1 + rng.normal(0.0001, 0.01, n)),
        },
        index=idx,
    )
    return {"close": close}


def test_frozen_signal_bypass_is_now_closed_when_grid_is_declared(tmp_path: object) -> None:
    """Red-team: before qs-ctdi, freezing the best of a 5-point grid and declaring n_trials=1
    sailed straight through run_experiment — the grid_size floor only fired for
    reestimate != 'none'. Declaring the SAME grid on the frozen path (signal_factory +
    param_grid, reestimate left at its 'none' default) must now hit the identical floor."""
    winner = _window_factory(window=10)  # the "best of 5" a researcher hand-picked
    with pytest.raises(ValueError, match="grid size"):
        run_experiment(
            winner,
            _bundle(),
            family="frozen_grid_bypass",
            lookback=20,
            holding=5,
            n_trials=1,  # understated: 5 combinations were actually explored
            ledger_root=tmp_path,
            signal_factory=_window_factory,
            param_grid={"window": [5, 10, 20, 40, 60]},
            use_ledger_trials=False,
        )


def test_frozen_signal_with_declared_grid_accepts_honest_n_trials(tmp_path: object) -> None:
    """The floor is a MINIMUM, not a forced re-run: an honestly-charged n_trials (>= grid
    size) on the frozen path still runs to completion exactly as before."""
    winner = _window_factory(window=10)
    res = run_experiment(
        winner,
        _bundle(),
        family="frozen_grid_honest",
        lookback=20,
        holding=5,
        n_trials=5,  # matches the declared grid size — honest
        ledger_root=tmp_path,
        signal_factory=_window_factory,
        param_grid={"window": [5, 10, 20, 40, 60]},
        use_ledger_trials=False,
    )
    assert res.verdict in {"PASS", "REJECT"}  # ran to completion, no ValueError


def test_frozen_signal_without_any_grid_declaration_is_unaffected(tmp_path: object) -> None:
    """Residual, documented limitation: a caller that never discloses a grid at all is
    structurally unverifiable (the harness has no visibility into work done outside the
    call) — this must keep working exactly as before, byte-for-byte."""
    signal = _window_signal(10)
    res = run_experiment(
        signal,
        _bundle(),
        family="frozen_no_grid",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        use_ledger_trials=False,
    )
    assert res.verdict in {"PASS", "REJECT"}


# ---------------------------------------------------------------------------
# Bypass #2: stack='overlay' + benchmark= skipped DSR / multiple-testing entirely.
# ---------------------------------------------------------------------------


def _panel(n: int = 800, cols: int = 4, seed: int = 0, drift: float = 0.0003) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(drift, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(1.0 / close.shape[1], index=close.index, columns=close.columns)


def _cash(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(0.0, index=close.index, columns=close.columns)


def test_overlay_net_gain_gate_charges_the_same_haircut_deflated_sharpe_would() -> None:
    """Unit-level red-team on the gate itself. A tiny, noisy edge over the benchmark clears
    the (low) bar at n_trials=1 but must NOT clear it once charged the same n_trials
    haircut deflated_sharpe_gate applies — before qs-ctdi, overlay_net_gain_gate took no
    n_trials at all, so ANY positive ΔSharpe passed regardless of how many trials it cost."""
    idx = pd.date_range("2018-01-01", periods=800, freq="B", tz="UTC")
    rng = np.random.default_rng(15)
    bench = pd.Series(rng.normal(0.0002, 0.01, len(idx)), index=idx)
    edge = rng.normal(0.00003, 0.0005, len(idx))
    strat = bench + edge

    g_untested = overlay_net_gain_gate(strat, bench)  # n_trials=None: pre-qs-ctdi behavior
    assert g_untested.severity is Severity.OK
    assert "prob" not in g_untested.detail  # byte-identical when n_trials is not disclosed

    g_one_trial = overlay_net_gain_gate(strat, bench, n_trials=1)
    assert g_one_trial.severity is Severity.OK
    assert g_one_trial.detail["delta_sharpe"] > 0

    g_many_trials = overlay_net_gain_gate(strat, bench, n_trials=50)
    assert g_many_trials.detail["delta_sharpe"] == g_one_trial.detail["delta_sharpe"]  # same edge
    assert g_many_trials.severity is Severity.FAIL, g_many_trials.detail
    assert g_many_trials.detail["prob"] < 0.95


def test_run_experiment_overlay_benchmark_bypass_is_now_closed(tmp_path: object) -> None:
    """Integration-level red-team through the real chokepoint. Same signal, same benchmark,
    same strongly-positive ΔSharpe — the ONLY thing that changes between the two calls is
    the declared n_trials. Before qs-ctdi this NEVER mattered (overlay_net_gain_gate ignored
    n_trials and dsr_prob was recorded NaN); now a large enough trial count correctly REJECTs
    even a large positive ΔSharpe, and dsr_prob is populated either way."""
    close = _panel(seed=1, drift=0.00035)
    bundle = {"close": close}

    res_light = run_experiment(
        _buy_hold,
        bundle,
        family="overlay_bypass_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        stack="overlay",
        benchmark=_cash,
        fee_bps=0.0,
        exp_id="ovl_light",
        use_ledger_trials=False,
    )
    res_heavy = run_experiment(
        _buy_hold,
        bundle,
        family="overlay_bypass_probe",
        lookback=20,
        holding=5,
        n_trials=200,
        ledger_root=tmp_path,
        stack="overlay",
        benchmark=_cash,
        fee_bps=0.0,
        exp_id="ovl_heavy",
        use_ledger_trials=False,
    )
    gain_light = next(g for g in res_light.gates if g.name == "overlay_net_gain")
    gain_heavy = next(g for g in res_heavy.gates if g.name == "overlay_net_gain")

    # Same underlying edge (identical bundle/signal/benchmark) — only n_trials differs.
    assert gain_light.detail["delta_sharpe"] == pytest.approx(gain_heavy.detail["delta_sharpe"])
    assert gain_light.detail["delta_sharpe"] > 0

    assert res_light.verdict == "PASS"
    assert res_heavy.verdict == "REJECT", [(g.name, g.severity, g.message) for g in res_heavy.gates]
    assert gain_heavy.detail["prob"] < 0.95

    # dsr_prob must no longer be NaN for overlay+benchmark rows (the audit's second complaint).
    row_light = pd.read_parquet(tmp_path / "ovl_light.parquet").iloc[0]
    row_heavy = pd.read_parquet(tmp_path / "ovl_heavy.parquet").iloc[0]
    assert not pd.isna(row_light["dsr_prob"])
    assert not pd.isna(row_heavy["dsr_prob"])
    assert row_heavy["dsr_prob"] < row_light["dsr_prob"]
