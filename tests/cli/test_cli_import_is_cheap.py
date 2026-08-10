"""``import quant.cli`` must not drag the data plane in with it (qs-e1nu.11 AC3).

The old ``cli.py`` imported ``quant.data.ingest`` and ``quant.data.macro.ingest`` at module
level, and ``quant.data``'s front door imports ``DuckDBStore``. So importing the CLI — which
anything that wants the ``cli`` object for a ``CliRunner`` does, including a dozen tests —
booted duckdb, pandas, numpy, pyarrow and all sixteen macro source modules: 1055 modules to
reach a click group. That is the god-interface cost measured in wall clock rather than lines.

Every assertion here runs in a **clean subprocess**. Asserting inside pytest would prove
nothing: by the time a test runs, the session has already imported half the repo, so the
modules would be in ``sys.modules`` no matter what ``quant.cli`` does.
"""

from __future__ import annotations

import json
import subprocess
import sys

# Roots that must not appear. duckdb and the macro sources are the two the acceptance
# criterion names; the array stack is here because it is what made the import expensive.
FORBIDDEN_ROOTS = ("duckdb", "pandas", "numpy", "pyarrow")

# `import quant.cli` may reach exactly these quant modules and no others: the namespace
# package and the loader itself.
ALLOWED_QUANT_MODULES = {"quant", "quant.cli"}

_CENSUS = """
import json, sys, importlib
importlib.import_module({module!r})
mods = sorted(sys.modules)
print(json.dumps({{
    "quant": [m for m in mods if m == "quant" or m.startswith("quant.")],
    "roots": sorted({{m.split(".")[0] for m in mods}}),
    "total": len(mods),
}}))
"""


def _census(module: str) -> dict[str, object]:
    """What a clean interpreter ends up holding after importing ``module``."""
    proc = subprocess.run(
        [sys.executable, "-c", _CENSUS.format(module=module)],
        capture_output=True,
        text=True,
        check=True,
    )
    result: dict[str, object] = json.loads(proc.stdout)
    return result


def test_importing_the_cli_pulls_no_duckdb_or_macro_source() -> None:
    census = _census("quant.cli")
    roots = set(census["roots"])  # type: ignore[arg-type]
    assert not roots & set(FORBIDDEN_ROOTS), (
        f"import quant.cli booted {sorted(roots & set(FORBIDDEN_ROOTS))} — the loader is "
        "importing a package's commands eagerly again"
    )
    macro = [m for m in census["quant"] if m.startswith("quant.data.macro")]  # type: ignore[union-attr]
    assert macro == [], f"import quant.cli booted the macro sources: {macro}"


def test_the_cli_reaches_no_quant_module_but_itself() -> None:
    """The sharp form: a loader that knows no command imports no command's package."""
    census = _census("quant.cli")
    assert set(census["quant"]) == ALLOWED_QUANT_MODULES  # type: ignore[arg-type]


def test_the_census_detects_a_heavy_import_positive_control() -> None:
    """Give the detector a module that really does pull all of it — does it fire?

    ``quant.data.commands`` is the same code that used to sit inside ``cli.py``. If this
    assertion ever fails, the census above is measuring nothing and its green is a lie.
    """
    census = _census("quant.data.commands")
    roots = set(census["roots"])  # type: ignore[arg-type]
    assert roots & set(FORBIDDEN_ROOTS) == set(FORBIDDEN_ROOTS), (
        "the control module no longer pulls the heavy roots — this test can no longer "
        f"tell a cheap import from an expensive one (saw {sorted(roots)})"
    )
    macro = [m for m in census["quant"] if m.startswith("quant.data.macro")]  # type: ignore[union-attr]
    assert macro, "the control module no longer pulls the macro sources"
    assert set(census["quant"]) != ALLOWED_QUANT_MODULES  # type: ignore[arg-type]


def test_the_cli_import_is_an_order_of_magnitude_cheaper_than_its_commands() -> None:
    """Ratchet, not a benchmark: the loader must stay far below what its packages cost."""
    cheap = int(_census("quant.cli")["total"])  # type: ignore[call-overload]
    heavy = int(_census("quant.data.commands")["total"])  # type: ignore[call-overload]
    assert cheap * 4 < heavy, f"quant.cli={cheap} modules vs quant.data.commands={heavy}"
