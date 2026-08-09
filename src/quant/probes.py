"""缺陷主张必须携带可执行的证伪探针 —— 仓库级机制(ADR-0012)。

一次架构评审产出的 8 条主张里,**3 条被证伪、2 条被修正** —— 62% 需要改。每一条被证伪的
主张都离一次廉价的证伪检查只差一步:「A股宇宙有幸存者偏差」只需要拿一只已知退市股看它的行
长什么样;「is_st 未来日期导致前视」只需要读一眼消费方有没有裁剪。失败模式不是判断力,
而是**在跑那一步之前就先报了**。而没有长期记忆时它会反复发生:同一个"缺陷"被重新发现、
重新立票,即使它早已在别处被解决或裁定过。

本模块把 ADR-0012 的规矩变成机器可查的东西:

    一条没有可执行探针的缺陷主张是假设,不是发现。

## 探针长什么样

``tests/probes/test_<ticket>.py``,里面两样都要有:

1. **主张本身** —— 至少一个 ``@pytest.mark.xfail(strict=True)`` 的测试。缺陷还在时它红,
   xfail 把它记成"预期的红";缺陷被修好时它转绿,而 ``strict=True`` 让**意外通过本身成为失败**,
   逼你回来删标记、关票。**探针因此同时是主张、验收判据和永久的回归守卫。**
2. **阳性对照** —— 一个函数名含 ``positive_control`` 的普通测试,证明这个探针的**探测器真的会响**。
   没有它,探针可能在量别的东西:qs-ge8a 那条用 ``max(date)`` 量一个按完整日历填充的档案,
   它**从来没有能力答对**,而它看起来完全正常。

## 为什么 strict xfail 是对的原语

它让三件事同时成立,而且不需要任何人记得去做:立票时 CI 是绿的(主张已记录且可执行)、
修好时 CI 变红(强制收尾)、伪造的缺陷立刻 XPASS(写不出红探针就证明不了缺陷存在)。

## 边界(刻意不做的)

不覆盖 refactor。"行为不变"的可执行形式是 characterization test,形状不同,而且**无法从 diff
可靠判断一次改动是不是 refactor** —— 强上会造出一道不可执行或恒红的闸。一道对所有在建工作
常亮的闸等于没有闸(这条学费在 qs-pfpf 的白名单设计里已经付过)。
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

#: 探针住在哪。一个票一个文件,便于 grep、便于随票删除。
PROBE_DIR = Path("tests/probes")
#: 阳性对照的识别方式:函数名里含这个词。约定优于配置——一个需要注册表的约定没人会用。
POSITIVE_CONTROL_MARKER = "positive_control"

#: 文件名就是模块名,模块名必须是合法标识符 —— 见 :func:`probe_path`。
_IDENTIFIER_UNSAFE = re.compile(r"[^0-9A-Za-z_]")

#: 探针文件里不许调用的东西。一条在运行时判定「我今天跑不了」的探针,等于一条不需要任何人
#: 签字的永久豁免 —— 它报的绿与「查过了,没问题」在 CI 上长得一模一样。
_FORBIDDEN_CALLS: frozenset[str] = frozenset(
    {"pytest.skip", "pytest.importorskip", "pytest.skip.Exception"}
)
#: 同一条纪律的标记形式。skip 先于 xfail 结算 —— 压在主张头上的 skipif 让主张**根本不被裁决**。
_FORBIDDEN_MARKS: frozenset[str] = frozenset({"pytest.mark.skip", "pytest.mark.skipif"})

#: 本机制落地(2026-08-01)时已经存在、尚未补探针的缺陷票。**只能变短**:一张已经有探针
#: 的票留在这里会被 :func:`audit_probes` 自己报出来 —— 一条陈旧的豁免正是下一次遗漏的
#: 藏身处。落地当天有 11 张;同一轮把 v0.8 评审的每一条都补上探针后清空。
#: **保留这个常量**:下一次批量迁移(比如给 task/feature 也要探针)还需要同一个形状,
#: 而重新发明一个只减不增的白名单比留着一个空的更容易出错。
LEGACY_UNPROBED_BUGS: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ProbeGap:
    """一条缺陷主张与它的探针之间的落差。"""

    ticket: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.ticket}: {self.detail}"


def probe_path(ticket: str, *, root: Path | str = ".") -> Path:
    """票 id → 它的探针文件。

    **文件名就是模块名。** pytest 默认 import 模式拿 basename 去 ``import_module``,所以 stem
    必须是合法 Python 标识符:点号在模块名里是包分隔符而不是字符,``test_qs_e1nu.19`` 会被读成
    「包 ``test_qs_e1nu`` 下的模块 ``19``」,实测 ``ModuleNotFoundError``。因此这里把标识符以外的
    字符**一律**归一成 ``_``,而不只是连字符(qs-e1nu.22)。

    这与人手写下的先例一致 —— ``qs-e1nu.19`` 的探针从第一天起就叫 ``test_qs_e1nu_19.py``。
    方向是**让代码追上先例**:反过来(承认带点号的文件名)会让闸要求一个 pytest 装不进去的
    文件,而那时唯一的出路是绕过闸。

    归一是**多对一**的:``qs-x.1`` 与 ``qs-x-1`` 落到同一个文件。bd 的子票编号(``.n``)与 slug
    里的连字符实际撞不上,真撞上时两张票会共用一个探针 —— 记在这里当已知边界,不值得为它
    加一层注册表。
    """
    return Path(root) / PROBE_DIR / f"test_{_IDENTIFIER_UNSAFE.sub('_', ticket)}.py"


def open_bug_tickets(*, root: Path | str = ".") -> list[str]:
    """开放的缺陷票 —— 有 ``bd`` 就读 live,没有就回落已提交的镜像。

    与文档站看板同一套取数策略(``mkdocs_hooks/live_research.py``):开发机上立票当场生效,
    云端 CI 只有镜像也能跑。滞后的镜像会让新票晚一个刷新周期才被门到,这是**刻意**的取舍 ——
    另一头是 CI 依赖一个它装不了的二进制。
    """
    if shutil.which("bd"):
        try:
            out = subprocess.run(
                ["bd", "list", "--status", "open", "--json"],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
                cwd=str(root),
            ).stdout
            rows = json.loads(out)
            return sorted(
                str(r["id"]) for r in rows if str(r.get("issue_type", "")).lower() == "bug"
            )
        except (subprocess.SubprocessError, ValueError, KeyError, OSError):
            pass  # bd 在但答不了 -> 用镜像,而不是把闸变成"没意见"
    mirror = Path(root) / "research" / "backlog" / "tickets.jsonl"
    if not mirror.is_file():
        return []
    out_ids: list[str] = []
    for line in mirror.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if str(r.get("issue_type", "")).lower() == "bug" and str(r.get("status", "")) == "open":
            out_ids.append(str(r["id"]))
    return sorted(out_ids)


@dataclass(frozen=True, slots=True)
class ProbeShape:
    """一个探针文件的静态形状 —— 三个正交的问题。

    ``has_claim`` / ``has_control``:它在断言吗?它的探测器真的会响吗?
    ``silent_skips``:它会不会把自己变哑?每一条都是一句人话,说清那一行为什么让探针失声。
    """

    has_claim: bool
    has_control: bool
    silent_skips: tuple[str, ...] = ()


def _caught_names(handler: ast.ExceptHandler) -> list[str]:
    if handler.type is None:
        return ["<裸 except>"]
    items = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return [ast.unparse(i) for i in items]


def _swallows_the_verdict(caught: str) -> bool:
    """这个 ``except`` 会不会把探针自己的裁决一起吃掉。"""
    return caught == "<裸 except>" or caught.rsplit(".", 1)[-1] == "BaseException"


def probe_shape(path: Path) -> ProbeShape:
    """读一个探针文件,回答那三个问题。用 AST,不用正则 —— 注释里提到 ``xfail`` 的文件在本仓
    已经有好几个,正则会把它们误判成有探针。

    **``silent_skips`` 的判据从哪来。** ``xfail(strict=True)`` 只裁决两种结局:红(被吸收)
    与绿(XPASS,逼你回来收尾)。``skipped`` 是它**唯一不管的那一种** —— 一条把自己变成 skip
    的探针在 CI 上永远是一行安静的绿,和「查过了、没问题」长得一模一样。所以判据要抓的不是
    「文件里有没有 skip」,而是两件事:**结局能不能变成 skipped**,以及**探针的裁决能不能被吞掉**。
    据此三条:

    * ``except BaseException`` / 裸 ``except`` —— 探针的裁决本身就走 ``BaseException``:
      ``Skipped`` 和 ``pytest.fail()`` 抛的 ``Failed`` 都不是 ``Exception`` 的子类。吞掉它,
      要么造出一个**不可能红的阳性对照**(qs-ge8a 的失败模式:探测器从来没有能力答对),
      要么吃掉别人写好的「把逃出来的 skip 就地翻译成失败」那一步(qs-e1nu.19 的写法)。
      要拦就点名你拦的那个异常 —— 没有任何一次是真的想拦下 ``BaseException``。
    * ``pytest.skip()`` / ``pytest.importorskip()`` / ``raise pytest.skip.Exception`` ——
      skip 从**探针文件自己**出发的全部入口。模块级的那一个最狠:整个文件一次性消失,
      主张和对照一起没了,而 AST 上它看起来仍是一个形状完美的探针。跑不了要**红**,不要 skip。
    * ``pytest.mark.skip`` / ``skipif`` —— skip 先于 xfail 结算,主张在条件不满足的机器上
      **根本不被裁决**,而 CI 恰恰常常就是那台机器。

    **它抓不到的**(写在这里,因为一道自以为全覆盖的闸比没有闸更危险):``Skipped`` 由
    被调用的**生产代码**抛出、穿过 ``pytest.raises``(它只拦 ``Exception``)逃出探针体 ——
    qs-e1nu.19 实测的正是这一种,静态不可见。那一半由 ``tests/probes/conftest.py`` 的结局守卫
    补上(:func:`silent_skip_verdict`)。两者合起来才等于「哑探针会被抓」:
    **文件里写得出来的形状归 AST,跑出来才知道的归结局。**
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ProbeShape(False, False, ())
    has_claim = has_control = False
    silent: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            for caught in _caught_names(node):
                if _swallows_the_verdict(caught):
                    silent.append(
                        (
                            node.lineno,
                            f"L{node.lineno} 捕 {caught}:Skipped 与 pytest.fail() 的 Failed 都继承 "
                            "BaseException —— 吞掉它就吞掉了探针自己的裁决;点名你要拦的那个异常",
                        )
                    )
        elif isinstance(node, ast.Call) and ast.unparse(node.func) in _FORBIDDEN_CALLS:
            called = ast.unparse(node.func)
            silent.append(
                (
                    node.lineno,
                    f"L{node.lineno} 调用 {called}():一条能判定「我今天跑不了」的探针 = "
                    "一条不需要任何人签字的永久豁免;跑不了要红,不要 skip",
                )
            )
        elif isinstance(node, ast.Attribute) and ast.unparse(node) in _FORBIDDEN_MARKS:
            silent.append(
                (
                    node.lineno,
                    f"L{node.lineno} {ast.unparse(node)}:skip 先于 xfail 结算 —— 主张在条件不满足的"
                    "机器上根本不被裁决,而 CI 常常就是那台机器",
                )
            )
        elif isinstance(node, ast.FunctionDef):
            if POSITIVE_CONTROL_MARKER in node.name:
                has_control = True
            for dec in node.decorator_list:
                call = dec if isinstance(dec, ast.Call) else None
                target = call.func if call else dec
                if "xfail" not in ast.unparse(target):
                    continue
                strict = any(
                    kw.arg == "strict" and getattr(kw.value, "value", None) is True
                    for kw in (call.keywords if call else [])
                )
                if strict:
                    has_claim = True
    return ProbeShape(has_claim, has_control, tuple(msg for _, msg in sorted(silent)))


