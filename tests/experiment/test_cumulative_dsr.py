"""Spec for ledger-driven cumulative DSR (BACKLOG framework high-priority #1).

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


def _eff_row(
    exp_id: str, family: str, n_trials: int, effective: int, *, scope: str | None = None
) -> dict[str, object]:
    row = _row(exp_id, family, n_trials, 0.3)
    row["n_trials_effective"] = effective
    if scope is not None:
        row["n_trials_effective_scope"] = scope
    return row


def test_family_history_sums_pre_union_alias_lineages(tmp_path: Path) -> None:
    """Leniency hole (audit of qs-dgj): lineages that accumulated their charge
    independently must be SUMMED across an alias pair — a max would forgive the smaller
    lineage entirely, and one modern row must not discard the other lineage's legacy sum."""
    # lineage A: modern row, full-charge-at-write = 12 (pre-union, unscoped)
    record(_eff_row("a", "mvt_mom", 5, 12), root=tmp_path)
    # lineage B: legacy rows only, local budgets 8 + 12
    record(_row("b1", "macro_vol_target_momentum", 8, 0.5), root=tmp_path)
    record(_row("b2", "macro_vol_target_momentum", 12, 0.6), root=tmp_path)
    prior, _ = family_history(tmp_path, "mvt_mom")
    assert prior == 32  # 12 (A's lineage max) + 20 (B's legacy sum); NOT max(12, ...)


def test_family_history_union_scoped_row_does_not_recount_lineages(tmp_path: Path) -> None:
    """A family-union row already embeds every lineage at write time; reading it must not
    re-add the pre-merge charges on top (that would compound each round)."""
    record(_eff_row("a", "mvt_mom", 5, 12), root=tmp_path)
    record(_row("b", "macro_vol_target_momentum", 20, 0.5), root=tmp_path)
    # post-registration run: charged 12 + 20 + its own 5 = 37, written as family-union
    record(_eff_row("c", "macro_vol_target_momentum", 5, 37, scope="family-union"), root=tmp_path)
    prior, _ = family_history(tmp_path, "mvt_mom")
    assert prior == 37  # the union row alone; not 37 + 32


def test_scoreboard_cum_trials_sums_pre_union_alias_lineages(tmp_path: Path) -> None:
    record(_eff_row("a", "mvt_mom", 5, 12), root=tmp_path)
    record(_row("b", "macro_vol_target_momentum", 20, 0.6), root=tmp_path)
    sb = scoreboard(load_ledger(tmp_path))
    row = sb[sb["family"] == "macro_vol_target_momentum"].iloc[0]
    assert int(row["cum_trials"]) == 32


def test_run_experiment_writes_union_scope_and_stays_idempotent(tmp_path: Path) -> None:
    _run(tmp_path, "r1", 10)
    led = load_ledger(tmp_path)
    assert led.loc[led["exp_id"] == "r1", "n_trials_effective_scope"].iloc[0] == "family-union"
    opt_out = _run(tmp_path, "r2", 5, use_ledger_trials=False)
    assert _dsr_gate(opt_out).detail["n_trials"] == 5
    led = load_ledger(tmp_path)
    assert led.loc[led["exp_id"] == "r2", "n_trials_effective_scope"].iloc[0] == "local"
    # the union row's charge carries forward; the local row neither becomes the full
    # family charge nor gets double-added on top of it
    third = _run(tmp_path, "r3", 5)
    assert _dsr_gate(third).detail["n_trials"] == 15  # prior max(union 10, local 5) + own 5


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


def _bundle_and_signal(k: int):  # type: ignore[no-untyped-def]
    """The (bundle, signal_fn) pair ``_run_family`` trades — factored out so the qs-u201
    split tests below can feed the IDENTICAL book to ``precompute_experiment`` directly and
    still land on the exact same Sharpes/charges as the ``run_experiment`` serial baseline."""
    rng = np.random.default_rng(11)
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0004, 0.01, (400, 6)), axis=0),
        index=idx,
        columns=list("ABCDEF"),
    )

    def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        mom = c.shift(1) / c.shift(1 + k) - 1
        return mom.rank(axis=1, pct=True).sub(0.5).div(3.0)

    return {"close": close}, signal


def _run_family(tmp_path: Path, exp_id: str, family: str, n_trials: int, k: int):  # type: ignore[no-untyped-def]
    """One cross-sectional run in ``family`` whose signal (and so Sharpe) varies with ``k``."""
    bundle, signal = _bundle_and_signal(k)
    return run_experiment(
        signal,
        bundle,
        family=family,
        lookback=k,
        holding=5,
        n_trials=n_trials,
        ledger_root=tmp_path,
        exp_id=exp_id,
    )


