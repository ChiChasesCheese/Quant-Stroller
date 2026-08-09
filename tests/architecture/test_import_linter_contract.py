"""Spec for the import-linter CI contract (qs-gkh / qs-kuuy.2).

``docs/architecture/module-graph.md`` is prose; this suite pins the machine-readable
twin (``.importlinter``): tiers + forbidden edges + independence + acyclic siblings
+ the battery-seal ``protected`` contract. Known cycles stay as shrink-only
``ignore_imports`` until sibling tickets land (``qs-5aq`` GateResult sink removes
the data→experiment ignore).
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / ".importlinter"
SRC_QUANT = REPO / "src" / "quant"
BATTERY_SEAL_MODULE = "quant.experiment._battery_seal"
BATTERY_MODULE = "quant.experiment.battery"
BOOT_SEAL_MODULE = "quant.execution._boot_seal"
BOOT_RECONCILE_MODULE = "quant.execution.boot_reconcile"


def _module_path(dotted: str) -> Path:
    return SRC_QUANT.joinpath(*dotted.split(".")[1:]).with_suffix(".py")


#: Every mint capability in the repo, as (seal module, its single sanctioned importer,
#: .importlinter contract name, owning ticket). Parameterized rather than duplicated per
#: seal: the guard's whole value is that adding a seal cannot quietly skip it — a new
#: entry here is one line, whereas a hand-copied test body is a thing someone forgets.
SEALS: tuple[tuple[str, str, str, str], ...] = (
    (BATTERY_SEAL_MODULE, BATTERY_MODULE, "protect-battery-seal", "qs-kuuy.2"),
    (BOOT_SEAL_MODULE, BOOT_RECONCILE_MODULE, "protect-boot-seal", "qs-e1nu.1"),
)

# Temporary debt documented in .importlinter; entries leave only when the owning
# ticket sinks the type/helper (shrink-only). qs-5aq (GateResult → core.audit,
# #410), qs-8sq (SignalFn + purged_embargo_split → core.research, #421), and
# qs-2ql (trades_from_weights → portfolio.core) already landed — their ignores
# are gone and must stay gone.
KNOWN_CYCLE_IGNORES: tuple[str, ...] = ()

# Ignores retired by landed tickets; they must never come back.
RETIRED_CYCLE_IGNORES = (
    # qs-8sq (#421) — SignalFn / purged_embargo_split sank to quant.core.research.
    "quant.strategy.adapter -> quant.backtest.engine",
    "quant.backtest.engine -> quant.experiment.splits",
    # qs-2ql — trades_from_weights sank to quant.portfolio.core; portfolio ↛ backtest.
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


@pytest.mark.parametrize(("seal_module", "owner_module", "contract", "ticket"), SEALS)
def test_protect_seal_contract_declared(
    seal_module: str, owner_module: str, contract: str, ticket: str
) -> None:
    """Each seal lives in a private module; only its owner may import it."""
    text = _contract_text()
    assert re.search(rf"^\[importlinter:contract:{re.escape(contract)}\]\s*$", text, re.M)
    assert re.search(r"^type\s*=\s*protected\s*$", text, re.M)
    assert seal_module in text, f"{seal_module} has no protected contract ({ticket})"
    assert re.search(
        rf"protected_modules\s*=\s*{re.escape(seal_module)}\s*$",
        text,
        re.M,
    )
    assert re.search(
        rf"allowed_importers\s*=\s*{re.escape(owner_module)}\s*$",
        text,
        re.M,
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


def test_data_to_experiment_ignore_stays_removed_after_qs_5aq() -> None:
    """qs-5aq landed (#410): the data→experiment ignore must never come back."""
    text = _contract_text()
    assert "quant.data.fundamentals.quality -> quant.experiment.gates" not in text


def test_known_cycle_ignores_are_listed() -> None:
    text = _contract_text()
    missing = [edge for edge in KNOWN_CYCLE_IGNORES if edge not in text]
    assert not missing, f"known cycle ignores missing from .importlinter: {missing}"


def test_retired_cycle_ignores_stay_removed() -> None:
    """qs-8sq landed (#421): the strategy⇄backtest⇄experiment ignores must never come back."""
    text = _contract_text()
    present = [edge for edge in RETIRED_CYCLE_IGNORES if edge in text]
    assert not present, f"retired cycle ignores resurfaced in .importlinter: {present}"


def _importlinter_available() -> bool:
    return (
        subprocess.run(
            [sys.executable, "-c", "import importlinter"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )


@pytest.mark.skipif(
    not _importlinter_available(), reason="import-linter not installed (uv sync --extra dev)"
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


@pytest.mark.skipif(
    not _importlinter_available(), reason="import-linter not installed (uv sync --extra dev)"
)
def test_external_seal_import_breaks_protect_battery_seal_contract() -> None:
    """Anti-example (qs-kuuy.2): a non-battery importer of ``_battery_seal`` fails the contract."""
    from grimp import ImportGraph
    from importlinter.contracts.protected import ProtectedContract

    graph = ImportGraph()
    for name in (
        "quant",
        "quant.experiment",
        BATTERY_SEAL_MODULE,
        BATTERY_MODULE,
        "quant.experiment.forger",
    ):
        graph.add_module(name)
    graph.add_import(
        importer=BATTERY_MODULE,
        imported=BATTERY_SEAL_MODULE,
        line_number=1,
        line_contents="from quant.experiment._battery_seal import _SEAL",
    )
    graph.add_import(
        importer="quant.experiment.forger",
        imported=BATTERY_SEAL_MODULE,
        line_number=1,
        line_contents="from quant.experiment._battery_seal import _SEAL",
    )
    contract = ProtectedContract(
        name="battery seal module may only be imported by battery (qs-kuuy.2)",
        session_options={"root_packages": ["quant"]},
        contract_options={
            "protected_modules": [BATTERY_SEAL_MODULE],
            "allowed_importers": [BATTERY_MODULE],
            "as_packages": "False",
        },
    )
    broken = contract.check(graph, verbose=False)
    assert not broken.kept, "forger → _battery_seal must break protect-battery-seal"

    clean = ImportGraph()
    for name in ("quant", "quant.experiment", BATTERY_SEAL_MODULE, BATTERY_MODULE):
        clean.add_module(name)
    clean.add_import(
        importer=BATTERY_MODULE,
        imported=BATTERY_SEAL_MODULE,
        line_number=1,
        line_contents="from quant.experiment._battery_seal import _SEAL",
    )
    kept = contract.check(clean, verbose=False)
    assert kept.kept, "battery → _battery_seal alone must keep protect-battery-seal"


def _seal_symbol_imports(path: Path, seal_module: str, owner_module: str) -> list[str]:
    """Return human-readable hits of seal module/symbol imports outside the allowlist."""
    basename = "." + seal_module.rsplit(".", 1)[-1]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = {alias.name for alias in node.names}
            if mod == seal_module or mod.endswith(basename):
                hits.append(f"{path.relative_to(REPO)}:{node.lineno}: import from {mod}")
            if mod == owner_module and names & {"_SEAL", "_Seal"}:
                hits.append(
                    f"{path.relative_to(REPO)}:{node.lineno}: "
                    f"from {mod} import {sorted(names & {'_SEAL', '_Seal'})}"
                )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == seal_module or alias.name.endswith(basename):
                    hits.append(f"{path.relative_to(REPO)}:{node.lineno}: import {alias.name}")
    return hits


@pytest.mark.parametrize(("seal_module", "owner_module", "contract", "ticket"), SEALS)
def test_no_src_module_imports_a_seal_except_its_owner(
    seal_module: str, owner_module: str, contract: str, ticket: str
) -> None:
    """Symbol-level guard: import-linter cannot see ``from <owner> import _SEAL``."""
    allowlist = {_module_path(seal_module), _module_path(owner_module)}
    offenders: list[str] = []
    for path in SRC_QUANT.rglob("*.py"):
        if path in allowlist:
            continue
        offenders.extend(_seal_symbol_imports(path, seal_module, owner_module))
    assert not offenders, (
        f"only {owner_module} may import {seal_module} ({contract}, {ticket}); offenders:\n"
        + "\n".join(offenders)
    )
