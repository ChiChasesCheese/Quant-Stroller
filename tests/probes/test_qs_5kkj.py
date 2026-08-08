"""npz 全球面板不是 survivorship-free,而 adapter 的 docstring 把这件假事实写成了规格(qs-5kkj)。

2026-08-02 实测 fornax `~/dataset/stock_data/us`(51 687 ticker x 16 778 日,1962→2026):
在有 >=250 个观测的 46 657 只里,**末次观测年份只有 6 个不同取值,而且全部 >=2021** ——
64 年历史里零退市记录。点名查证同样一边倒:ENRN(安然)/ LEH(雷曼)/ WCOM(世通)/
TWTR / ATVI / SIVB / FRC 一只都不在宇宙里。这份矩阵是「当前在市 ticker 快照 + 向前回填」,
幸存者偏差极重。

而 `NpzMatrixSource` 的 docstring 曾在四行里把 survivorship-free 写成**规格**
(`close_panel:120,124` / `ohlcv_panels:145,148`,外加 `fetch_bars:207` 一处同义的实现
注释)。根因是把「NaN 单元被保留、没有前向填充」读成了「退市的名字在矩阵里」—— 前者是
**填充规则**,后者是**覆盖范围**,两件不同的事。ADR-0012:文档描述意图、探针描述事实,
而**一个写进 docstring 的假属性是最不可能被复查的那种错误,因为文档告诉读者不用查**。

**本文件现在是绿的** —— 主张已修复(那四行改成了如实的 survivor-biased 警告),xfail 标记
随之摘掉。它留在仓里作永久回归守卫:任何人再把这条主张写回 adapter 或那三份 research 抄本,
这里立刻红(ADR-0012 第 3 条)。

偏差方向是让结果变好看,所以既有的 REJECT 仍然安全(甚至更死);危险的是任何正结果、
以及未来建立在这份面板上的横截面判决。

**探针钉的是假规格本身,不是数据。** 数据在借用服务器 fornax 上,CI 摸不到,所以「去问那
51 687 行」不是一个可以留在仓里的判据。可以留在仓里的判据是:adapter 的源码里还有没有这条
主张。修复 = 把话说对(而不是把词删掉)—— 所以检测器**必须放行**诚实的反向说法,
`test_the_detector_passes_an_honest_survivor_bias_warning_positive_control` 守的就是这一侧。

已知盲点(刻意留着):检测器是词法的,分不清「这是 survivorship-free」和「这**不是**
survivorship-free」。所以修复后的文案一律改说 delisting coverage / survivor-biased,不靠
否定句表达 —— 一个需要读者辨认否定词才不误读的警告,本来就不该这么写。
"""

from __future__ import annotations

import ast
import bisect
import re
from pathlib import Path

import quant.data.sources.npz_matrix_src as npz_matrix_src

