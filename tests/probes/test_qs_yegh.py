"""The docs-build hook reads the retired in-repo ledger, so the built scoreboard is empty (qs-yegh).

ADR-0009 moved the canonical ledger out of the worktree (``$QUANT_LEDGER``, default
``~/.quant/ledger``); the repo only carries the derived ``research/ledger_snapshot.parquet`` and
``research/ledger/`` is gitignored. Every other read-only consumer goes through the one seam
``quant.experiment.ledger.readable_ledger()`` (canonical -> snapshot -> legacy dir): the web
scoreboard / factor-catalog / research-os routers, ``desk_projection`` and the ``quant scoreboard``
CLI.

``mkdocs_hooks/live_research.py`` does not. Both its scoreboard page (``_gen_scoreboard``) and its
factor-catalog page hand ``load_ledger`` a hard-coded ``_ROOT / "research" / "ledger"``. On a fresh
checkout (CI, Cloudflare) that directory does not exist, so the "研究记分板(自动)" page renders an
empty table and the catalog's ledger join is empty -- silently, because ``tolerate_unreadable=True``
and a missing directory is just "no rows".

The claim (xfail strict): no ``load_ledger(...)`` call in the hook is given a path literal that
ends in ``"ledger"``; ledger location is resolved through ``readable_ledger()``. Static (AST) on
purpose: importing the hook needs the ``docs`` extra, and a probe must not skip when it is absent.

Positive control: the same checker flags a snippet that builds the legacy path and passes one that
calls ``readable_ledger()``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "mkdocs_hooks" / "live_research.py"


def _legacy_ledger_reads(source: str) -> list[int]:
    """Line numbers of ``load_ledger(<path expr ending in the literal "ledger">, ...)`` calls."""
    hits: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        fn = node.func
        name = (
            fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
        )
        if name != "load_ledger":
            continue
        arg = node.args[0]
        tail = arg.right if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Div) else arg
        if isinstance(tail, ast.Constant) and tail.value in ("ledger", "research/ledger"):
            hits.append(node.lineno)
    return hits


@pytest.mark.xfail(strict=True, reason="qs-yegh: docs hook reads legacy research/ledger")
def test_docs_hook_reads_the_ledger_through_readable_ledger() -> None:
    source = HOOK.read_text()
    assert _legacy_ledger_reads(source) == [], "hook hard-codes research/ledger"
    assert "readable_ledger" in source


def test_legacy_ledger_checker_positive_control() -> None:
    bad = (
        "from pathlib import Path\n"
        "_ROOT = Path('.')\n"
        "led = load_ledger(_ROOT / 'research' / 'ledger', tolerate_unreadable=True)\n"
    )
    good = "led = load_ledger(readable_ledger(), tolerate_unreadable=True)\n"
    assert _legacy_ledger_reads(bad) == [3]
    assert _legacy_ledger_reads(good) == []
