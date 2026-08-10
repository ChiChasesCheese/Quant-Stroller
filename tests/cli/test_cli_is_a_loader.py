"""Adding a command to an existing package must not require editing ``quant/cli.py``
(qs-e1nu.11 AC2).

The scope of that sentence is exact, and the exactness is a design choice rather than an
oversight: a package **already in** ``COMMAND_MODULES`` can add, rename or drop commands
freely. A brand-new package still needs one line here. Explicit registration is what buys
"the participating set is readable in one screen" — no filesystem scan, no entry points, no
import-order surprises — and the one line is the price. What is gone is the old coupling,
where every *feature* in an existing package came back and edited this file.

The 2026-08-07 decoupling audit's finding about this file was never "somebody imports it
wrongly" — nobody does. It was that **everybody had to know all of it**: 2085 lines, 38
top-level entries, 51 distinct ``quant.*`` modules, and 47 commits across the whole history
(16 of them in the last 400) touching it, because every package that grew a feature had to
come back and add its command here.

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


def _commands_modules_on_disk(pkg_root: Path) -> set[str]:
    """Every ``commands.py`` under the ``quant`` package, as a dotted module path.

    Takes the root as an argument so the positive control below can point the very same
    scan at a fake tree — a detector that can only ever be run against the real repo is a
    detector nobody has watched fail.
    """
    return {
        "quant." + p.relative_to(pkg_root).with_suffix("").as_posix().replace("/", ".")
        for p in pkg_root.rglob("commands.py")
    }


def test_every_commands_module_is_listed() -> None:
    """The other direction: no ``commands.py`` may exist that ``COMMAND_MODULES`` omits.

    ``test_every_listed_package_actually_registers`` walks the list and checks the disk.
    On its own that is only half a contract, and the missing half fails *silently* rather
    than loudly. Explicit registration deliberately has no filesystem scan (that is what
    makes the participating set readable in one screen), so a package that grows a
    ``commands.py`` and forgets the one line here loses its commands with nothing said:
    ``cli.get_command`` simply returns ``None`` and ``--help`` never lists them.

    Worse, the two gates disagree about that file. ``docsgov.refs.cli_commands_from_ast``
    finds commands by ``rglob("commands.py")``, so it counts an unlisted module's commands
    as registered — docs may then write ``quant some-dead-cmd`` in backticks and the
    CLI-reference gate passes it. Registered-and-documented, but not actually reachable.

    Today the two sets are equal (10 and 10). This test is what keeps them that way.
    """
    on_disk = _commands_modules_on_disk(CLI_SOURCE_PATH.parent)
    listed = set(COMMAND_MODULES)
    unlisted = sorted(on_disk - listed)
    missing = sorted(listed - on_disk)
    assert not unlisted, (
        f"{unlisted} define commands but are not in COMMAND_MODULES — those commands are "
        "dead at the CLI (get_command returns None) while docsgov's rglob still counts "
        "them as registered. Add the line, or delete the file."
    )
    assert not missing, f"COMMAND_MODULES lists {missing}, which no longer exist on disk"


def test_the_disk_scan_catches_an_unlisted_module_positive_control(tmp_path: Path) -> None:
    """The same scan over a fake package tree that really does hide one. Does it fire?"""
    pkg = tmp_path / "quant"
    for name in ("listed", "forgotten"):
        (pkg / name).mkdir(parents=True)
        (pkg / name / "commands.py").write_text("def register(cli): ...\n", encoding="utf-8")

    found = _commands_modules_on_disk(pkg)
    assert found == {"quant.listed.commands", "quant.forgotten.commands"}
    # ...and the comparison the test above makes would have named the offender.
    assert sorted(found - {"quant.listed.commands"}) == ["quant.forgotten.commands"]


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
