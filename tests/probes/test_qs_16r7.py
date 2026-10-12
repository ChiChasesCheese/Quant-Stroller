"""八张票关在了一条从未合入的分支上(qs-16r7)。

ADR-0012 现在守两个方向:开票方向(open 缺陷票必须有探针)与 qs-1kwa 加的反方向(已关缺陷
票的探针不许仍 XFAIL)。**两道都抓不到这一类** —— 这些票根本没有探针,它的 close_reason 是
散文,而没有任何东西核验那段散文点名的交付物是否真的进了 main。

实测(2026-08-30,对 origin/main 验):

    git merge-base --is-ancestor 7844edcc origin/main ; echo $?   # -> 1(不是祖先)
    git branch -a --contains 7844edcc                            # -> 只有 origin/feat/scout-fanout-qs-i2c

commit ``7844edcc``(«feat(scout): fan-out pods + baseline readiness evidence»)加了约 1,500 行,
八张票在 2026-07-18/19 依据它被关闭,而它从未合入。qs-zadr 是同一形态的第九例(qs-1kwa 为它
立的票),所以这不是个案,是系统性的。

**判据为什么钉具体符号,而不是一条通用的「close_reason 必须可核验」闸**:后者我量过,三种
写法都不成立,数字记在这里以免下一个人重做一遍(对 374 张已关票):

* **路径 token**(``src/…py`` / ``tests/…py``):只命中 1 张,而且是**假阳性** ——
  qs-e1nu.11 的 close_reason 点名 ``src/quant/reports.py``,那正是它**自己**改名掉的旧路径。
  这八张一张都抓不到,因为它们点的是符号不是路径。
* **符号存在性**(snake_case / CamelCase token 在 HEAD 上有无定义):能抓到 8 张里的 6 张,
  但同时flag **101/374(27%)** —— ``GitHub``、``max_repairs``、``opening_qty``、
  ``data_contracts`` 这类散文里正当出现的参数名/目录名全中。**一道 27% 噪声的闸会被静音**,
  那就退化成 qs-ge8a 说的「一个从来答不出问题的检测器」。
* **commit/PR 号可达性**:近乎零噪声,但八张里只有 qs-16q 引了 PR 号。覆盖太窄。

所以本探针**不**假装自己是那道通用闸;它钉的是**这一次已经查实的事实**,红得具体、绿得明确:
一旦 ``origin/feat/scout-fanout-qs-i2c`` 按裁决合入(或八张票被重开),它就转绿。
通用闸的设计仍未解决 —— 见 qs-16r7 的 notes,那是本票剩下的部分。
"""

from __future__ import annotations

import subprocess

import pytest

#: close_reason 点名、且只存在于 origin/feat/scout-fanout-qs-i2c 的交付物。
#: 取「定义」而不是「出现」:``def``/``class``/模块文件名,散文里提到不算数。
_STRANDED_DELIVERABLES = {
    "qs-bc9": "rmt_denoise_cov",
    "qs-qst": "src/quant/experiment/tsbootstrap.py",
    "qs-9hf": "src/quant/alpha/clock_phase.py",
}


def _tracked_on_head() -> set[str]:
    out = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"], capture_output=True, text=True, check=True
    )
    return set(out.stdout.splitlines())


def _defined_on_head(symbol: str) -> bool:
    """HEAD 上是否**定义**了这个符号(不是散文里提到)。"""
    out = subprocess.run(
        # POSIX ERE 写法:\s / \b 是 GNU 扩展,macOS 的 git grep 不认(阳性对照会在 Mac 上恒红)
        [
            "git",
            "grep",
            "-qE",
            rf"^[[:space:]]*(def|class)[[:space:]]+{symbol}([^A-Za-z0-9_]|$)",
            "HEAD",
            "--",
            "src",
            "tests",
        ],
        capture_output=True,
        text=True,
    )
    return out.returncode == 0


def _missing() -> dict[str, str]:
    tracked = _tracked_on_head()
    bad: dict[str, str] = {}
    for ticket, deliverable in _STRANDED_DELIVERABLES.items():
        present = deliverable in tracked if "/" in deliverable else _defined_on_head(deliverable)
        if not present:
            bad[ticket] = deliverable
    return bad


@pytest.mark.xfail(
    strict=True,
    reason="qs-16r7: 八张票关在 origin/feat/scout-fanout-qs-i2c 上,该分支从未合入 main",
)
def test_closed_tickets_deliverables_are_actually_on_head() -> None:
    """一张票不许凭「我做了 X」关闭,而 X 只存在于一条没合入的分支上。"""
    bad = _missing()
    assert not bad, (
        "这些票已关闭,但 close_reason 点名的交付物在 HEAD 上不存在 —— "
        f"它们只在 origin/feat/scout-fanout-qs-i2c 上:{bad}"
    )


def test_positive_control_the_criterion_sees_things_that_do_exist() -> None:
    """阳性对照:同一套判据必须把**确实存在**的交付物判为存在。

    不做这条,上面那句可能因为 git 调用失败、或判据恒假而「红得毫无意义」——
    那正是这张票要消灭的形态。
    """
    assert "src/quant/probes.py" in _tracked_on_head(), "判据看不见一个确实存在的文件"
    assert _defined_on_head("audit_probes"), "判据看不见一个确实存在的定义"
    assert not _defined_on_head("qs16r7_symbol_that_never_existed"), "判据把不存在的符号判成存在"
