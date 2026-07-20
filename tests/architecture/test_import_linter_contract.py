"""Spec for the import-linter CI contract (qs-gkh).

``docs/architecture/module-graph.md`` is prose; this suite pins the machine-readable
twin (``.importlinter``): tiers + forbidden edges + independence + acyclic siblings.
Known cycles stay as shrink-only ``ignore_imports`` until sibling tickets land
(``qs-5aq`` GateResult sink removes the data→experiment ignore).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / ".importlinter"

# Temporary debt documented in .importlinter; entries leave only when the owning
# ticket sinks the type/helper (shrink-only).
KNOWN_CYCLE_IGNORES = (
    # qs-5aq — GateResult lives in experiment; data.fundamentals.quality imports it.
    "quant.data.fundamentals.quality -> quant.experiment.gates",
    # qs-8sq — SignalFn / purged_embargo_split cross strategy⇄backtest⇄experiment.
    "quant.strategy.adapter -> quant.backtest.engine",
    "quant.backtest.engine -> quant.experiment.splits",
    # qs-2ql — trades_from_weights still under backtest; portfolio.construction imports it.
    "quant.portfolio.construction -> quant.backtest.trades",
    "quant.backtest.regime -> quant.portfolio.risk_metrics",
)


def _contract_text() -> str:
    assert CONTRACT.is_file(), (
        f"missing {CONTRACT.relative_to(REPO)} — encode module-graph tiers via import-linter"
    )
    return CONTRACT.read_text(encoding="utf-8")


def test_importlinter_contract_file_exists() -> None:
    assert CONTRACT.is_file()


def test_contract_declares_all_four_contract_types() -> None:
    text = _contract_text()
    for ctype in ("layers", "forbidden", "independence", "acyclic_siblings"):
        assert re.search(rf"^type\s*=\s*{ctype}\s*$", text, re.M), (
            f".importlinter must declare a `{ctype}` contract (module-graph.md)"
        )


def test_forbidden_covers_data_experiment_and_alpha_web() -> None:
    text = _contract_text()
    assert "quant.data" in text and "quant.experiment" in text
    assert "quant.alpha" in text and "quant.web" in text
    # At least one forbidden block must name data as source and experiment as forbidden.
    assert re.search(
        r"type\s*=\s*forbidden[\s\S]*?source_modules\s*=\s*quant\.data"
        r"[\s\S]*?forbidden_modules\s*=\s*quant\.experiment",
        text,
    )
    assert re.search(
        r"type\s*=\s*forbidden[\s\S]*?source_modules\s*=\s*quant\.alpha"
        r"[\s\S]*?forbidden_modules\s*=\s*quant\.web",
        text,
    )


def test_data_to_experiment_ignore_is_documented_for_qs_5aq() -> None:
    """Shrink-only: remove this ignore when GateResult sinks (qs-5aq)."""
    text = _contract_text()
    assert KNOWN_CYCLE_IGNORES[0] in text
    assert "qs-5aq" in text
    assert "GateResult" in text


def test_known_cycle_ignores_are_listed() -> None:
    text = _contract_text()
    missing = [edge for edge in KNOWN_CYCLE_IGNORES if edge not in text]
    assert not missing, f"known cycle ignores missing from .importlinter: {missing}"


@pytest.mark.skipif(
    subprocess.run(
        [sys.executable, "-c", "import importlinter"],
        check=False,
        capture_output=True,
    ).returncode
    != 0,
    reason="import-linter not installed (uv sync --extra dev)",
)
def test_lint_imports_passes() -> None:
    proc = subprocess.run(
        ["lint-imports", "--no-cache"],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"lint-imports failed:\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
