"""quant.core.io — atomic write / tolerant jsonl-read contract (qs-6yyk.19)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from quant.core.io import (
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    read_jsonl,
)

# --------------------------------------------------------------------- atomic_write_text


def test_atomic_write_text_creates_file_with_exact_bytes(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    atomic_write_text(path, "hello\nworld\n")
    assert path.read_bytes() == b"hello\nworld\n"


def test_atomic_write_text_makes_parent_dirs(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "c.txt"
    atomic_write_text(path, "x")
    assert path.read_text() == "x"


def test_atomic_write_text_leaves_no_temp_file_on_success(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    atomic_write_text(path, "content")
    leftovers = [p for p in tmp_path.iterdir() if p != path]
    assert leftovers == []


def test_atomic_write_text_overwrites_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    atomic_write_text(path, "first")
    atomic_write_text(path, "second")
    assert path.read_text() == "second"


def test_atomic_write_text_custom_encoding(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    atomic_write_text(path, "héllo", encoding="latin-1")
    assert path.read_bytes() == "héllo".encode("latin-1")


def test_crash_mid_write_leaves_original_file_intact_and_no_temp_litter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate a crash between the fsync and the rename: os.replace raises.

    The original file must survive untouched and the temp file must not be left behind —
    this is the whole point of routing every hand-rolled tmp+replace site through one helper.
    """
    path = tmp_path / "out.txt"
    atomic_write_text(path, "original")

    def _boom(_src: object, _dst: object) -> None:
        raise OSError("simulated crash mid-replace")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError, match="simulated crash"):
        atomic_write_text(path, "new content that must never land")

    assert path.read_text() == "original"  # untouched
    leftovers = [p for p in tmp_path.iterdir() if p != path]
    assert leftovers == [], f"temp file(s) left behind: {leftovers}"


def test_crash_mid_write_on_a_brand_new_path_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "never_existed.txt"

    def _boom(_src: object, _dst: object) -> None:
        raise OSError("simulated crash")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError):
        atomic_write_text(path, "x")

    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


# -------------------------------------------------------------------- atomic_write_bytes


def test_atomic_write_bytes_roundtrips_exact_bytes(tmp_path: Path) -> None:
    path = tmp_path / "out.bin"
    payload = bytes(range(256))
    atomic_write_bytes(path, payload)
    assert path.read_bytes() == payload


# --------------------------------------------------------------------- atomic_write_json


def test_atomic_write_json_matches_expected_json_dumps_output(tmp_path: Path) -> None:
    path = tmp_path / "out.json"
    obj = {"b": 1, "a": "中文", "c": [1, 2, 3]}
    atomic_write_json(path, obj, indent=2)
    expected = json.dumps(obj, ensure_ascii=False, indent=2)
    assert path.read_text(encoding="utf-8") == expected


def test_atomic_write_json_defaults_to_ensure_ascii_false(tmp_path: Path) -> None:
    path = tmp_path / "out.json"
    atomic_write_json(path, {"name": "中文"})
    assert "中文" in path.read_text(encoding="utf-8")
    assert "\\u" not in path.read_text(encoding="utf-8")


def test_atomic_write_json_sort_keys(tmp_path: Path) -> None:
    path = tmp_path / "out.json"
    atomic_write_json(path, {"b": 1, "a": 2}, sort_keys=True)
    assert json.loads(path.read_text()) == {"a": 2, "b": 1}
    assert path.read_text().index('"a"') < path.read_text().index('"b"')


def test_atomic_write_json_indent_1_matches_insights_style(tmp_path: Path) -> None:
    """Mirrors quant.scout.insights' call convention (indent=1)."""
    path = tmp_path / "out.json"
    payload: dict[str, Any] = {"idea_id": "x", "harvested_at": "2026-08-01"}
    atomic_write_json(path, payload, indent=1)
    assert path.read_text(encoding="utf-8") == json.dumps(payload, ensure_ascii=False, indent=1)


def test_atomic_write_json_default_serializer_for_non_json_types(tmp_path: Path) -> None:
    path = tmp_path / "out.json"
    atomic_write_json(path, {"when": Path("x")}, default=str)
    assert json.loads(path.read_text()) == {"when": "x"}


# ------------------------------------------------------------------------- read_jsonl


def test_read_jsonl_reads_rows_in_order(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text('{"a": 1}\n{"a": 2}\n{"a": 3}\n', encoding="utf-8")
    assert read_jsonl(path) == [{"a": 1}, {"a": 2}, {"a": 3}]


def test_read_jsonl_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text('{"a": 1}\n\n   \n{"a": 2}\n', encoding="utf-8")
    assert read_jsonl(path) == [{"a": 1}, {"a": 2}]


def test_read_jsonl_empty_file_returns_empty_list(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text("", encoding="utf-8")
    assert read_jsonl(path) == []


def test_read_jsonl_raises_with_line_number_on_malformed_line(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text('{"a": 1}\n{"a": 2}\nnot json\n{"a": 4}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="line 3"):
        read_jsonl(path)


def test_read_jsonl_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_jsonl(tmp_path / "missing.jsonl")


def test_atomic_write_json_then_read_jsonl_roundtrip(tmp_path: Path) -> None:
    """A write helper's JSON output and the jsonl reader agree on one line's shape."""
    path = tmp_path / "one_row.jsonl"
    row = {"exp_id": "e1", "verdict": "PASS"}
    atomic_write_text(path, json.dumps(row, ensure_ascii=False) + "\n")
    assert read_jsonl(path) == [row]
