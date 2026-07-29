"""Spec for jungle autoloop — unattended propose→run_queue→ledger→mutate.

AC (qs-1yp.4 / G2.2): one unattended round wires proposer → run_queue → ledger →
mutate rejects and re-propose; n_trials is honest for the campaign; dry-run plans
without gating; never bypasses the research gates.

Hermetic: MutationProposer + synthetic OHLCV providers; zero network / fornax.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.jungle.proposer import MutationProposer
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_alpha
from quant.experiment.harness import ExperimentResult
from quant.experiment.jungle_autoloop import AutoloopConfig, run_autoloop

IDX = pd.date_range("2021-01-01", periods=400, freq="B", tz="UTC")
COLS = [f"S{i}" for i in range(8)]


def _close() -> pd.DataFrame:
    rng = np.random.default_rng(3)
    return pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (400, 8)), axis=0)), index=IDX, columns=COLS
    )


class _OHLCVFake:
    provides = ("ohlcv",)

    def __init__(self, close: pd.DataFrame) -> None:
        self._c = close

    def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
        c = self._c
        return {
            "open_": c * 0.999,
            "high": c * 1.01,
            "low": c * 0.99,
            "close": c,
            "volume": c * 0 + 1e6,
        }


def test_jungle_dialect_runs_through_run_alpha(tmp_path: Path) -> None:
    """Jungle DSL formulas enter the same queue seam (source=jungle → evaluate)."""
    close = _close()
    alpha = AlphaDef(
        name="ma5",
        formula="Ma(close, 5)",
        market="us.stock",
        family="jungle_autoloop",
        source="jungle",
        n_trials=3,
        extra={"dialect": "jungle"},
    )
    res = run_alpha(alpha, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    assert res is not None and res.verdict in {"PASS", "REJECT"}
    assert (tmp_path / f"{alpha.content_id()}.parquet").exists()


def test_dry_run_proposes_and_plans_mutate_without_ledger(tmp_path: Path) -> None:
    close = _close()
    calls: list[int] = []

    def _forbidden_queue(alphas: list[AlphaDef], **kwargs: Any) -> list[ExperimentResult]:
        calls.append(len(alphas))
        raise AssertionError("dry-run must not call run_queue / gates")

    report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=tmp_path,
        proposer=MutationProposer(seed=0),
        config=AutoloopConfig(batch_size=3, seed=0),
        dry_run=True,
        run_queue_fn=_forbidden_queue,
    )
    assert report.dry_run is True
    assert len(report.proposed) == 3
    assert len(report.mutated) == 3  # plan mutate of every proposal (as-if reject)
    assert report.n_trials == 6  # honest campaign size = propose + mutate
    assert report.gated == () and report.re_gated == ()
    assert calls == []
    assert list(tmp_path.iterdir()) == []  # no ledger writes


def test_autoloop_gates_via_run_queue_mutates_rejects_and_regates(tmp_path: Path) -> None:
    close = _close()
    queue_batches: list[list[str]] = []

    def _tracking_queue(
        alphas: list[AlphaDef],
        *,
        providers: list[Any],
        ledger_root: Path,
        **kwargs: Any,
    ) -> list[ExperimentResult]:
        from quant.experiment.alpha_queue import run_queue

        queue_batches.append([a.formula for a in alphas])
        return run_queue(alphas, providers=providers, ledger_root=ledger_root, **kwargs)

    report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=tmp_path,
        proposer=MutationProposer(seed=1),
        config=AutoloopConfig(batch_size=2, seed=1),
        dry_run=False,
        run_queue_fn=_tracking_queue,
    )
    assert report.dry_run is False
    assert len(report.proposed) == 2
    assert len(queue_batches) >= 1
    # First wave always gated through run_queue
    assert queue_batches[0] == [a.formula for a in report.proposed]
    assert len(report.gated) == 2
    assert all(r.verdict in {"PASS", "REJECT"} for r in report.gated)
    # Ledger rows for gated alphas
    assert any(tmp_path.glob("*.parquet"))

    rejects = [r for r in report.gated if r.verdict == "REJECT"]
    if rejects:
        assert len(report.mutated) == len(rejects)
        assert len(queue_batches) == 2
        assert len(report.re_gated) == len(rejects)
        assert report.n_trials == len(report.proposed) + len(report.mutated)
    else:
        # All PASS: no mutate wave, still honest n_trials == first batch
        assert report.mutated == ()
        assert report.n_trials == len(report.proposed)


def test_n_trials_honest_on_every_gated_alpha(tmp_path: Path) -> None:
    """Every AlphaDef submitted to the queue carries the campaign n_trials bill."""
    close = _close()
    seen_n_trials: list[int] = []

    def _capture_queue(alphas: list[AlphaDef], **kwargs: Any) -> list[ExperimentResult]:
        seen_n_trials.extend(a.n_trials for a in alphas)
        # Return synthetic REJECT so mutate wave always fires (no real gate needed here).
        return [
            ExperimentResult(exp_id=a.content_id(), verdict="REJECT", sharpe=0.0) for a in alphas
        ]

    report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=tmp_path,
        proposer=MutationProposer(seed=2),
        config=AutoloopConfig(batch_size=2, seed=2),
        dry_run=False,
        run_queue_fn=_capture_queue,
    )
    assert report.n_trials == 4  # 2 propose + 2 mutate
    # Wave 1 may still be batch-sized; wave 2 must carry full campaign bill.
    assert seen_n_trials[-2:] == [4, 4]
    assert all(t >= 2 for t in seen_n_trials)


def test_autoloop_never_marks_pass_from_search_score(tmp_path: Path) -> None:
    """Search score is not a verdict — dry-run and live both refuse to invent PASS."""
    close = _close()
    report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=tmp_path,
        proposer=MutationProposer(seed=3),
        config=AutoloopConfig(batch_size=2, seed=3),
        dry_run=True,
    )
    assert report.gated == ()
    # Mutated formulas must differ from parents (proposer advanced the search).
    parents = {a.formula for a in report.proposed}
    children = {a.formula for a in report.mutated}
    assert parents.isdisjoint(children) or len(children) == 0


def test_run_queue_kwargs_forwarded(tmp_path: Path) -> None:
    close = _close()
    seen: dict[str, Any] = {}

    def _spy(alphas: list[AlphaDef], **kwargs: Any) -> list[ExperimentResult]:
        seen.update(kwargs)
        return [ExperimentResult(exp_id=a.content_id(), verdict="PASS", sharpe=1.0) for a in alphas]

    run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=tmp_path,
        proposer=MutationProposer(seed=0),
        config=AutoloopConfig(batch_size=1, seed=0),
        dry_run=False,
        run_queue_fn=_spy,
        use_ledger_trials=False,
    )
    assert seen.get("use_ledger_trials") is False


def test_scheduler_flow_dry_run_is_cron_safe(tmp_path: Path) -> None:
    """Prefect/cron entry delegates to run_autoloop; dry-run writes nothing."""
    from quant.scheduler.flows.jungle_autoloop import jungle_autoloop_flow

    report = jungle_autoloop_flow(
        market="us.stock",
        batch_size=2,
        seed=0,
        dry_run=True,
        ledger_root=tmp_path,
        providers=[_OHLCVFake(_close())],
    )
    assert report.dry_run is True
    assert report.n_trials == 4
    assert list(tmp_path.iterdir()) == []


def test_flow_forwards_n_jobs_to_run_queue(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """qs-nglo: the cron/Prefect entry must hand ``n_jobs`` down to ``run_queue``.

    Parallelism is an execution knob on the ONE queue seam — the flow may not grow a
    second gate path, so the assertion is on the kwargs ``run_queue`` actually receives.
    """
    from quant.scheduler.flows import jungle_autoloop as flow_mod

    seen: list[dict[str, Any]] = []

    def _spy(alphas: list[AlphaDef], **kwargs: Any) -> list[ExperimentResult]:
        seen.append(dict(kwargs))
        return [ExperimentResult(exp_id=a.content_id(), verdict="PASS", sharpe=1.0) for a in alphas]

    monkeypatch.setattr("quant.experiment.jungle_autoloop.run_queue", _spy)
    flow_mod.jungle_autoloop_flow(
        market="us.stock",
        batch_size=2,
        seed=0,
        dry_run=False,
        ledger_root=tmp_path,
        providers=[_OHLCVFake(_close())],
        n_jobs=3,
    )
    assert seen and seen[0]["n_jobs"] == 3


def test_flow_defaults_to_serial(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Default stays serial (n_jobs=1) — opting into processes is always explicit."""
    from quant.scheduler.flows import jungle_autoloop as flow_mod

    seen: list[dict[str, Any]] = []

    def _spy(alphas: list[AlphaDef], **kwargs: Any) -> list[ExperimentResult]:
        seen.append(dict(kwargs))
        return [ExperimentResult(exp_id=a.content_id(), verdict="PASS", sharpe=1.0) for a in alphas]

    monkeypatch.setattr("quant.experiment.jungle_autoloop.run_queue", _spy)
    flow_mod.jungle_autoloop_flow(
        market="us.stock",
        batch_size=1,
        seed=0,
        dry_run=False,
        ledger_root=tmp_path,
        providers=[_OHLCVFake(_close())],
    )
    assert seen and seen[0]["n_jobs"] == 1


