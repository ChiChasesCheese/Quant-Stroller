"""Import-discipline for GateResult(+Severity) foundation seam (qs-5aq).

``GateResult`` lived in ``experiment.gates`` while ``Severity`` lived in
``data.quality`` — fundamentals quality imported experiment → data↔experiment
cycle. Both types belong on the foundation tier (``quant.core.audit``).
"""

from __future__ import annotations

import ast
from pathlib import Path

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


def test_gateresult_and_severity_live_in_core_audit() -> None:
    from quant.core.audit import GateResult, Severity

    assert Severity.OK == "ok"
    assert Severity.WARN == "warn"
    assert Severity.FAIL == "fail"
    g = GateResult("probe", Severity.OK, "ok", {"n": 1})
    assert g.name == "probe"
    assert g.severity is Severity.OK
    assert g.detail == {"n": 1}


def test_data_package_does_not_import_experiment() -> None:
    """DoD: data ↛ experiment (GateResult no longer pulled from gates)."""
    offenders: list[str] = []
    for rel, mods in _package_imports("data").items():
        hits = sorted(
            m for m in mods if m == "quant.experiment" or m.startswith("quant.experiment.")
        )
        if hits:
            offenders.append(f"{rel}: {hits}")
    assert not offenders, "data must not import experiment:\n" + "\n".join(offenders)


def test_fundamentals_quality_imports_core_audit() -> None:
    path = SRC / "data" / "fundamentals" / "quality.py"
    mods = _imports_of(path)
    assert "quant.core.audit" in mods
    assert not any(m == "quant.experiment" or m.startswith("quant.experiment.") for m in mods)


def test_legacy_reexports_still_resolve() -> None:
    """Public seams keep working via re-export while callers migrate."""
    from quant.core.audit import GateResult as CoreGateResult
    from quant.core.audit import Severity as CoreSeverity
    from quant.data.quality import Severity as DataSeverity
    from quant.experiment.gates import GateResult as ExpGateResult
    from quant.experiment.gates import Severity as ExpSeverity

    assert DataSeverity is CoreSeverity
    assert ExpSeverity is CoreSeverity
    assert ExpGateResult is CoreGateResult


@pytest.mark.parametrize(
    "import_path",
    [
        "quant.core.audit",
        "quant.data.quality",
        "quant.data.fundamentals.quality",
        "quant.experiment.gates",
        "quant.experiment.capacity",
    ],
)
def test_key_modules_import_cleanly(import_path: str) -> None:
    __import__(import_path)
