"""Cross-agent review inbox — JSONL under a root directory (default ``.review_inbox/``).

Any platform (Cursor Cloud, Claude Code local, fornax) that can see the workspace
(or a synced copy) can ``load_inbox`` and continue the same open findings.
"""

from __future__ import annotations

import json
from pathlib import Path

from quant.review.models import ReviewFinding

_DEFAULT_ROOT = Path(".review_inbox")


def inbox_path(pr: int, *, root: Path | None = None) -> Path:
    base = Path(root) if root is not None else _DEFAULT_ROOT
    return base / f"pr-{pr}.jsonl"


def write_inbox(
    findings: list[ReviewFinding],
    *,
    root: Path | None = None,
    pr: int | None = None,
) -> Path:
    """Overwrite the PR inbox with the current finding set. Returns the path."""
    if findings:
        pr_num = findings[0].pr
    elif pr is not None:
        pr_num = pr
    else:
        raise ValueError("write_inbox requires findings or an explicit pr=")
    path = inbox_path(pr_num, root=root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(f.to_dict(), ensure_ascii=False) for f in findings]
    path.write_text(("\n".join(lines) + "\n") if lines else "")
    return path


def load_inbox(pr: int, *, root: Path | None = None) -> list[ReviewFinding]:
    path = inbox_path(pr, root=root)
    if not path.exists():
        return []
    out: list[ReviewFinding] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        out.append(ReviewFinding.from_dict(json.loads(line)))
    return out
