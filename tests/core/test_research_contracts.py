"""Research-contract seam: SignalFn + purged_embargo_split live in foundation.

Breaks the strategy⇄backtest (SignalFn) and backtest↔experiment (purged split)
cycles by hosting both in ``quant.core.research``. Engines / adapters consume;
they do not own the types.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "quant"


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def _package_imports(package: str) -> dict[str, set[str]]:
    root = SRC / package
    found: dict[str, set[str]] = {}
    for path in sorted(root.rglob("*.py")):
        found[str(path.relative_to(REPO))] = _imports_of(path)
    return found


def test_signalfn_and_purged_split_live_in_core_research() -> None:
    from quant.core.research import SignalFn, purged_embargo_split

    assert callable(purged_embargo_split)
    # SignalFn is a typing alias (Callable); runtime check is structural.
    assert SignalFn is not None


def test_purged_embargo_split_expanding_and_disjoint() -> None:
    from quant.core.research import purged_embargo_split

    idx = pd.date_range("2020-01-01", periods=600, freq="B", tz="UTC")
    folds = purged_embargo_split(idx, n_folds=5, embargo=10)
    assert len(folds) == 5
    for train, test in folds:
        assert train.max() < test.min()
        assert len(train.intersection(test)) == 0


def test_strategy_package_does_not_import_backtest() -> None:
    """DoD: strategy ↛ backtest (SignalFn no longer pulled from engine)."""
    offenders: list[str] = []
    for rel, mods in _package_imports("strategy").items():
        hits = sorted(m for m in mods if m == "quant.backtest" or m.startswith("quant.backtest."))
        if hits:
            offenders.append(f"{rel}: {hits}")
    assert not offenders, "strategy must not import backtest:\n" + "\n".join(offenders)


def test_backtest_engine_does_not_import_experiment() -> None:
    """DoD: backtest ↛ experiment for purged_embargo_split (engine uses core)."""
    path = SRC / "backtest" / "engine.py"
    mods = _imports_of(path)
    hits = sorted(m for m in mods if m == "quant.experiment" or m.startswith("quant.experiment."))
    assert not hits, f"backtest.engine must not import experiment: {hits}"


def test_legacy_reexports_still_resolve() -> None:
    """Public seams keep working via re-export while callers migrate."""
    from quant.backtest.engine import SignalFn as EngineSignalFn
    from quant.core.research import SignalFn as CoreSignalFn
    from quant.core.research import purged_embargo_split as core_split
    from quant.experiment.splits import purged_embargo_split as exp_split

    assert EngineSignalFn is CoreSignalFn
    assert exp_split is core_split


@pytest.mark.parametrize(
    "import_path",
    [
        "quant.core.research",
        "quant.backtest.engine",
        "quant.experiment.splits",
        "quant.strategy.adapter",
    ],
)
def test_key_modules_import_cleanly(import_path: str) -> None:
    __import__(import_path)