def test_autoloop_parallel_equals_serial_even_though_the_batch_is_one_family(
    tmp_path: Path,
) -> None:
    """qs-u201 real fix, pinned at the autoloop entry point.

    Replaces the old refusal pin (``SameFamilyParallelError`` / PR #558 stopgap): ``_to_alpha``
    stamps every proposal with ``config.family``, so the whole round shares a ledger family —
    exactly the shape the guardrail used to refuse outright. Now that ``run_experiment`` is
    split into ``precompute_experiment`` (parallel) + ``finish_experiment`` (serial,
    queue-ordered ledger write), that shape is safe: uses the REAL ``run_queue`` (no spy) for
    both ``n_jobs=1`` and ``n_jobs=2`` — same seeds, so the SAME formulas are proposed — and
    compares the resulting ledger rows field for field.
    """
    close = _close()
    serial_root, par_root = tmp_path / "serial", tmp_path / "par"
    serial_report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=serial_root,
        proposer=MutationProposer(seed=1),
        config=AutoloopConfig(batch_size=3, seed=1),
        dry_run=False,
        n_jobs=1,
    )
    par_report = run_autoloop(
        providers=[_OHLCVFake(close)],
        ledger_root=par_root,
        proposer=MutationProposer(seed=1),
        config=AutoloopConfig(batch_size=3, seed=1),
        dry_run=False,
        n_jobs=2,
    )
    assert serial_report.n_trials == par_report.n_trials
    assert {r.exp_id for r in serial_report.gated} == {r.exp_id for r in par_report.gated}
    assert any(serial_root.glob("*.parquet")) and any(par_root.glob("*.parquet"))

    cols = ["verdict", "sharpe", "n_trials", "n_trials_effective", "dsr_prob"]

    def _by_id(root: Path):  # type: ignore[no-untyped-def]
        led = pd.concat([pd.read_parquet(p) for p in root.glob("*.parquet")])
        return led.set_index("exp_id")[cols].sort_index()

    pd.testing.assert_frame_equal(_by_id(serial_root), _by_id(par_root))
