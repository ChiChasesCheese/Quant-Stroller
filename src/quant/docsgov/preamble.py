"""preamble — changelog 前言完整性 + docs 冲突标记 + skip-ci 泄漏硬闸(qs-4dk).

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
- ``check_no_skip_ci_directives``(同一起因家族,qs-cdk7 项 1 收编于此,更省一张票):
  Cursor 舰队迭代时给中间提交标题加 ``[skip ci]`` 省 CI 分钟,squash 合并若不手动覆盖
  body,GitHub 默认拼接每条被 squash 提交的消息——``[skip ci]`` 就此**原样**落进 main 那次
  合并提交的消息里,**静默压掉 main 推送本该跑的 CI**(至少 7 次合并中招,只能事后本地
  补跑全套闸门)。检查当前分支(``origin/main..HEAD``)里每条提交消息,任何一条含
  GitHub 承认的 skip 指令(``[skip ci]`` / ``[ci skip]`` / ``[skip actions]`` /
  ``[actions skip]`` / ``[no ci]``,大小写不敏感)就 FAIL——提醒必须在
  ``gh pr merge --squash`` 时显式传 ``--subject``/``--body`` 覆盖,而不是让默认拼接
  的 body 带着指令流进 main。**已知局限**:若最后一次 push 本身的 HEAD 提交也带
  skip 指令,GitHub 连这次 PR CI 都不会跑,此闸也就跟着被压——这是该压制机制本身的
  自指盲区,不是本闸能覆盖的;常见场景(仅中间提交带指令、最终触发合并检查的 push
  不带)仍然能抓到。

机制:纯文本匹配 + 磁盘/``git log`` 读取,不 import 任何 quant.* 非 docsgov 模块
(docsgov 耦合纪律,``tests/docsgov/test_docsgov_module.py``)。
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding

CHANGELOG_PATH = "docs/changelog.md"
REQUIRED_TITLE = "# 更新日志 (Changelog)"
PREAMBLE_MARKER = "维护约定"

_CONFLICT_START = "<<<<<<<"
_CONFLICT_MID = "======="
_CONFLICT_END = ">>>>>>>"

#: GitHub's own recognized skip-CI directives (case-insensitive), see
#: https://docs.github.com/actions/managing-workflow-runs/skipping-workflow-runs —
#: any one of these anywhere in a commit message suppresses push/pull_request workflow
#: runs entirely for that commit, which is exactly the danger when it leaks into a
#: squash-merge commit that lands on main.
_SKIP_CI_DIRECTIVES = (
    "[skip ci]",
    "[ci skip]",
    "[skip actions]",
    "[actions skip]",
    "[no ci]",
)


def check_changelog_preamble(text: str, *, doc: str = CHANGELOG_PATH) -> list[Finding]:
    """``docs/changelog.md`` must open with the title and keep its maintenance-convention block.

    ``text`` is the full current file content (not a diff) — a bad cherry-pick that eats the
    header shows up as *removed* lines, which a diff-only check would miss; reading the actual
    file state is what catches it. Note: since qs-t2s2, ``docs/changelog.md`` is a compiled
    artifact (fragments live in ``changelog.d/``, see :mod:`quant.docsgov.changelog`), so this
    check runs against the compiled file's on-disk state either way — same call site, same
    reasoning, the fragment/compile split doesn't change this gate at all.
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


def commit_messages(base: str, *, cwd: Path | None = None) -> list[str]:
    """One entry per commit in ``base..HEAD`` (full subject+body, ``git log %B``).

    Degrades to ``[]`` on any git failure (shallow checkout missing ``base``, detached
    HEAD with no such ref, etc.) — same graceful-empty policy as
    :func:`quant.docsgov.changelog.added_fragment_lines`; a check that can't get the
    diff must not crash ``docsgov all``.
    """
    out = subprocess.run(
        ["git", "log", f"{base}..HEAD", "--format=%B%x00"],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )
    if out.returncode != 0:
        return []
    return [msg for msg in out.stdout.split("\x00") if msg.strip()]


def check_no_skip_ci_directives(messages: list[str]) -> list[Finding]:
    """None of the current branch's commits may carry a GitHub skip-CI directive.

    A commit titled e.g. ``fix: wip [skip ci]`` is a reasonable way to save CI minutes
    on an intermediate push — the danger is squash-merging *without* overriding the
    default body (which GitHub fills by concatenating every squashed commit's message),
    letting the directive ride along into the commit that lands on main and silently
    suppress that push's CI run.
    """
    findings: list[Finding] = []
    for msg in messages:
        lowered = msg.lower()
        hit = next((d for d in _SKIP_CI_DIRECTIVES if d in lowered), None)
        if hit is None:
            continue
        subject = msg.strip().splitlines()[0] if msg.strip() else msg
        findings.append(
            Finding(
                "git-log",
                "skip-ci-directive",
                subject,
                f"commit {subject!r} contains {hit!r} — if this PR is squash-merged without "
                "an explicit --subject/--body override, GitHub's default concatenated body "
                "carries the directive into the main commit and silently suppresses that "
                "push's CI. Clean the commit message or pass --subject/--body on merge.",
            )
        )
    return findings
