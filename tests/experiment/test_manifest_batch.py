"""manifest → BookCandidate → run_batch (qs-pdt5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.experiment.battery import BatchReport, charge_batch
from quant.experiment.manifest_batch import recipes_to_book_candidates, run_manifest_batch
from quant.experiment.promotion import BookCandidate
from quant.experiment.screen import FactorRecipe


def _panels(n_names: int = 6, n_days: int = 90) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2021-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100.0 + np.linspace(0, 5, n_days)[:, None] + np.arange(n_names),
        index=idx,
        columns=cols,
    )
    return {"close": close}


def _recipe(rid: str, *, flip_ic: bool = False) -> FactorRecipe:
    def compute(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = panels["close"]
        # Higher last-col → positive IC vs forward if prices drift up by col index
        factor = c.rank(axis=1, pct=True)
        return -factor if flip_ic else factor

    return FactorRecipe(id=rid, name=rid, family="unit_manifest", compute=compute, source="test")


@dataclass
class _RejectRes:
    verdict: str = "REJECT"
    sharpe: float = 0.0
    detail: dict[str, Any] = field(default_factory=dict)
    gates: list[Any] = field(default_factory=list)


def test_recipes_to_book_candidates_shape_and_idempotent_names() -> None:
    panels = _panels()
    cands = recipes_to_book_candidates(
        [_recipe("a"), _recipe("b")],
        panels,
        market="us.stock",
        search_direction=False,
    )
    assert len(cands) == 2
    assert all(isinstance(c, BookCandidate) for c in cands)
    assert [c.name for c in cands] == ["a", "b"]
    assert cands[0].weights.shape == panels["close"].shape
    again = recipes_to_book_candidates(
        [_recipe("a"), _recipe("b")],
        panels,
        market="us.stock",
        search_direction=False,
    )
    assert [c.name for c in again] == ["a", "b"]


def test_run_manifest_batch_honest_trials(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        "quant.experiment.promotion.run_experiment",
        lambda *a, **k: _RejectRes(),
    )
    panels = _panels()
    batch = run_manifest_batch(
        [_recipe("x"), _recipe("y"), _recipe("z")],
        panels,
        family="unit_manifest",
        ledger_root=tmp_path,
        market="us.stock",
        direction_search=True,
    )
    assert isinstance(batch, BatchReport)
    assert batch.honest_trials == charge_batch(3, direction_search=True)
    assert len(batch.scoreboard) == 3
    assert batch.confirmed == ()
    assert all(s.verdict == "REJECT" for s in batch.scoreboard)


def test_empty_recipes_returns_empty_batch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    batch = run_manifest_batch(
        [],
        _panels(),
        family="unit_manifest",
        ledger_root=tmp_path,
        market="us.stock",
    )
    assert batch.scoreboard == () and batch.confirmed == ()
    assert batch.honest_trials == 0
