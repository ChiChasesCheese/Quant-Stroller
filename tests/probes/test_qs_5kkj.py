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
随之摘掉。它留在仓里作永久回归守卫:任何人再把这条主张写回 adapter 或 `_NOTES` 里的任一
消费方抄本,这里立刻红(ADR-0012 第 3 条)。

守卫是**双向**的:既禁止假话回来(`claim_lines`),也要求真话留着
(`carries_bias_warning`)—— 因为这个缺陷活了几个月靠的不是有人写错,是没人被告知,而
**沉默的 docstring 和骗人的 docstring 对读者是同一件事**。

偏差方向是让结果变好看,所以既有的 REJECT 仍然安全(甚至更死);危险的是任何正结果、
以及未来建立在这份面板上的横截面判决。

**探针钉的是假规格本身,不是数据。** 数据在借用服务器 fornax 上,CI 摸不到,所以「去问那
51 687 行」不是一个可以留在仓里的判据。可以留在仓里的判据是:adapter 的源码里还有没有这条
主张。修复 = 把话说对(而不是把词删掉)—— 所以检测器**必须放行**诚实的反向说法,
`test_the_detector_passes_an_honest_survivor_bias_warning_positive_control` 守的就是这一侧。

已知盲点(刻意留着):检测器是词法的,分不清「这是 survivorship-free」和「这**不是**
survivorship-free」。所以修复后的文案一律改说 delisting coverage / survivor-biased,不靠
否定句表达 —— 一个需要读者辨认否定词才不误读的警告,本来就不该这么写。

