"""preamble — changelog 前言完整性 + docs 冲突标记硬闸(qs-4dk).

来龙去脉:v0.4 评审浪潮里,Cursor 舰队重建 review 分支的 cherry-pick 工具反复吞掉
``docs/changelog.md`` 的前言(标题行 / 维护约定 block),或把标题复制成两份;还有一次
``=======`` 冲突标记直接躺进了 main,``mkdocs --strict`` 不检查纯文本内容所以没被发现。
这两个都是**结构性**问题(不是某条 changelog 条目写得对不对),所以在 ``docsgov.changelog``
(逐条 PR link/bullet 校验)之外单开一层,检查文件本身的骨架:

- ``check_changelog_preamble``:``docs/changelog.md`` 必须以 ``# 更新日志 (Changelog)``
  开头(且只出现一次——防复制标题),标题与第一条日志之间的维护约定段落必须还在
  (用「维护约定」关键字做存在性代理,而不是整段逐字匹配,允许措辞小改)。
- ``check_no_conflict_markers``:``docs/**`` 下任意文件不得含未解决的 git 冲突标记
  (``<<<<<<<`` / 整行恰为 ``=======`` / ``>>>>>>>``)。

机制:纯文本匹配 + 磁盘读取,不 import 任何 quant.* 非 docsgov 模块(docsgov 耦合纪律,
``tests/docsgov/test_docsgov_module.py``)。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding

CHANGELOG_PATH = "docs/changelog.md"
REQUIRED_TITLE = "# 更新日志 (Changelog)"
PREAMBLE_MARKER = "维护约定"

_CONFLICT_START = "<<<<<<<"
_CONFLICT_MID = "======="
_CONFLICT_END = ">>>>>>>"


def check_changelog_preamble(text: str, *, doc: str = CHANGELOG_PATH) -> list[Finding]:
    """``docs/changelog.md`` must open with the title and keep its maintenance-convention block.

    ``text`` is the full current file content (not a diff) — a bad cherry-pick that eats the
    header shows up as *removed* lines, which a diff-only check would miss; reading the actual
    file state is what catches it.
    """
    findings: list[Finding] = []
    lines = text.splitlines()
    first_nonblank = next((line for line in lines if line.strip()), "")

    if first_nonblank.strip() != REQUIRED_TITLE:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-missing",
                doc,
                f"{doc} must start with {REQUIRED_TITLE!r} (found: {first_nonblank!r}) — "
                "a cherry-pick/rebase likely dropped or reordered the header.",
            )
        )

    title_count = sum(1 for line in lines if line.strip() == REQUIRED_TITLE)
    if title_count > 1:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-duplicated",
                doc,
                f"{doc} has the title {REQUIRED_TITLE!r} {title_count} times — "
                "a rebuild tool likely duplicated the header instead of merging cleanly.",
            )
        )

    # The maintenance-convention block sits between the title and the first entry
    # (`## ...` heading). Scan only that span so a marker mentioned later (e.g. inside
    # an entry describing this very gate) can't paper over a genuinely missing preamble.
    first_entry_idx = next(
        (i for i, line in enumerate(lines) if line.startswith("## ")), len(lines)
    )
    head = "\n".join(lines[:first_entry_idx])
    if PREAMBLE_MARKER not in head:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-missing",
                doc,
                f"{doc}'s maintenance-convention block (containing {PREAMBLE_MARKER!r}) is "
                "missing before the first entry — a cherry-pick/rebase likely dropped it.",
            )
        )

    return findings


def check_no_conflict_markers(root: Path, config: dict[str, Any] | None = None) -> list[Finding]:
    """No file under ``docs/**`` may contain an unresolved git conflict marker."""
    del config  # unused; signature mirrors other check_* entries for __main__ wiring symmetry
    findings: list[Finding] = []
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        return findings

    for path in sorted(docs_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary / unreadable — not a text merge-marker candidate
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.rstrip("\n")
            if (
                stripped.startswith(_CONFLICT_START)
                or stripped == _CONFLICT_MID
                or stripped.startswith(_CONFLICT_END)
            ):
                findings.append(
                    Finding(
                        rel,
                        "conflict-marker",
                        rel,
                        f"{rel}:{lineno}: unresolved merge-conflict marker ({stripped[:40]!r}) — "
                        "a conflicted merge/rebase landed on main undetected.",
                    )
                )
    return findings
