"""CLI smoke tests for ``quant shadow-diff`` (qs-x7u0) -- no network, no nautilus needed: the
command only reads two jsonl files and calls ``diff_shadow_replay``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from click.testing import CliRunner

from quant.cli import cli
from quant.experiment.replay_decisions import Decision, DecisionSequence, write_jsonl


def _write(path: Path, book: str, fingerprint: str, decisions: tuple[Decision, ...]) -> None:
    write_jsonl(
        DecisionSequence(book=book, panel_fingerprint=fingerprint, decisions=decisions), path
    )


def test_shadow_diff_reports_zero_divergence_on_matching_files(tmp_path: Path) -> None:
    decs = (
        Decision(
            moment_utc=pd.Timestamp("2024-01-02", tz="UTC"),
            mark_field="close",
            weights={"AAA": 0.5},
        ),
    )
    _write(tmp_path / "shadow.jsonl", "b", "shadow:no-fixed-panel", decs)
    _write(tmp_path / "replay.jsonl", "b", "fp-real", decs)

    result = CliRunner().invoke(
        cli,
        [
            "shadow-diff",
            "--shadow",
            str(tmp_path / "shadow.jsonl"),
            "--replay",
            str(tmp_path / "replay.jsonl"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "matched 1 timepoints; 0 diverged (0.00%)" in result.output


def test_shadow_diff_never_exits_non_zero_on_a_real_divergence(tmp_path: Path) -> None:
    """The report-not-gate contract: unlike ``replay-decisions``, a real weight difference must
    still exit 0 -- a human reads the printed divergence, nothing here fails a CI-style check."""
    moment = pd.Timestamp("2024-01-02", tz="UTC")
    _write(
        tmp_path / "shadow.jsonl",
        "b",
        "shadow:no-fixed-panel",
        (Decision(moment_utc=moment, mark_field="close", weights={"AAA": 0.9}),),
    )
    _write(
        tmp_path / "replay.jsonl",
        "b",
        "fp-real",
        (Decision(moment_utc=moment, mark_field="close", weights={"AAA": 0.5}),),
    )

    result = CliRunner().invoke(
        cli,
        [
            "shadow-diff",
            "--shadow",
            str(tmp_path / "shadow.jsonl"),
            "--replay",
            str(tmp_path / "replay.jsonl"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "1 diverged" in result.output
    assert "0.9" in result.output and "0.5" in result.output


def test_shadow_diff_refuses_mismatched_books(tmp_path: Path) -> None:
    moment = pd.Timestamp("2024-01-02", tz="UTC")
    _write(
        tmp_path / "shadow.jsonl",
        "book_a",
        "shadow:no-fixed-panel",
        (Decision(moment_utc=moment, mark_field="close", weights={"AAA": 0.5}),),
    )
    _write(
        tmp_path / "replay.jsonl",
        "book_b",
        "fp-real",
        (Decision(moment_utc=moment, mark_field="close", weights={"AAA": 0.5}),),
    )

    result = CliRunner().invoke(
        cli,
        [
            "shadow-diff",
            "--shadow",
            str(tmp_path / "shadow.jsonl"),
            "--replay",
            str(tmp_path / "replay.jsonl"),
        ],
    )
    assert result.exit_code != 0
    assert "different books" in result.output
