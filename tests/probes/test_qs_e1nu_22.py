"""qs-e1nu.22 · 探针闸自身的两条缺口 —— 它守着每一张缺陷票,没有人守着它。

两条都来自 qs-e1nu.19(PR #642)的实测,都是 ADR-0012 基础设施本身的洞:

1. **`probe_path` 装不下带点号的票 id。** 它只把 ``-`` 换成 ``_``,于是 ``qs-e1nu.19`` 映射到
   ``test_qs_e1nu.19.py`` —— pytest 按 basename 推模块名再 ``import_module``,``test_qs_e1nu.19``
   会被当成「包 ``test_qs_e1nu`` 下的模块 ``19``」,实测 ``ModuleNotFoundError``。
   今天无害(闸只门 ``bug`` 型票,而带点号的 id 目前都是 ``task``),但它是一颗定时哑弹:
   哪天出现一张带点号的**缺陷**票,这道闸会一边报 ``missing``、一边要求一个
   **装不进 pytest 的文件名** —— 唯一的出路是绕过闸。
   人手写出来的先例(``tests/probes/test_qs_e1nu_19.py``)早就把点号写成了下划线,
   所以修复的方向是**让代码追上先例**,而不是反过来。

2. **`Skipped` 逃逸让一条探针静默变哑。** ``strict=True`` 的 xfail 只裁决两种结局:
   红(吸收)和绿(XPASS,逼你收尾)。**``skipped`` 是它唯一不管的那一种** ——
   一条会把自己变成 skip 的探针,在 CI 上永远是一行安静的绿。而 ``Skipped`` 继承的是
   ``BaseException`` 不是 ``Exception``,``pytest.raises(SomeError)`` 拦不住它:
   qs-e1nu.19 的探针体里正是这个形状(见那个文件 141-148 行的就地翻译)。
   现有的 ``_probe_shape`` 只查 AST 上的 xfail 形状,对「会自己变 skip」一无所知 ——
   qs-ge8a 的失败模式(一个从来没有能力答对的探测器)换了身衣服又回来了。

两条的共同点:闸看起来是绿的,而它守的东西已经不在了。
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from quant.probes import audit_probes, probe_path

_REPO_ROOT = Path(__file__).resolve().parents[2]

# 一个形状合规的探针:有 strict xfail 的主张,也有阳性对照。下面每一个「哑探针」样本都在它
# 之上只改一处 —— 于是闸若报出问题,报的一定是那一处,而不是别的形状缺陷。
_WELL_FORMED = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# 哑探针样本一:裸捕 `BaseException`。探针的裁决本身就是 `BaseException` ——
# `Skipped` 和 `pytest.fail()` 抛的 `Failed` 都不是 `Exception` 的子类。
# 一个吞掉 BaseException 的对照从此不可能红,而阳性对照的全部意义就是「它真的会响」。
_SWALLOWS_BASEEXCEPTION = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    try:
        assert False
    except BaseException:
        pass
"""

# 哑探针样本二:模块级 skip。整个文件一次性消失 —— 主张、对照,全都不再执行,
# 而闸读 AST 时看到的仍是一个形状完美的探针。
_MODULE_LEVEL_SKIP = """
import pytest

pytest.skip("需要 fornax 数据面", allow_module_level=True)

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# 哑探针样本三:`skipif` 压在主张头上。skip 先于 xfail 结算,于是这条主张在缺少某个
# 环境变量的机器上**根本不被裁决** —— 而 CI 恰好就是那台机器。
_SKIPIF_ON_THE_CLAIM = """
import os
import pytest

@pytest.mark.skipif(not os.environ.get("EODHD_API_KEY"), reason="没 key")
@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# 哑探针样本四:主张体里自己调 `pytest.skip()`。一条在运行时判定「我今天跑不了」的探针,
# 等于一条不需要任何人签字的永久豁免。
_SKIP_INSIDE_THE_CLAIM = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    if not _fixture_available():
        pytest.skip("装不上")
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_DUMB_PROBES = {
    "swallows-baseexception": _SWALLOWS_BASEEXCEPTION,
    "module-level-skip": _MODULE_LEVEL_SKIP,
    "skipif-on-the-claim": _SKIPIF_ON_THE_CLAIM,
    "skip-inside-the-claim": _SKIP_INSIDE_THE_CLAIM,
}


def _repo_with_one_open_bug(tmp_path: Path, ticket: str) -> Path:
    """一个只有票据镜像的最小仓 —— 闸在没有 ``bd`` 时读它,测试于是不依赖开发机状态。"""
    d = tmp_path / "repo"
    (d / "research" / "backlog").mkdir(parents=True)
    (d / "research" / "backlog" / "tickets.jsonl").write_text(
        f'{{"id": "{ticket}", "issue_type": "bug", "status": "open", "title": "{ticket}"}}',
        encoding="utf-8",
    )
    (d / "tests" / "probes").mkdir(parents=True)
    return d


# --------------------------------------------------------------------------------------
# 主张一:带点号的票 id 必须映射到一个 pytest 装得下的文件名
# --------------------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True, reason="qs-e1nu.22: probe_path 只归一 '-',带点号 id 映射出收集不了的文件名"
)
def test_a_dotted_ticket_id_maps_to_an_importable_filename() -> None:
    """判据用 ``stem.isidentifier()``,因为那**就是** pytest 的要求(见下方阳性对照):
    默认 import 模式按 basename 推模块名,而模块名里的点号是包分隔符,不是字符。"""
    assert probe_path("qs-x.1").stem.isidentifier(), (
        f"probe_path 产出 {probe_path('qs-x.1').name} —— pytest 收集不了这个文件名"
    )