def test_same_family_batch_charge_is_order_dependent(tmp_path: Path) -> None:
    """A same-family batch's DSR charge depends on siblings ALREADY on disk (qs-vjlk).

    ``run_batch`` / ``screen_pool`` gate every candidate of a campaign under ONE family, so
    each run's ``family_history`` read sees the rows its predecessors just wrote. Charges are
    therefore a running sum (``N``, ``2N``, ``3N``, …) and — from the 3rd sibling on — the
    gate also switches from the analytic null to the family's REALIZED Sharpe dispersion.

    Both are strict data dependencies on write order, which a process pool cannot reproduce:
    parallel workers all read the ledger before any sibling has written, so every candidate
    would be charged only ``N`` with an analytic null — a systematically LOOSER gate than
    serial. This test is the blocker evidence for parallelising those two entries.
    """
    n = 4
    charges = []
    sources = []
    for i, k in enumerate((5, 10, 20, 40)):
        res = _run_family(tmp_path, f"batch_{i}", "one_campaign", n, k)
        gate = _dsr_gate(res)
        charges.append(int(gate.detail["n_trials"]))
        sources.append(str(gate.detail["trials_sr_std_source"]))

    # max-of-union prior + own N  =>  N, 2N, 3N, 4N (hand-derived from _cumulative_trials)
    assert charges == [4, 8, 12, 16]
    # first two runs have <3 prior rows -> analytic null; later ones are driven by siblings
    assert sources[0] == "analytic-null"
    assert sources[-1] != "analytic-null"


def test_fresh_ledger_run_is_charged_less_than_its_serial_position(tmp_path: Path) -> None:
    """The parallel counterfactual: the same candidate on an empty ledger pays only ``N``.

    Pins the DIRECTION of the divergence — a worker that has not seen its siblings is charged
    LESS (4 vs 16), i.e. naive parallelism can only make the gate more lenient, never stricter.
    """
    for i, k in enumerate((5, 10, 20)):
        _run_family(tmp_path, f"batch_{i}", "one_campaign", 4, k)
    serial_fourth = _dsr_gate(_run_family(tmp_path, "batch_3", "one_campaign", 4, 40))

    fresh = tmp_path / "worker"
    parallel_fourth = _dsr_gate(_run_family(fresh, "batch_3", "one_campaign", 4, 40))

    assert int(parallel_fourth.detail["n_trials"]) == 4
    assert int(serial_fourth.detail["n_trials"]) == 16
    # not a rounding difference: P(real) is ~3x on the under-charged (parallel) side
    assert float(parallel_fourth.detail["prob"]) > 2 * float(serial_fourth.detail["prob"])


# ---------------------------------------------------------------------------------------
# qs-u201 real fix: run_experiment split into precompute_experiment (stage A — OOS returns +
# every non-ledger gate, embarrassingly parallel) + finish_experiment (stage B — family_history
# charge, DSR gate, ledger write — serial, must run in queue order). The two tests above
# (``test_same_family_batch_charge_is_order_dependent`` /
# ``test_fresh_ledger_run_is_charged_less_than_its_serial_position``) are the BUG evidence this
# fix closes; the tests below pin the FIX at the harness level (queue-level pins live in
# tests/alpha/test_alpha_sources.py and tests/alpha/test_zoo_queue.py).
# ---------------------------------------------------------------------------------------


def test_precompute_then_finish_matches_run_experiment_single_call(tmp_path: Path) -> None:
    """``run_experiment`` IS ``finish_experiment(precompute_experiment(...))`` — the split
    must not change single-call behavior (the hard "signature stays byte-compatible" AC).

    ``source_script`` (qs-6yyk.25) is the one deliberate exception: ``run_experiment`` resolves
    its OWN caller automatically, while a caller composing the two stages by hand must say so
    explicitly (``finish_experiment`` cannot see who invoked ``precompute_experiment``). Passing
    the same ``_resolve_source_script()`` call here reproduces byte-identical output — the split
    changes WHO computes the value, not what it means.
    """
    from quant.experiment.harness import (
        _resolve_source_script,
        finish_experiment,
        precompute_experiment,
    )

    bundle, signal = _bundle_and_signal(15)
    direct = run_experiment(
        signal,
        bundle,
        family="split_check",
        lookback=15,
        holding=5,
        n_trials=6,
        ledger_root=tmp_path / "direct",
        exp_id="solo",
    )
    pre = precompute_experiment(
        signal, bundle, family="split_check", lookback=15, holding=5, n_trials=6, exp_id="solo"
    )
    composed = finish_experiment(
        pre, ledger_root=tmp_path / "composed", source_script=_resolve_source_script()
    )

    assert composed.verdict == direct.verdict
    assert composed.sharpe == pytest.approx(direct.sharpe)
    assert composed.exp_id == direct.exp_id
    assert [(g.name, g.severity.value, g.message) for g in composed.gates] == [
        (g.name, g.severity.value, g.message) for g in direct.gates
    ]
    direct_led = load_ledger(tmp_path / "direct").drop(columns=["ledger_scope"])
    composed_led = load_ledger(tmp_path / "composed").drop(columns=["ledger_scope"])
    pd.testing.assert_frame_equal(direct_led, composed_led)


