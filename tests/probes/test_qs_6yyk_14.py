"""Strategy zoo moved out of src (qs-6yyk.14, shrink epic qs-6yyk).

Evidence (audit ``strat_refs.py`` + T1/T2): the ``PortfolioStrategy`` ABC (0 production
subclasses) + 9 subclasses that never passed a gate (cs_momentum / dual_momentum /
dual_momentum_v2 / momentum_tilted_rp / topk_momentum_rp /
trend_following / risk_parity / universal_rp / regime.HedgedStrategy) + ``grid.py``
(``GridStrategy``, engine 3553c178 retired, 0 references) + the already-REJECTed bb_reversion
(REJECT x1) / overnight_anomaly / relief_gated_rotation (REJECT x12) / research_adapter (0 src
calls) -- all moved out of ``src/quant/strategy/`` to ``research/strategies/``. The helpers in
``regime.py`` (``apply_vol_target`` / ``realized_vol`` / ``ma_crossover_regime``) turned out
after audit to be consumed only by strategies moved in this same change (universal_rp /
topk_momentum_rp / momentum_tilted_rp / dual_momentum_v2 / HedgedStrategy itself), with no
consumer left in src, so the whole file moves together with ``HedgedStrategy``, leaving no
half-finished helpers. ``adapter.py`` only gives up ``portfolio_signal_fn`` (its only consumer
is the moved ``PortfolioStrategy`` tests); ``strategy_signal_fn`` / ``position_from_signal``
(the path sma_crossover takes, consumed by many tests such as the golden e2e / data misuse
invariants) stay in src.

Red then green within the same PR, no xfail marker -- this is a wrap-up probe, not a bug probe,
and its role is a permanent regression guard: if anyone moves these strategies back into src it
goes red immediately.

The positive control pins "the probe measures this batch of modules, not the strategy package
as a whole": ``quant.strategy.base.Strategy``, ``quant.strategy.sma_crossover``,
``quant.strategy.exits``, and ``strategy_signal_fn`` / ``position_from_signal`` of
``quant.strategy.adapter`` must remain importable; all moved modules must be found under
``research/strategies/``.
"""

from __future__ import annotations

import ast
from importlib.util import find_spec
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_QUANT = _REPO_ROOT / "src" / "quant"
_RESEARCH_STRATEGIES = _REPO_ROOT / "research" / "strategies"

_RETIRED_MODULES = [
    "quant.strategy.portfolio_base",
    "quant.strategy.cs_momentum",
    "quant.strategy.dual_momentum",
    "quant.strategy.dual_momentum_v2",
    "quant.strategy.momentum_tilted_rp",
    "quant.strategy.topk_momentum_rp",
    "quant.strategy.trend_following",
    "quant.strategy.risk_parity",
    "quant.strategy.universal_rp",
    "quant.strategy.regime",
    "quant.strategy.grid",
    "quant.strategy.bb_reversion",
    "quant.strategy.overnight_anomaly",
    "quant.strategy.relief_gated_rotation",
    "quant.strategy.research_adapter",
]

_MOVED_FILENAMES = [
    "portfolio_base.py",
    "cs_momentum.py",
    "dual_momentum.py",
    "dual_momentum_v2.py",
    "momentum_tilted_rp.py",
    "topk_momentum_rp.py",
    "trend_following.py",
    "risk_parity.py",
    "universal_rp.py",
    "regime.py",
    "grid.py",
    "bb_reversion.py",
    "overnight_anomaly.py",
    "relief_gated_rotation.py",
    "research_adapter.py",
]


@pytest.mark.parametrize("module", _RETIRED_MODULES)
def test_retired_strategy_modules_are_gone_from_src(module: str) -> None:
    assert find_spec(module) is None, f"{module} should have moved out of src (see qs-6yyk.14)"


def test_no_portfoliostrategy_subclass_remains_under_src() -> None:
    """AST-scan ``src/quant`` and confirm no ``class X(PortfolioStrategy)`` remains."""
    hits: list[str] = []
    for path in _SRC_QUANT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                if any("PortfolioStrategy" in b for b in bases):
                    hits.append(f"{path.relative_to(_REPO_ROOT)}:{node.name}")
    assert hits == [], f"PortfolioStrategy subclasses remain in src: {hits}"


def test_portfolio_signal_fn_no_longer_in_src_adapter() -> None:
    import quant.strategy.adapter as adapter

    assert not hasattr(adapter, "portfolio_signal_fn"), (
        "portfolio_signal_fn should have moved with PortfolioStrategy to research/strategies/adapter.py"
    )


@pytest.mark.parametrize("name", _MOVED_FILENAMES)
def test_moved_module_lands_in_research_strategies(name: str) -> None:
    assert (_RESEARCH_STRATEGIES / name).is_file(), (
        f"{name} should have moved into research/strategies/"
    )


def test_positive_control_kept_strategy_modules_still_importable() -> None:
    assert find_spec("quant.strategy.base") is not None
    assert find_spec("quant.strategy.sma_crossover") is not None
    assert find_spec("quant.strategy.exits") is not None

    from quant.strategy.adapter import position_from_signal, strategy_signal_fn
    from quant.strategy.base import Strategy
    from quant.strategy.sma_crossover import SmaCrossover

    assert Strategy is not None
    assert SmaCrossover is not None
    assert callable(strategy_signal_fn)
    assert callable(position_from_signal)
