"""Atomic file writes and tolerant JSONL reads — the tmp+fsync+``os.replace`` dance, once.

Before this module the dance was hand-rolled at 8 call sites across 6 files (``scout.triage``,
``scout.insights`` x2, ``experiment.ledger_sync``, ``data.archive_health`` — the ``experiment.ledger``
and ``papertrack.sellvol_forward`` sites write **parquet** via pandas and are deliberately left
alone, see module docstring below on scope). Every hand-rolled copy got the shape right
(same-directory temp file + ``os.replace``, which is atomic on POSIX — a concurrent reader never
observes a half-written file, because any file that EXISTS is complete) but each re-derived it
independently, so a fix to one (e.g. the ``insights.py`` cleanup-on-failure ``finally: tmp.unlink()``)
never reached the others. This is the kernel tier — no upper-layer imports, stdlib only.

**Scope, deliberately narrow**: only sites that were already doing tmp+``os.replace`` atomic
writes of text/JSON are routed through here. A plain (non-atomic) ``write_text`` is not
"upgraded" — that would change observable failure behaviour (a half-written file becomes possible
where it previously was not, or vice versa) at a site nobody audited for it. Same for reads: only
JSONL readers whose existing malformed-line behaviour already matches (raise) are routed through
:func:`read_jsonl`; readers that deliberately skip malformed lines (a monitor surviving a
partially-flushed file, an append log tolerating a torn last line) keep their own loop, because
:func:`read_jsonl` raising there would be a behaviour change, not a refactor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _atomic_write(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` atomically.

    Same-directory temp file (so ``os.replace`` is a same-filesystem rename, not a copy) +
    ``fsync`` before the replace (the bytes are durable before the name that points at them
    is) + ``os.replace`` (atomic on POSIX). If anything raises before the replace completes —
    including a caller monkeypatching ``os.replace`` itself, e.g. to simulate a crash — the
    temp file is removed and ``path`` is left exactly as it was.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        # A successful replace already moved tmp to path, so this is a no-op on the happy
        # path; it only fires when something above raised and left the temp file behind.
        if tmp.exists():
            tmp.unlink()


def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Atomically write ``text`` to ``path``. See :func:`_atomic_write` for the mechanism."""
    _atomic_write(path, text.encode(encoding))


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path``. See :func:`_atomic_write` for the mechanism."""
    _atomic_write(path, data)


def atomic_write_json(
    path: Path,
    obj: Any,
    *,
    indent: int = 2,
    sort_keys: bool = False,
    default: Any = None,
) -> None:
    """Atomically write ``obj`` as JSON. ``ensure_ascii=False`` — every existing call site
    writes Chinese text and none wants ``\\uXXXX`` escapes."""
    text = json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=sort_keys, default=default)
    atomic_write_text(path, text)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file (one JSON object per line) into a list of dicts.

    Blank lines are skipped (trailing newline, or a file written with an extra blank line).
    A malformed line raises :class:`ValueError` naming the file and the 1-based line number —
    a corrupt JSONL file should point straight at the offending line, not a bare
    ``json.JSONDecodeError`` with no file context.
    """
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, raw_line in enumerate(fh, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}: malformed JSON on line {lineno}: {exc}") from exc
            rows.append(row)
    return rows
