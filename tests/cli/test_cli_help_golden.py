"""Byte-for-byte golden master over the whole ``quant`` CLI help surface (qs-e1nu.11).

Why this exists, stated plainly: ``quant/cli.py`` was the god interface of the shell tier —
one file holding every command in the repo, so every package that grew a feature had to come
back and edit it. Breaking it into per-package ``commands.py::register(cli)`` modules is a pure
*move*, and the only honest definition of "pure move" for a CLI is that **the user-visible
surface does not change by a single byte**: same commands, same order, same options, same
defaults, same wrapped help prose, same usage lines.

``tests/cli/golden/cli_help.txt`` is that surface, rendered for the root group and for every
command and subcommand reachable from it. The rendering is deliberately independent of the
environment (explicit ``terminal_width``/``max_content_width``, explicit ``info_name`` chain)
so the file is stable across terminals, CI runners, and ``COLUMNS``.

Regolding ritual (same discipline as ``tests/integration/test_strategy_golden_e2e.py``):
a red waypoint after an intentional change is the feature, not the nuisance. During a pure
decoupling refactor **no regold should ever be needed** — if this test goes red while you are
only moving code, the move is wrong; go find the difference, do not update the file. When a
change to the CLI surface really is intended, regenerate in the SAME PR::

    uv run python tests/cli/test_cli_help_golden.py

and say in the PR body which command's surface changed and why. ``HELP_DIGEST`` below is a
second lock on the same bytes: a regold has to touch two places, so it cannot happen by
reflex. Never loosen the comparison to make CI green.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import click

from quant.cli import cli

GOLDEN_PATH = Path(__file__).parent / "golden" / "cli_help.txt"

# sha256 of GOLDEN_PATH's bytes. Second lock — see the regolding ritual above.
#
# Regolded twice, and neither time by a decoupling refactor:
# - #666 (qs-e1nu.31) rewrote the ``--root`` help of ``macro``/``macro-ingest`` (relative
#   paths now anchor at the repo root).
# - qs-6yyk.5 deleted the Prefect ``scout-triage`` flow wrapper (``quant triage-run``'s help
#   text named it as an equivalent entry point; that mention is gone, ``triage-run`` itself
#   is unchanged) — no command was added or removed, so N_ROOT_ENTRIES/N_HELP_SCREENS hold.
# Each is a real, intended change to the user-visible surface, so the snapshot had to follow
# it; the move itself stays byte-pure, checked rather than asserted, by rendering main's OWN
# post-change cli.py through the walker below and confirming the two sides agree.
#   before #666 (and equal to the pre-refactor cli.py):
#     95f09f1145d0b5cfe3495da395204fbb202f8e9832e1d0ed1ed2de6c95de229a
#   before qs-6yyk.5 (post-#666):
#     7a61342fc3e9bd51dbcf6b61a09a1cae6db5041b74997d05c6e872cd65807113
# - qs-z040 + qs-e1nu.9 rewrote three option helps, all user-visible and all intended:
#   `allweather --store` and `data-health --root` now say a RELATIVE path anchors at the repo
#   root rather than at cwd (qs-z040 closed that footgun in FactorReturnStore/SentimentStore/
#   CsvBarStore); `scoreboard --ledger` lost its hardcoded `research/ledger` default in favour
#   of the readable_ledger() fallback chain (qs-e1nu.9). No command added or removed, so
#   N_ROOT_ENTRIES/N_HELP_SCREENS hold at 33/42.
#   before qs-z040/qs-e1nu.9 (post-qs-6yyk.5):
#     8d0b3aa0274d703784db2c1ac0182c64cdba43411abc661621fbc5d3bfeff690
# - qs-94of (#722, on main) made ``triage-queue --json`` the paired switch ``--json/--text``
#   (the old single-name is_flag+default=True inverted ``--json``).
#   before qs-94of, on main:
#     8d0b3aa0274d703784db2c1ac0182c64cdba43411abc661621fbc5d3bfeff690
# Both landed from the SAME base digest on different branches, so neither side's digest
# describes the merged surface -- regolded from the live CLI with both changes in place:
#   qs-z040/qs-e1nu.9 only (this branch): d9bde7793693e4f6ab08eaa34355823ff10f094233c6bbd29a80c31e1f7fd528
#   qs-94of only (main):                 e8e486f833c21b7da7dfa58253055afbd854e28e01148500b0924cd25e48426d
# - English help text: the Chinese help strings of 12 commands (insights, scout-harvest,
#   triage-*, scout-post, video-insights, research-loop, warehouse-report, factortiming
#   allweather, jungle) were translated; no option or command was added, removed or renamed.
#   before: 5ec5510a70079c904c73339a4938db4cdc33eb6a8e45a4e1c895c49239f10384
HELP_DIGEST = "9bd60b7f36341c7194acbd2e689e5a63971be1937ce205f55e3fb9be916eff48"

# The shape of the surface, pinned as counts so a silently *dropped* command is loud even
# if the remaining text still matched. Updated only alongside a real command add/remove.
N_ROOT_ENTRIES = 33  # what `quant --help` lists: 36 commands + the 3 groups
#   +1 group `macroflow` (refresh/train/report) — the global liquidity axis (#709).
N_HELP_SCREENS = 42  # root + every command + every subcommand (+macroflow group +3 subs)

# Rendering knobs. Pinned, not inherited from the environment: click wraps help prose to the
# terminal width, so an unpinned width would make this golden machine-dependent.
_WIDTH = 100

# Each screen is introduced by a `$ quant ... --help` banner underlined with '='; counting the
# banner is how we assert no screen silently vanished from the document.
_SCREEN_MARK = "--help\n="


def _walk(cmd: click.Command, path: tuple[str, ...], ctx: click.Context | None) -> list[str]:
    """Depth-first over the command tree, rendering one help screen per node.

    Built through a real parent-context chain so each ``Usage:`` line carries the full
    command path (``quant research-loop status``), which is part of what we are pinning.

    Children are enumerated through ``list_commands``/``get_command`` rather than the raw
    ``.commands`` dict: those are the two methods click itself calls when it renders the
    ``Commands:`` block, so this walk sees exactly what a user sees — including for a group
    that resolves its subcommands lazily.
    """
    info_name = path[-1] if path else "quant"
    node_ctx = click.Context(
        cmd, info_name=info_name, parent=ctx, terminal_width=_WIDTH, max_content_width=_WIDTH
    )
    header = "$ " + " ".join(("quant", *path)) + " --help"
    screens = [f"{'=' * len(header)}\n{header}\n{'=' * len(header)}\n{cmd.get_help(node_ctx)}\n"]
    if isinstance(cmd, click.Group):
        for name in cmd.list_commands(node_ctx):
            child = cmd.get_command(node_ctx, name)
            assert child is not None, f"{name} listed but not resolvable"
            screens.extend(_walk(child, (*path, name), node_ctx))
    return screens


def render_help_surface() -> str:
    """The whole help surface as one deterministic document."""
    return "\n".join(_walk(cli, (), None))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_golden_file_is_committed() -> None:
    assert GOLDEN_PATH.is_file(), f"missing golden {GOLDEN_PATH} — run this file as a script"
    assert GOLDEN_PATH.read_text(encoding="utf-8").strip(), "golden is empty"


def test_help_surface_matches_golden_byte_for_byte() -> None:
    """The whole point: a pure move may not shift one byte of user-visible help."""
    expected = GOLDEN_PATH.read_text(encoding="utf-8")
    actual = render_help_surface()
    assert actual == expected, (
        "CLI help surface drifted from tests/cli/golden/cli_help.txt. If you were only MOVING "
        "code, the move is wrong — find the difference instead of regolding."
    )


def test_help_digest() -> None:
    assert _digest(GOLDEN_PATH.read_text(encoding="utf-8")) == HELP_DIGEST


def test_root_lists_every_top_level_entry() -> None:
    """A dropped command would still leave matching text for every surviving one."""
    ctx = click.Context(cli, info_name="quant")
    assert len(cli.list_commands(ctx)) == N_ROOT_ENTRIES


def test_every_screen_is_present() -> None:
    assert render_help_surface().count(_SCREEN_MARK) == N_HELP_SCREENS


def test_golden_has_no_placeholder() -> None:
    """Guards the failure mode where someone 'fixes' CI by emptying the golden."""
    text = GOLDEN_PATH.read_text(encoding="utf-8")
    assert "TODO" not in text
    assert text.count("Usage: quant") >= N_HELP_SCREENS


if __name__ == "__main__":  # regold: uv run python tests/cli/test_cli_help_golden.py
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc = render_help_surface()
    GOLDEN_PATH.write_text(doc, encoding="utf-8")
    print(f"wrote {GOLDEN_PATH} ({len(doc)} bytes)")
    print(f"HELP_DIGEST = {_digest(doc)!r}")
    print(f"N_ROOT_ENTRIES = {len(cli.commands)}")
    print("N_HELP_SCREENS = " + str(doc.count(_SCREEN_MARK)))
