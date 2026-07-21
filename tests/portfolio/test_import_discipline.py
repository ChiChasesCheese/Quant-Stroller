"""Import-discipline for the ``trades_from_weights`` foundation seam (qs-2ql).

``trades_from_weights`` used to live in ``quant.backtest.trades``, but portfolio
construction (Edge sizing, :func:`quant.portfolio.construction.expectancy_weight`)
needs the same pure weight→trade transform — importing it created a real
``portfolio.construction -> backtest.trades`` edge. Combined with the pre-existing
``backtest.regime -> portfolio.risk_metrics`` edge, that closed a
``portfolio ↔ backtest`` cycle. The transform touches no backtest engine/cost
state, so it belongs on the portfolio side: ``quant.portfolio.core``.
``quant.backtest.trades`` re-exports it for existing callers.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "quant"
PORTFOLIO = SRC / "portfolio"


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


def test_trades_from_weights_lives_in_portfolio_core() -> None:
    from quant.portfolio.core import trades_from_weights

    assert callable(trades_from_weights)


def test_portfolio_package_never_imports_backtest() -> None:
    """DoD: portfolio ↛ backtest (qs-2ql)."""
    offenders: list[str] = []
    for path in sorted(PORTFOLIO.rglob("*.py")):
        mods = _imports_of(path)
        hits = sorted(m for m in mods if m == "quant.backtest" or m.startswith("quant.backtest."))
        if hits:
            offenders.append(f"{path.relative_to(REPO)}: {hits}")
    assert not offenders, "portfolio must not import backtest:\n" + "\n".join(offenders)


def test_construction_imports_portfolio_core_not_backtest_trades() -> None:
    path = PORTFOLIO / "construction.py"
    mods = _imports_of(path)
    assert "quant.portfolio.core" in mods
    assert not any(m == "quant.backtest.trades" for m in mods)


def test_backtest_trades_does_not_redefine_trades_from_weights() -> None:
    """Canonical home is portfolio.core; backtest.trades may re-export only."""
    trades_py = SRC / "backtest" / "trades.py"
    tree = ast.parse(trades_py.read_text(encoding="utf-8"))
    defined = {
        node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "trades_from_weights" not in defined, (
        "trades_from_weights must be defined in portfolio.core, not backtest.trades"
    )
    imported = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "quant.portfolio.core"
        and any(alias.name == "trades_from_weights" for alias in node.names)
        for node in ast.walk(tree)
    )
    assert imported, "backtest.trades must re-export trades_from_weights from portfolio.core"


def test_legacy_reexport_still_resolves() -> None:
    """Public seam keeps working via re-export while callers migrate."""
    from quant.backtest.trades import trades_from_weights as legacy
    from quant.portfolio.core import trades_from_weights as canonical

    assert legacy is canonical


@pytest.mark.parametrize(
    "import_path",
    [
        "quant.portfolio.core",
        "quant.portfolio.construction",
        "quant.backtest.trades",
        "quant.experiment.harness",
    ],
)
def test_key_modules_import_cleanly(import_path: str) -> None:
    __import__(import_path)
