"""Spec for ledger-driven cumulative DSR (BACKLOG 框架高优先 #1).

The Deflated Sharpe's ``n_trials`` must count EVERY backtest ever charged to a research
direction, not just the current sweep — otherwise re-visiting the same family across rounds
"forgets" prior attempts and the gate is systematically too lenient (Bailey & López de Prado's
whole point). The append-only ledger already records every run; these tests pin the wiring:

1. ``ledger.family_history`` — cumulative prior trials + the family's REALIZED Sharpe
   dispersion (excluding the current exp_id, so re-running one experiment can't self-inflate).
2. ``deflated_sharpe_gate(trials_sr_std=...)`` — realized dispersion replaces the analytic
   null when history is deep enough.
3. ``run_experiment`` — charges history + this run to the gate by default; ``use_ledger_trials=False``
   restores the old local-count behavior byte-for-byte.
4. ``scoreboard`` — per-family ``cum_trials`` and the latest ``dsr_prob`` become visible.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import family_history, load_ledger, record, scoreboard


def _row(exp_id: str, family: str, n_trials: int, sharpe: float) -> dict[str, object]:
    return {
        "exp_id": exp_id,
        "family": family,
        "verdict": "REJECT",
        "sharpe": sharpe,
        "lookback": 20,
        "holding": 5,
        "n_trials": n_trials,
        "gate_deflated_sharpe": "fail",
    }


def test_family_history_empty_root(tmp_path: Path) -> None:
    prior, sr_std = family_history(tmp_path, "momentum")
    assert prior == 0
    assert sr_std is None


def test_family_history_sums_only_this_family_and_excludes_self(tmp_path: Path) -> None:
    record(_row("a", "momentum", 10, 0.5), root=tmp_path)
    record(_row("b", "momentum", 20, 0.7), root=tmp_path)
    record(_row("c", "reversal", 99, 0.1), root=tmp_path)

    prior, _ = family_history(tmp_path, "momentum")
    assert prior == 30  # 10 + 20; the reversal row is another direction
    # re-running exp "b" must not count itself as prior history.
    prior_b, _ = family_history(tmp_path, "momentum", exclude_exp_id="b")
    assert prior_b == 10


def test_family_history_realized_sr_std_needs_three_runs(tmp_path: Path) -> None:
    record(_row("a", "momentum", 1, 0.5), root=tmp_path)
    record(_row("b", "momentum", 1, 0.9), root=tmp_path)
    _, sr_std2 = family_history(tmp_path, "momentum")
    assert sr_std2 is None  # 2 runs: dispersion not estimable yet
    record(_row("c", "momentum", 1, 0.1), root=tmp_path)
    _, sr_std3 = family_history(tmp_path, "momentum")
    assert sr_std3 == pytest.approx(float(pd.Series([0.5, 0.9, 0.1]).std()))


def test_family_history_counts_registered_aliases_as_one_direction(tmp_path: Path) -> None:
    """qs-dgj: alias spellings share cumulative DSR charge without rewriting parquet."""
    record(_row("a", "mvt_mom", 10, 0.4), root=tmp_path)
    record(_row("b", "macro_vol_target_momentum", 20, 0.6), root=tmp_path)
    prior_short, _ = family_history(tmp_path, "mvt_mom")
    prior_long, _ = family_history(tmp_path, "macro_vol_target_momentum")
    assert prior_short == prior_long == 30


def test_gate_accepts_realized_dispersion_and_it_binds() -> None:
    rng = np.random.default_rng(0)
    r = pd.Series(rng.standard_normal(500) * 0.01 + 0.001)
    analytic = deflated_sharpe_gate(r, 10)
    wide = deflated_sharpe_gate(r, 10, trials_sr_std=1.0)  # huge realized dispersion
    # a wider trial distribution raises the expected-max benchmark and lowers P(real).
    assert wide.detail["benchmark_sr"] > analytic.detail["benchmark_sr"]
    assert wide.detail["prob"] < analytic.detail["prob"]
    assert analytic.detail["trials_sr_std_source"] == "analytic-null"
    assert wide.detail["trials_sr_std_source"] == "realized"


def _run(tmp_path: Path, exp_id: str, n_trials: int, **kw: object):  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(7)
    idx = pd.date_range("2020-01-01", periods=300, freq="B", tz="UTC")
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0005, 0.01, (300, 4)), axis=0),
        index=idx,
        columns=list("ABCD"),
    )

    def always_long(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        return pd.DataFrame(0.25, index=c.index, columns=c.columns)

    return run_experiment(
        always_long,
        {"close": close},
        family="cume_family",
        lookback=20,
        holding=5,
        n_trials=n_trials,
        ledger_root=tmp_path,
        exp_id=exp_id,
        **kw,  # type: ignore[arg-type]
    )


def _dsr_gate(res):  # type: ignore[no-untyped-def]
    return next(g for g in res.gates if g.name == "deflated_sharpe")


def test_run_experiment_charges_ledger_history_by_default(tmp_path: Path) -> None:
    first = _run(tmp_path, "r1", 10)
    assert _dsr_gate(first).detail["n_trials"] == 10  # fresh ledger: nothing to add
    second = _run(tmp_path, "r2", 5)
    assert _dsr_gate(second).detail["n_trials"] == 15  # 10 prior + 5 now
    # and a re-run of r2 does not double-charge itself.
    rerun = _run(tmp_path, "r2", 5)
    assert _dsr_gate(rerun).detail["n_trials"] == 15


def test_run_experiment_opt_out_restores_local_count(tmp_path: Path) -> None:
    _run(tmp_path, "r1", 10)
    second = _run(tmp_path, "r2", 5, use_ledger_trials=False)
    assert _dsr_gate(second).detail["n_trials"] == 5


def test_scoreboard_shows_cumulative_trials_and_dsr_prob(tmp_path: Path) -> None:
    _run(tmp_path, "r1", 10)
    _run(tmp_path, "r2", 5)
    sb = scoreboard(load_ledger(tmp_path))
    assert "cum_trials" in sb.columns and "dsr_prob" in sb.columns
    row = sb[sb["family"] == "cume_family"].iloc[0]
    assert int(row["cum_trials"]) == 15
    assert 0.0 <= float(row["dsr_prob"]) <= 1.0


def test_tiny_realized_spread_cannot_loosen_the_gate() -> None:
    """Never-loosen guard: correlated parameter variants produce a tiny realized
    Sharpe spread; without a floor that would push the expected-max benchmark BELOW
    the analytic null — a looser gate than before cumulative DSR existed."""
    rng = np.random.default_rng(0)
    r = pd.Series(rng.normal(0.0008, 0.01, 2000))
    analytic = deflated_sharpe_gate(r, 10)
    floored = deflated_sharpe_gate(r, 10, trials_sr_std=1e-6)
    assert floored.detail["benchmark_sr"] >= analytic.detail["benchmark_sr"] - 1e-12
    assert floored.detail["prob"] <= analytic.detail["prob"] + 1e-12
    assert floored.detail["trials_sr_std_source"] == "analytic-null-floor"
    # a genuinely wide realized spread still raises the bar and reports "realized"
    wide = deflated_sharpe_gate(r, 10, trials_sr_std=1.0)
    assert wide.detail["trials_sr_std_source"] == "realized"
    assert wide.detail["benchmark_sr"] > analytic.detail["benchmark_sr"]