下面的阳性对照用**语义标签**(「检测器会响吗」「闸能变绿吗」…)而不是序号。原本是序号,
中途插入一条就错位成了「第三个 → 第五个」—— 序号把**位置**这个事实抄进散文,而任何一次
插入或重排都会静默地把它变成假话。这正是本票在修的毛病的微缩版,所以这里不留那种东西。
**请不要好心把序号加回来。**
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
#: 同一条主张的另外四份抄本 —— 全都在描述**这批 npz 矩阵**:缓存的说明、生成缓存的脚本、
#: 一个直接吃这些矩阵的横截面实验、以及 qlib 挖掘配方(它经 stage_close_panel →
#: research/data_cache/us_close.parquet 吃的正是 fornax_data_prep 写出的那张 3000 名面板)。
#:
#: **这份清单是白名单,不是「扫全仓」—— 请不要好心改成后者。** 实测(2026-08-08,本探针的
#: 检测器跑遍 .py/.md/.yaml/.tsv/.json,排除 .git/.venv/node_modules/research/logs):全仓
#: 命中 **74 个文件、127 行**,而其中绝大多数是**合法**主张 —— EODHD 的 SP500 PIT 面板和
#: CN 的 PIT 成分宇宙**确实**含退市名,说它们 survivorship-free 是对的。把闸改成全仓扫会
#: 立刻常亮,而一道常亮的闸等于没有闸(qs-pfpf 的学费)。要扩的是这份清单本身:**任何新的
#: npz 面板消费方都要加进来**。
#:
#: `quant/data/crossasset.py` 是按这条规矩加进来的(qs-e1nu.17):它的 `global_equity_panel` /
#: `fx_panel` / `crypto_panel` 绕开 `NpzMatrixSource` 读**同一批** npz,当时 docstring 零警示
#: —— 沉默,所以本白名单的「假主张」那一侧对它一直是绿的,而读者照样什么都不知道。补上警示
#: 之后它才有资格进来:从此这条闸对它两侧都管用。
_NOTES = (
    _REPO / "research" / "fornax_data_cache.md",
    _REPO / "research" / "fornax_data_prep.py",
    _REPO / "research" / "intl_cross_section_e2e.py",
    _REPO / "qlib_lab" / "configs" / "us_dev25_demo.yaml",
    _REPO / "src" / "quant" / "data" / "crossasset.py",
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


def carries_bias_warning(source: str) -> bool:
    """adapter 的类 docstring 有没有**明确**告诉读者这份宇宙是幸存者偏差的。

    与 :func:`claim_lines` 相反的一半:那边问「假话没了吗」,这边问「真话在吗」。

    大小写不敏感 —— 一句合规的警告完全可能以 ``Survivor-biased`` 开头(句首),而一道会因为
    首字母大写就报「警告不见了」的闸,制造的是假红。这个坑是被自己的阳性对照抓出来的。
    """
    doc = ""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == "NpzMatrixSource":
            doc = (ast.get_docstring(node) or "").lower()
    return "survivor-biased" in doc and "qs-5kkj" in doc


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


def test_the_adapter_still_carries_an_explicit_survivor_bias_warning() -> None:
    """反向的一半:光是「假话没了」不够,**真话必须在**。

    这个缺陷活了几个月,靠的不是有人写错,是没人被告知 —— 对读者而言,**沉默的 docstring
    和骗人的 docstring 是同一件事**。而上面那两条只要求主张消失:把整段警告删干净它们照样
    绿。这条堵的就是那条路,也是本探针唯一一条「必须存在」而非「必须不存在」的断言。
    """
    assert carries_bias_warning(_ADAPTER.read_text(encoding="utf-8"))


def test_the_research_notes_do_not_repeat_the_claim() -> None:
    """`_NOTES` 里每一份消费方描述的都是同一批矩阵,谁都不许再说那句假话。

    只改 adapter 会留下一批仍然看着可信的假证 —— 而读缓存说明、照着 qlib 配方跑挖掘、或者
    直接调 `crossasset` 三个 loader 的人,未必会去读 adapter。

    **刻意不在这里写抄本总数。** 清单是要随新消费方增长的(qs-e1nu.17 就加了一份),而一个
    抄进散文的计数会在下一次增长时静默变成假话 —— 正是本票在修的那种毛病。数量看
    `_NOTES` 本身。
    """
    repeated = {p.name: claim_lines(p.read_text(encoding="utf-8")) for p in _NOTES}

    assert repeated == {p.name: [] for p in _NOTES}


def test_the_detector_reports_a_fake_survivorship_free_docstring_positive_control() -> None:
    """阳性对照(**检测器会响吗**):给它一段**已知**带主张的 docstring,它必须响。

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
    """阳性对照(**闸能变绿吗**):检测器不是「见 survivor 就拒」。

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
    """阳性对照(**跨行漏检**):守的是本探针自己踩过的坑。

    `intl_cross_section_e2e.py:7` 把这条主张断成 ``survivorship-`` / ``free:`` 两行。逐行
    检测器对它报「干净」—— 一个漏检,而它长得跟真的通过一模一样。这条把那个形状钉死。
    """
    wrapped = "on the fornax global .npz matrices (survivorship-\nfree: delisted names are kept)."

    assert claim_lines(wrapped) == ["on the fornax global .npz matrices (survivorship-"]


def test_the_silence_check_fires_on_a_stripped_docstring_positive_control() -> None:
    """阳性对照(**文档沉默**):配 `..._still_carries_an_explicit_survivor_bias_warning`,两侧都验。

    警告在 → True;换成一句人畜无害的介绍 → False;整个 docstring 没了 → False。
    只验 True 那一侧的话,一个恒真的检查看起来和一道真闸一模一样。
    """
    loud = 'class NpzMatrixSource:\n    """Survivor-biased snapshot universe; see qs-5kkj."""\n'
    bland = 'class NpzMatrixSource:\n    """One fornax .npz market dir behind the bars."""\n'
    half = 'class NpzMatrixSource:\n    """Survivor-biased, but no ticket reference."""\n'

    assert carries_bias_warning(loud)
    assert not carries_bias_warning(bland)
    assert not carries_bias_warning(half)
    assert not carries_bias_warning("class NpzMatrixSource:\n    pass\n")


def test_the_detector_separates_a_docstring_from_a_comment_positive_control() -> None:
    """阳性对照(**两条断言量的不是同一件事**):AST 那层只认 docstring,不认注释。"""
    comment_only = "def f() -> None:\n    # a survivorship-free matrix pads with NaN\n    pass\n"

    assert docstring_claims(comment_only) == []
    assert claim_lines(comment_only) == ["# a survivorship-free matrix pads with NaN"]
