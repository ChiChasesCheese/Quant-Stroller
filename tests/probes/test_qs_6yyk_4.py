"""qs-6yyk.4 — review 包收敛前置探针(ADR-0012 style,mechanical task, no xfail needed:
the ticket itself is the "make it pass" checklist, not a bug claim under investigation).

RED now (click 转发层 / check_guard / rubric / review.bd_cli 都还在):
- ``quant.review.commands`` / ``quant.review.check_guard`` / ``quant.review.rubric`` /
  ``quant.review.bd_cli`` still importable
- ``quant.review.commands`` still registered in ``quant.cli.COMMAND_MODULES``
- ``quant --help`` still lists ``review-sync``

GREEN after the three deletions (A/B/C) land. Positive controls pin that the surviving
argparse front door (``python -m quant.review``), ``quant.core.bd_cli``, and
``quant.scout.rubric`` (a different module — must NOT be swept up) keep working.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys

from click.testing import CliRunner

import quant.cli
from quant.cli import cli


def test_review_commands_click_shim_is_gone() -> None:
    assert importlib.util.find_spec("quant.review.commands") is None


def test_review_check_guard_is_gone() -> None:
    assert importlib.util.find_spec("quant.review.check_guard") is None


def test_review_rubric_is_gone() -> None:
    assert importlib.util.find_spec("quant.review.rubric") is None


def test_review_bd_cli_is_gone() -> None:
    assert importlib.util.find_spec("quant.review.bd_cli") is None


def test_review_commands_not_registered_in_cli() -> None:
    assert "quant.review.commands" not in quant.cli.COMMAND_MODULES


def test_quant_help_lacks_review_sync() -> None:
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "review-sync" not in result.output
    assert "review-inbox" not in result.output
    assert "review-rubric" not in result.output
    assert "review-merge-gate" not in result.output
    assert "review-check-guard" not in result.output


# ---- positive controls: the surviving surface must still work -----------------------


def test_argparse_front_door_help_positive_control() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "quant.review", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    for sub in ("sync", "plan", "merge-gate"):
        assert sub in proc.stdout, f"{sub!r} missing from `python -m quant.review --help`"


def test_core_bd_cli_run_bd_importable_positive_control() -> None:
    from quant.core.bd_cli import run_bd

    assert callable(run_bd)


def test_scout_rubric_untouched_positive_control() -> None:
    """``scout/rubric.py`` is a different module by design — must survive the sweep."""
    from quant.scout.rubric import score_idea

    assert callable(score_idea)