def silent_skip_verdict(nodeid: str, detail: str) -> str:
    """一条探针把自己报成 ``skipped`` 时该说的话 —— ``tests/probes/conftest.py`` 用它。

    这是 :func:`probe_shape` 抓不到的那一半:``Skipped`` 由被调用的生产代码抛出,
    穿过 ``pytest.raises``(只拦 ``Exception``)逃出探针体。静态上看不见,结局上看得见 ——
    所以在结局层面拦:探针的结局只允许 passed / failed / xfailed。
    """
    return (
        f"探针把自己报成了 skipped:{nodeid}\n"
        f"  原因:{detail}\n"
        "  一条会变 skip 的探针是哑探针(ADR-0012 / qs-e1nu.22):strict xfail 裁决红与绿,\n"
        "  skipped 是它唯一不管的那一种,于是这条主张从此永远是一行安静的绿。\n"
        "  Skipped 继承 BaseException,pytest.raises 拦不住 —— 若它是被调用方抛出来的,\n"
        "  照 qs-e1nu.19 的写法就地翻译:\n"
        "      try:\n"
        "          with pytest.raises(TheError):\n"
        "              call()\n"
        "      except pytest.skip.Exception as exc:\n"
        "          pytest.fail(f'...被吞成了 skip:{exc}')\n"
        "  若是环境真的供给不上,那这条主张就还不是可执行证据 —— 改成注入/mock,不要 skip。"
    )


