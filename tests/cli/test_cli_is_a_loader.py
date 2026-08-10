"""Adding a command must not require editing ``quant/cli.py`` (qs-e1nu.11 AC2).

The 2026-08-07 decoupling audit's finding about this file was never "somebody imports it
wrongly" — nobody does. It was that **everybody had to know all of it**: 2085 lines, 38
top-level entries, 51 distinct ``quant.*`` modules, touched by 47 of the last 400 commits,
because every package that grew a feature had to come back and add its command here.

Hashing the file would be a tautology (nothing in a test writes to it). So the claim is
pinned structurally instead, in the form that makes the edit *unnecessary*:

* ``cli.py`` names no command and defines none;
* ``cli.py`` imports no ``quant`` module at all;
* a command contributed by a package's ``register`` really does show up and run.

Each has a positive control, because a structural assertion that cannot fail is the same
shape as a bug that cannot be seen.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

import quant.cli
from quant.cli import COMMAND_MODULES, RegistryGroup, cli

CLI_SOURCE_PATH = Path(quant.cli.__file__)
CLI_SOURCE = CLI_SOURCE_PATH.read_text(encoding="utf-8")

# A loader has a size beyond which it has started doing something. 150 is generous room
# over the current ~90 lines; it exists to make regrowth loud, not to police whitespace.
MAX_LOADER_LINES = 150


def _root_ctx() -> click.Context:
    return click.Context(cli, info_name="quant")


def _registered_names() -> list[str]:
    return cli.list_commands(_root_ctx())


def _cli_vocabulary() -> set[str]:
    """Every name cli.py's *code* actually says: string literals plus identifiers.

    Deliberately exact-match rather than substring. Substring search reports ``show`` for
    ``show_default`` and ``backtest`` for ``"quant.backtest.commands"``, which would force
    the assertion to be weakened with exceptions until it meant nothing. A command's name
    is a token, so compare tokens.
    """
    tree = ast.parse(CLI_SOURCE)
    vocab: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            vocab.add(node.value)
        elif isinstance(node, ast.Name):
            vocab.add(node.id)
        elif isinstance(node, ast.Attribute):
            vocab.add(node.attr)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            vocab.add(node.name)
    return vocab


def _click_decorators() -> list[str]:
    """The click decorator functions cli.py applies, e.g. ``click.group``."""
    out: list[str] = []
    for node in ast.walk(ast.parse(CLI_SOURCE)):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        for d in node.decorator_list:
            target = d.func if isinstance(d, ast.Call) else d
            text = ast.unparse(target)
            if text.startswith("click."):
                out.append(text)
    return out


# --------------------------------------------------------------------------- structural


def test_the_loader_names_no_command() -> None:
    vocab = _cli_vocabulary()
    named = sorted(set(_registered_names()) & vocab)
    assert named == [], (
        f"cli.py names {named} — a command's name in the loader is exactly the coupling "
        "qs-e1nu.11 removed: it means adding one needs an edit here."
    )


def test_the_detector_would_notice_a_name_positive_control() -> None:
    """Feed the same detector tokens that ARE in cli.py, as literal and as identifier."""
    vocab = _cli_vocabulary()
    for present in ("quant.scout.commands", "COMMAND_MODULES", "RegistryGroup", "register"):
        assert present in vocab, f"detector missed {present!r} — it is measuring nothing"


def test_the_loader_defines_no_command() -> None:
    """One click group (the root) and its one option. No ``click.command`` anywhere."""
    assert _click_decorators() == ["click.group", "click.option"], _click_decorators()


def test_the_decorator_scan_sees_a_command_positive_control() -> None:
    """The same scan, pointed at a module that really does define commands."""
    import quant.data.commands as data_commands

    source = Path(data_commands.__file__).read_text(encoding="utf-8")
    found = [
        ast.unparse(d.func if isinstance(d, ast.Call) else d)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        for d in node.decorator_list
        if ast.unparse(d.func if isinstance(d, ast.Call) else d).startswith("click.")
    ]
    assert "click.command" in found


def test_the_loader_imports_no_quant_module() -> None:
    """A file that imports none of the packages cannot need editing when one changes."""
    imported: list[str] = []
    for node in ast.walk(ast.parse(CLI_SOURCE)):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names if a.name.split(".")[0] == "quant"]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "quant":
            imported.append(node.module or "")
    assert imported == [], f"cli.py imports {imported}"


def test_the_loader_stays_small() -> None:
    assert len(CLI_SOURCE.splitlines()) <= MAX_LOADER_LINES


def test_every_listed_package_actually_registers() -> None:
    """The include_router list is the whole contract — no module may be dead weight."""
    import importlib

    for module_path in COMMAND_MODULES:
        module = importlib.import_module(module_path)
        assert callable(module.register), f"{module_path} has no register()"
        probe = RegistryGroup("quant")
        module.register(probe)
        assert probe.commands, f"{module_path}.register added nothing"


# --------------------------------------------------------------------------- functional


@click.command("qs-e1nu-11-toy")
def _toy() -> None:
    """A command no package really has."""
    click.echo("toy ran")


def _fresh_root() -> RegistryGroup:
    """A second root group built through the same loader path as the real one.

    Built fresh rather than mutating ``quant.cli.cli``, which is a module-level singleton
    every other test in the suite shares.
    """
    return RegistryGroup("quant")


def test_a_command_a_package_adds_needs_no_loader_edit() -> None:
    """The acceptance criterion, executed: contribute a command the way a package would."""
    before = hashlib.sha256(CLI_SOURCE_PATH.read_bytes()).hexdigest()

    import quant.data.commands as data_commands

    real = data_commands.register

    def with_toy(group: click.Group) -> None:
        real(group)
        group.add_command(_toy)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(data_commands, "register", with_toy)
        root = _fresh_root()
        names = root.list_commands(click.Context(root, info_name="quant"))
        assert "qs-e1nu-11-toy" in names
        result = CliRunner().invoke(root, ["qs-e1nu-11-toy"])
        assert result.exit_code == 0, result.output
        assert result.output == "toy ran\n"

    assert hashlib.sha256(CLI_SOURCE_PATH.read_bytes()).hexdigest() == before


def test_without_the_contribution_the_toy_is_absent_positive_control() -> None:
    """Proves the test above can tell the two states apart."""
    root = _fresh_root()
    assert "qs-e1nu-11-toy" not in root.list_commands(click.Context(root, info_name="quant"))


def test_registration_is_deferred_until_the_group_is_asked() -> None:
    """A fresh group holds nothing until click asks it something — that laziness is what
    keeps ``import quant.cli`` cheap (see test_cli_import_is_cheap.py)."""
    root = _fresh_root()
    assert root.commands == {}
    root.get_command(click.Context(root, info_name="quant"), "ingest")
    assert root.commands != {}
