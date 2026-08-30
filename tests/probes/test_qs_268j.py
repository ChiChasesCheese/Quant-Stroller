"""钩子链的体检器存在,但没有任何东西会跑它(qs-268j)。

qs-indz 落地了 ``.githooks/doctor.sh``,它**确实**能分辨那三种 ``core.hooksPath``:相对值(对)、
绝对路径(钉在某个 checkout 上)、以及最坏的一种 —— 一份**拷贝**(``bd hooks install`` 会把
``.githooks/*`` 复制进 ``.beads/hooks/`` 再把 ``core.hooksPath`` 指过去)。拷贝那一支由
「是不是分发器」判定(``grep hooks.d/<hook>``),判据是对的。

**缺的不是检测器,是没有人调它。** 全仓对 ``doctor.sh`` 的引用只有 ``.githooks/README.md`` 里
的两处文档。于是这条链的健康状况**只在有人想起来手敲那条命令时**才被观测到——而这类故障的
定义就是「看起来配好了」,没有人会想起来。

一个只在被想起时才运行的检测器,和没有检测器的区别,只在事后复盘的措辞上。

本探针钉的是**接线**:必须有一个自动入口(CI workflow 或 SessionStart 钩子)会执行它。
判据只认真正的**调用**,不认文档里出现这个文件名 —— 这是 qs-e1nu.28 的教训:量行为,不量词面。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

#: 自动入口:CI workflow 与 Claude Code 的 SessionStart 钩子配置。
_AUTOMATED_ENTRYPOINTS = (".github/workflows", ".claude/settings.json", "scripts")

#: 「跑它」= 以 sh/bash 执行,或直接作为命令出现在一行的开头位置。
#: 只是提到文件名(README 里的说明)不算。
_INVOCATION = re.compile(r"(?:sh|bash|\./)\s*\.?/?\.githooks/doctor\.sh")


def _files_under(roots: tuple[str, ...]) -> list[Path]:
    out: list[Path] = []
    for root in roots:
        p = Path(root)
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out.extend(f for f in p.rglob("*") if f.is_file())
    return out


def _invocation_sites() -> list[str]:
    hits: list[str] = []
    for f in _files_under(_AUTOMATED_ENTRYPOINTS):
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if _INVOCATION.search(text):
            hits.append(str(f))
    return sorted(hits)


@pytest.mark.xfail(strict=True, reason="qs-268j: doctor.sh 存在但没有任何自动入口会执行它")
def test_hook_chain_doctor_is_actually_wired_to_something() -> None:
    """体检器必须有人调 —— 否则它只是一份写得很好的、永远不运行的文档。"""
    sites = _invocation_sites()
    assert sites, (
        "没有任何 CI workflow / SessionStart 钩子 / 脚本会执行 .githooks/doctor.sh —— "
        "这条链的健康状况只在有人手敲命令时才被观测到,而这类故障恰恰是无声的。"
    )


def test_positive_control_the_criterion_separates_running_from_mentioning() -> None:
    """阳性对照:判据必须认得出真正的调用,也必须放过纯提及。

    没有这条,上面那句可能因为正则永远匹配不上而恒红 —— 一道不可能变绿的闸不是闸,是墙
    (tests/probes/README.md 记过这个教训)。
    """
    assert _INVOCATION.search("sh .githooks/doctor.sh")
    assert _INVOCATION.search("  bash ./.githooks/doctor.sh || true")
    assert not _INVOCATION.search("见 `.githooks/doctor.sh` —— 体检这条链")
    assert not _INVOCATION.search("doctor.sh")


def test_the_detector_itself_still_distinguishes_a_copy() -> None:
    """前提校验:本票说的是「没人调」,不是「检测器坏了」。

    如果哪天拷贝判据本身没了,那就是另一个缺陷,不该被这张票的红掩盖 ——
    所以把前提也钉住,让两种失败在报错里分得开。
    """
    doctor = Path(".githooks/doctor.sh").read_text(encoding="utf-8")
    assert "hooks.d/$hook" in doctor, "doctor.sh 不再靠分发器判据识别拷贝 —— 那是另一个缺陷"