#: 「这份数据不含幸存者偏差」的各种写法。刻意**不**匹配诚实的反向说法(`survivor-biased` /
#: `survivorship bias is severe`)—— 一个连「幸存者偏差」四个字都不许出现的检测器,只能靠
#: 删词来满足,而删词恰好销毁的是这次修复要留下的那句警告。
_CLAIM = re.compile(
    r"""
      \bsurvivor(?:ship)?[\s_-]*(?:bias[\s_-]*)?free\b   # survivorship-free / survivorship bias free
    | \b(?:no|zero|free\s+of|without)\s+survivorship\s+bias\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

_ADAPTER = Path(npz_matrix_src.__file__)
_REPO = _ADAPTER.parents[4]  # src/quant/data/sources/<file> -> 仓根
#: 同一条主张的另外三份抄本 —— 它们描述的是同一批 npz 矩阵:缓存的说明、生成缓存的脚本、
#: 以及一个直接吃这些矩阵的横截面实验。
_NOTES = (
    _REPO / "research" / "fornax_data_cache.md",
    _REPO / "research" / "fornax_data_prep.py",
    _REPO / "research" / "intl_cross_section_e2e.py",
)


def claim_lines(text: str) -> list[str]:
    """凡是断言「无幸存者偏差」的行(原样返回,失败信息因此直接可读)。

    匹配跑在**整段文本**上而不是逐行 —— `intl_cross_section_e2e.py:7` 恰好把
    ``survivorship-\\nfree`` 断在行尾,逐行的检测器会漏掉它**而且看起来完全正常**。
    这条不是假想:本探针第一版就是逐行的,它对那份文件报了「干净」。
    """
    text = text.replace("\r\n", "\n")
    lines = text.splitlines()
    starts: list[int] = []
    pos = 0
    for line in lines:  # 每行首字符的全文偏移 —— 把跨行的匹配映射回它开始的那一行
        starts.append(pos)
        pos += len(line) + 1
    out: list[str] = []
    for m in _CLAIM.finditer(text):
        line = lines[bisect.bisect_right(starts, m.start()) - 1].strip()
        if line not in out:
            out.append(line)
    return out


def docstring_claims(source: str) -> list[str]:
    """`"<对象名>: <行>"` —— 只看 **docstring**,不看注释。

    用 AST 而不是把整个文件当纯文本:docstring 是**规格**(它告诉调用方这份数据是什么),
    实现注释只是旁白。两者严重度不同,分开报才看得出该修哪一处。
    """
    out: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        doc = ast.get_docstring(node)
        if doc is None:
            continue
        name = "<module>" if isinstance(node, ast.Module) else node.name
        out += [f"{name}: {line}" for line in claim_lines(doc)]
    return out


def test_the_adapter_does_not_promise_a_survivorship_free_panel() -> None:
    """核心契约:adapter 的 docstring 只许描述它**真的**提供的东西。

    `fetch_bars` 里那处注释一并钉住 —— 它把 NaN pad 当成 survivorship-free 的证据,
    是同一个推理错误的实现层副本,留着它下一个读者还会照抄一遍。
    """
    source = _ADAPTER.read_text(encoding="utf-8")

    assert docstring_claims(source) == []
    assert claim_lines(source) == []


def test_the_research_notes_do_not_repeat_the_claim() -> None:
    """这条主张一共有四份抄本(adapter + 这三份 research 文件),描述的是同一批矩阵。

    只改 adapter 会留下三处仍然看着可信的假证 —— 而读缓存说明的人未必会去读 adapter。
    """
    repeated = {p.name: claim_lines(p.read_text(encoding="utf-8")) for p in _NOTES}

    assert repeated == {p.name: [] for p in _NOTES}


def test_the_detector_reports_a_fake_survivorship_free_docstring_positive_control() -> None:
    """阳性对照:给它一段**已知**带主张的 docstring,它必须响。

    没有这一条,上面两条红只能说明「读到的文本里没匹配上」,而那也可能是因为正则从来就不
    可能匹配任何东西 —— 那样探针会一直在量别的东西(qs-ge8a 的教训)。
    """
    fake = '''
def close_panel() -> None:
    """Cleaned, survivorship-free (dates x tickers) adjusted-close panel.

    NaN cells before listing / after delisting are preserved, not filled — survivorship-free
    by construction.
    """
'''

    found = docstring_claims(fake)

    assert len(found) == 2
    assert all(f.startswith("close_panel: ") for f in found)


def test_the_detector_passes_an_honest_survivor_bias_warning_positive_control() -> None:
    """第二个阳性对照,守的是**能变绿**这一侧:检测器不是「见 survivor 就拒」。

    修复要写进去的是一句更长的警告,里面必然出现「幸存者偏差」这个词组。若检测器连它也报,
    那么唯一能让探针变绿的做法就是把话删干净 —— 而那正好销毁本次修复的全部价值。
    """
    honest = '''
def close_panel() -> None:
    """Current-listings snapshot, heavily survivor-biased.

    The ticker list is today's live universe back-filled through history: survivorship bias is
    severe (delisted names such as ENRN / LEH / WCOM are simply absent). Usable for hedge legs
    and mechanism prototypes; not for cross-sectional stock-selection verdicts.
    """
'''

    assert docstring_claims(honest) == []
    assert claim_lines(honest) == []


def test_the_detector_catches_a_claim_wrapped_across_a_line_break_positive_control() -> None:
    """第三个阳性对照,守的是本探针**自己踩过的坑**。

    `intl_cross_section_e2e.py:7` 把这条主张断成 ``survivorship-`` / ``free:`` 两行。逐行
    检测器对它报「干净」—— 一个漏检,而它长得跟真的通过一模一样。这条把那个形状钉死。
    """
    wrapped = "on the fornax global .npz matrices (survivorship-\nfree: delisted names are kept)."

    assert claim_lines(wrapped) == ["on the fornax global .npz matrices (survivorship-"]


def test_the_detector_separates_a_docstring_from_a_comment_positive_control() -> None:
    """第四个阳性对照,钉住两条断言**量的不是同一件事**:AST 那层只认 docstring。"""
    comment_only = "def f() -> None:\n    # a survivorship-free matrix pads with NaN\n    pass\n"

    assert docstring_claims(comment_only) == []
    assert claim_lines(comment_only) == ["# a survivorship-free matrix pads with NaN"]