def audit_probes(*, root: Path | str = ".", allow: frozenset[str] | None = None) -> list[ProbeGap]:
    """开放缺陷票与探针之间的每一条落差。

    报五类,而不是只报"缺文件" —— 一个存在但形状不对的探针比没有探针更危险,
    因为它看起来已经守住了:

    * ``missing``      —— 开放缺陷票没有探针文件;
    * ``no-claim``     —— 探针在,但没有 ``xfail(strict=True)`` 的主张(它没有在断言任何东西);
    * ``no-control``   —— 探针在,但没有阳性对照(它可能在量别的东西 —— qs-ge8a 的教训);
    * ``silent-skip``  —— 探针在、形状齐全,但它能把自己变成 ``skipped``,而 strict xfail
      不把 skip 当红(qs-e1nu.22;判据与它的边界见 :func:`probe_shape`);
    * ``stale-allow``  —— 白名单里的票已经有探针了,该把它从白名单里删掉。

    **刻意不报**"白名单里的票已经不在开放缺陷集里"。那看起来是同一条纪律的自然延伸,
    但它把判据建立在**缺席**上,而缺席在这里不是证据:云端 CI 读的是滞后的镜像,一张仍然开着
    的票在那里可能查不到 —— 于是这道闸会在唯一一个没人能绕过的地方给出整批假红。
    ``stale-allow`` 只建立在**探针文件存在**这个正向事实上,它在两种取数下都成立。
    """
    allowed = LEGACY_UNPROBED_BUGS if allow is None else allow
    gaps: list[ProbeGap] = []
    for ticket in open_bug_tickets(root=root):
        p = probe_path(ticket, root=root)
        if ticket in allowed:
            if p.is_file():
                gaps.append(
                    ProbeGap(ticket, "stale-allow", f"已有探针 {p} —— 从 LEGACY_UNPROBED_BUGS 移除")
                )
            continue
        if not p.is_file():
            gaps.append(
                ProbeGap(
                    ticket,
                    "missing",
                    f"缺陷票没有探针:先写 {p},让它红,再立票(ADR-0012)",
                )
            )
            continue
        shape = probe_shape(p)
        has_claim, has_control = shape.has_claim, shape.has_control
        for why in shape.silent_skips:
            gaps.append(ProbeGap(ticket, "silent-skip", f"{p} 会把自己变成 skip —— {why}"))
        if not has_claim:
            gaps.append(
                ProbeGap(
                    ticket, "no-claim", f"{p} 没有 xfail(strict=True) 的主张 —— 它没在断言任何东西"
                )
            )
        if not has_control:
            gaps.append(
                ProbeGap(
                    ticket,
                    "no-control",
                    f"{p} 没有阳性对照(函数名含 {POSITIVE_CONTROL_MARKER!r}):"
                    "一个探测不到已知缺陷的探针,可能一直在量别的东西",
                )
            )
    return gaps


def main() -> int:
    """``python -m quant.probes`` —— 缺陷存在时退出 1。闸本身也是一个探针。"""
    gaps = audit_probes(root=os.environ.get("QUANT_REPO_ROOT", "."))
    if not gaps:
        print(
            f"ok — every open bug ticket carries a probe ({len(LEGACY_UNPROBED_BUGS)} on the legacy allowlist)"
        )
        return 0
    for g in gaps:
        print(f"FAIL [{g.kind}] {g}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