@pytest.mark.xfail(strict=True, reason="qs-e1nu.22: 探针在下划线命名的位置上,闸仍报 missing")
def test_the_gate_finds_the_probe_a_dotted_ticket_already_has(tmp_path: Path) -> None:
    """倒推兼容:``missing`` 的判定必须认得**已经存在**的下划线命名。

    修 ``probe_path`` 而不同时对齐 ``audit_probes``,会造出比现状更坏的局面:探针写好了、
    躺在人手先例的位置上,闸却仍报「缺探针」—— 一道对已完成的工作常亮的闸,读者只会学会忽略它。
    """
    r = _repo_with_one_open_bug(tmp_path, "qs-x.1")
    (r / "tests" / "probes" / "test_qs_x_1.py").write_text(_WELL_FORMED, encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "missing" not in kinds, "探针就在下划线命名的位置上,闸却说它不存在"


@pytest.mark.xfail(
    strict=True, reason="qs-e1nu.22: probe_path('qs-e1nu.19') 算出的不是仓里真实存在的那个文件"
)
def test_the_dotted_precedent_maps_onto_the_file_the_repo_actually_has() -> None:
    """最硬的一条:仓里**真实存在**的先例文件必须正是 ``probe_path`` 算出来的那个。

    ``tests/probes/test_qs_e1nu_19.py`` 是人手在这条规矩之前写下的,它把点号写成了下划线。
    钉住它 = 钉住「代码追上先例」这个方向 —— 任何别的归一化(删点号、换连字符)都会
    让这条红,而那正是该停下来的时刻。
    """
    precedent = _REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_19.py"
    assert precedent.is_file(), "先例文件不在了 —— 这条断言失去了锚点,请先确认它去了哪"

    assert probe_path("qs-e1nu.19", root=_REPO_ROOT) == precedent


# --------------------------------------------------------------------------------------
# 主张二:会把自己变成 skip 的探针必须被闸报出来
# --------------------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True, reason="qs-e1nu.22: _probe_shape 只查 xfail 形状,抓不到会自己变 skip 的哑探针"
)
@pytest.mark.parametrize("shape", sorted(_DUMB_PROBES), ids=sorted(_DUMB_PROBES))
def test_the_gate_reports_a_probe_that_can_silence_itself(shape: str, tmp_path: Path) -> None:
    """四种形状,一个共同结局:探针的结局变成 ``skipped``,而 strict xfail 不管这一种。

    现有 ``_probe_shape`` 只问「有没有 strict xfail 的主张 / 有没有阳性对照」,
    这四个样本对这两问全部答「有」—— 它们在今天的闸下是满分探针。
    """
    r = _repo_with_one_open_bug(tmp_path, "qs-aaa")
    probe_path("qs-aaa", root=r).write_text(_DUMB_PROBES[shape], encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "silent-skip" in kinds, f"{shape}:一条会自己变 skip 的探针被闸判成了合格"


# --------------------------------------------------------------------------------------
# 阳性对照
# --------------------------------------------------------------------------------------


def test_a_dotted_module_name_is_really_unimportable_positive_control(tmp_path: Path) -> None:
    """检测器真的会响 —— 而且响的是**真的那件事**,不是我对 pytest 的想象。

    这里复现的正是 pytest 默认 import 模式做的那一步:拿 basename 当模块名 ``import_module``。
    ``isidentifier()`` 之所以是对的判据,理由就在这条断言里。
    """
    (tmp_path / "test_dotted.1.py").write_text(
        "def test_x() -> None:\n    pass\n", encoding="utf-8"
    )
    sys.path.insert(0, str(tmp_path))
    try:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module("test_dotted.1")
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("test_dotted", None)


def test_a_dot_free_ticket_id_maps_unchanged_positive_control() -> None:
    """钉住修复**不许**碰的那一侧:仓里 17 个既有探针文件名全部由不含点号的 id 映射而来,
    归一化多认一个字符不能顺手改掉它们中的任何一个。"""
    assert (
        probe_path("qs-aaa", root=_REPO_ROOT) == _REPO_ROOT / "tests" / "probes" / "test_qs_aaa.py"
    )

    on_disk = sorted(p.name for p in (_REPO_ROOT / "tests" / "probes").glob("test_*.py"))
    assert on_disk, "探针目录空了 —— 下面那条断言会变成空真"
    assert all(Path(name).stem.isidentifier() for name in on_disk), on_disk


def test_the_most_skip_entangled_real_probe_is_not_flagged_positive_control(tmp_path: Path) -> None:
    """假阳性方向的对照,用仓里**最纠缠 skip 的那个真探针**当样本。

    ``test_qs_e1nu_19.py`` 里有 ``except pytest.skip.Exception`` 的就地翻译、四处
    ``pytest.raises(pytest.skip.Exception)``、还有一条直接断言 ``Skipped`` 的继承关系 ——
    它是**正确处理** Skipped 的范本。新判据若把它判成哑探针,那这道闸的第一个受害者
    就是仓里唯一一份写对了的先例。

    它自己的 xfail 已随 qs-e1nu.19 的修复摘除(主张转绿了),所以 ``no-claim`` 是预期内的;
    唯独 ``silent-skip`` 不许出现。
    """
    source = (_REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_19.py").read_text(encoding="utf-8")
    r = _repo_with_one_open_bug(tmp_path, "qs-aaa")
    probe_path("qs-aaa", root=r).write_text(source, encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds <= {"no-claim"}, f"合规探针被误报:{sorted(kinds)}"
