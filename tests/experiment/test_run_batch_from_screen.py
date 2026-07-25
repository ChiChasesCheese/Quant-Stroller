"""screen_then_batch (qs-7mm6) — ScreenReport PASS → run_batch via survivors_to_candidates."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.experiment.batch_adapt import screen_then_batch, survivors_to_candidates
from quant.experiment.battery import BatchReport, HonestTrials, charge_batch, run_batch
from quant.experiment.screen import ScreenReport, ScreenResult


def _result(name: str, verdict: str = "PASS") -> ScreenResult:
    return ScreenResult(
        exp_id=f"scr_us_{name}",
        name=name,
        family="unit_screen_batch",
        verdict=verdict,
        sharpe=1.0 if verdict == "PASS" else 0.0,
        rank_ic=0.05,
        direction="long",
        honest_trials=charge_batch(2),
    )


def _report(pass_names: list[str]) -> ScreenReport:
    scored = tuple(_result(n) for n in pass_names)
    return ScreenReport(
        market="us.stock",
        honest_trials=HonestTrials(max(len(scored), 1)),
        scored=scored,
        skipped=(),
    )


def _bundle(n_names: int = 2, n_days: int = 80) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2021-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100.0 + np.linspace(0, 10, n_days)[:, None] + np.arange(n_names),
        index=idx,
        columns=cols,
    )
    return {"close": close}


def _weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


@dataclass
class _RejectRes:
    """Research-gate stub: REJECT before Nautilus (hermetic; no [nautilus] extra)."""

    verdict: str = "REJECT"
    sharpe: float = 0.0
    detail: dict[str, Any] = field(default_factory=dict)
    gates: list[Any] = field(default_factory=list)


def _stub_research_reject(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        "quant.experiment.promotion.run_experiment",
        lambda *a, **k: _RejectRes(),
    )


def test_screen_then_batch_charges_honest_trials_for_survivors(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _stub_research_reject(monkeypatch)
    report = _report(["a", "b"])
    bundle = _bundle()
    weights = {n: _weights(bundle) for n in ("a", "b")}
    batch = screen_then_batch(
        report,
        family="unit_screen_batch",
        ledger_root=tmp_path,
        stack="alpha",
        weights_by_name=weights,
        bundle=bundle,
    )
    assert isinstance(batch, BatchReport)
    assert batch.honest_trials == 2 == charge_batch(2)
    assert len(batch.scoreboard) == 2
    # research REJECT → no confirmed tokens; trials still charged (honest DSR)
    assert batch.confirmed == ()
    assert all(s.verdict == "REJECT" for s in batch.scoreboard)


def test_adapter_then_run_batch_is_the_consumer_path(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Explicit consumer shape: survivors_to_candidates → run_batch (same as screen_then_batch).
    _stub_research_reject(monkeypatch)
    report = _report(["mom12"])
    bundle = _bundle()
    cands = survivors_to_candidates(
        report,
        family="unit_screen_batch",
        weights_by_name={"mom12": _weights(bundle)},
        bundle=bundle,
    )
    batch = run_batch(cands, family="unit_screen_batch", ledger_root=tmp_path)
    assert batch.honest_trials >= 1
    assert [s.name for s in batch.scoreboard] == ["mom12"]


def test_screen_then_batch_empty_survivors_no_charge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    empty = ScreenReport(
        market="us.stock",
        honest_trials=HonestTrials(1),
        scored=(_result("x", "REJECT"),),
        skipped=(),
    )
    batch = screen_then_batch(empty, family="unit_screen_batch", ledger_root=tmp_path)
    assert batch.scoreboard == () and batch.confirmed == ()
    assert batch.honest_trials == 0