def test_stage_split_reproduces_serial_charge_regardless_of_stage_a_order(tmp_path: Path) -> None:
    """The qs-u201 fix, pinned at the harness level.

    ``test_fresh_ledger_run_is_charged_less_than_its_serial_position`` above is the bug: a
    worker that computes stage A with no visibility into siblings (the old un-split
    ``run_experiment``, which read the ledger AS PART OF the parallel-unsafe computation) pays
    only ``N`` instead of the running total. Here, ``precompute_experiment`` is called in the
    WORST-CASE order (reversed — no relation to queue order, standing in for "whichever worker
    happened to finish first"), touching no ledger at all; ``finish_experiment`` then runs
    serially in QUEUE order on the SAME shared ledger root. The charges, the realized-dispersion
    source flip at the 3rd sibling, and the DSR probabilities land EXACTLY on the serial values
    (``test_same_family_batch_charge_is_order_dependent``: ``[4, 8, 12, 16]``) — the ordering of
    stage A no longer matters, only the order ``finish_experiment`` is called in.
    """
    from quant.experiment.harness import finish_experiment, precompute_experiment

    exp_ids = [f"batch_{i}" for i in range(4)]
    ks = (5, 10, 20, 40)

    serial_root = tmp_path / "serial"
    serial_charges = []
    serial_sources = []
    for exp_id, k in zip(exp_ids, ks, strict=True):
        res = _run_family(serial_root, exp_id, "one_campaign", 4, k)
        gate = _dsr_gate(res)
        serial_charges.append(int(gate.detail["n_trials"]))
        serial_sources.append(str(gate.detail["trials_sr_std_source"]))
    assert serial_charges == [4, 8, 12, 16]  # matches test_same_family_batch_charge_is_order_...

    split_root = tmp_path / "split"
    precomputed = {}
    for exp_id, k in reversed(list(zip(exp_ids, ks, strict=True))):  # worst-case stage-A order
        bundle, signal = _bundle_and_signal(k)
        precomputed[exp_id] = precompute_experiment(
            signal, bundle, family="one_campaign", lookback=k, holding=5, n_trials=4, exp_id=exp_id
        )
    split_charges = []
    split_sources = []
    for exp_id in exp_ids:  # QUEUE order — never the (reversed) stage-A compute order above
        res = finish_experiment(precomputed[exp_id], ledger_root=split_root)
        gate = _dsr_gate(res)
        split_charges.append(int(gate.detail["n_trials"]))
        split_sources.append(str(gate.detail["trials_sr_std_source"]))

    assert split_charges == serial_charges == [4, 8, 12, 16]
    assert split_sources == serial_sources
    led_serial = load_ledger(serial_root).sort_values("exp_id").reset_index(drop=True)
    led_split = load_ledger(split_root).sort_values("exp_id").reset_index(drop=True)
    # exp_id values differ in name only by construction (same "batch_i" scheme) — compare the
    # numeric charge/verdict columns the whole point of qs-u201 is about.
    for col in ("n_trials_effective", "n_trials_effective_scope", "verdict", "sharpe", "dsr_prob"):
        pd.testing.assert_series_equal(
            led_serial[col].reset_index(drop=True),
            led_split[col].reset_index(drop=True),
            check_names=False,
        )


def test_stage_split_two_parallel_runs_are_mutually_reproducible(tmp_path: Path) -> None:
    """The ticket's headline reproducibility claim: TWO different stage-A orderings (standing
    in for two different parallel runs whose workers happened to finish in different orders)
    must land on the IDENTICAL stage-B charge sequence — not merely each matching serial, but
    matching EACH OTHER. This is what the old bug broke (two identical parallel runs of an
    8-candidate same-family batch produced two DIFFERENT charge sequences — the ticket's
    ``[8,8,8,8,16,24,24,24]`` vs ``[8,8,8,8,16,16,24,24]``)."""
    from quant.experiment.harness import finish_experiment, precompute_experiment

    exp_ids = [f"c{i}" for i in range(6)]
    ks = (5, 10, 20, 40, 60, 80)

    def _charges_for_order(root: Path, order: list[int]) -> list[int]:
        precomputed = {}
        for i in order:  # stage A in this (arbitrary) order — no ledger touched
            bundle, signal = _bundle_and_signal(ks[i])
            precomputed[exp_ids[i]] = precompute_experiment(
                signal,
                bundle,
                family="repro_campaign",
                lookback=ks[i],
                holding=5,
                n_trials=6,
                exp_id=exp_ids[i],
            )
        charges = []
        for exp_id in exp_ids:  # stage B always in QUEUE order
            res = finish_experiment(precomputed[exp_id], ledger_root=root)
            charges.append(int(_dsr_gate(res).detail["n_trials"]))
        return charges

    run_a = _charges_for_order(tmp_path / "run_a", [0, 1, 2, 3, 4, 5])
    run_b = _charges_for_order(tmp_path / "run_b", [5, 3, 1, 4, 0, 2])  # a different worker order
    assert run_a == run_b == [6, 12, 18, 24, 30, 36]
