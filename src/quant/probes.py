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

## 反方向:票关了,而探针还红着

同一个闭环有两条腿。上面那条守「立票必须带探针」;另一条守**关票**:一张 ``closed`` 的缺陷票,
它的探针不许仍然是 ``xfail(strict=True)`` 的红。缺了这条腿的后果实测过 —— ``qs-zadr`` 凭一个
躺在**未合并分支**上的 commit 被关掉,探针继续红,而 strict xfail 在缺陷仍在时**是通过的**,
所以 CI 全绿,矛盾躺了 7 天没人发现(qs-1kwa)。

例外要**具名**,不靠记忆:在 xfail 的 ``reason`` 里写 :data:`STANDING_RED_MARKER`,后面跟上
追踪票号。于是「故意留着的红」变成一句可 grep、可审计的声明,而不是与「关了但没修」长得
一模一样的沉默。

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
from datetime import UTC, datetime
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

#: 「这条红是故意留的」的具名声明 —— 写在 xfail 的 ``reason`` 里,后面跟追踪票号。
#: 例:``@pytest.mark.xfail(strict=True, reason="STANDING-RED qs-xxxx: 留作 pod 迁移的强制收尾")``。
#: 没有它,「故意延后的红」与「关了但没修」在仓里长得**一模一样**,谁也无法一眼分辨 —— 而这
#: 恰恰是 qs-1kwa 要消灭的东西。声明是**可 grep 的**:``rg "STANDING-RED" tests/probes``。
STANDING_RED_MARKER = "STANDING-RED"

#: 反方向的存量(qs-1kwa):票**已 closed**,而它的探针仍在 XFAIL,且没有
#: :data:`STANDING_RED_MARKER` 声明。值是逐张读关票理由后得到的分类,写在这里是为了让
#: 「有几张是真的假关票」这个数字**说得出口** —— 这正是 qs-1kwa 要求的第一步。
#:
#: **这份名册的第一天就自己缩了一次,值得记下来。** 在 `059f2038` 上清点时是 **9 张 / 13 条
#: 主张**(qs-3dwdx2 / qs-g8ml / qs-pg3r / qs-pj1g / qs-q3dn / qs-sa5e / qs-shajx3 /
#: qs-t435x2 / qs-zzrq)——与 qs-1kwa 票面独立测得的表逐条吻合。随后 PR #629
#: (「turn six v0.8 review findings from red probes into green ones」)真的把其中八张修好并摘了
#: 标记,棘轮当场把它们报成 ``stale-standing-red``,于是名册缩到今天这一条。**一个数字要连同
#: 它所属的那棵树一起说**,否则「9」和「1」看起来像矛盾,其实是两次不同的测量。
#:
#: 与 :data:`LEGACY_UNPROBED_BUGS` 同一条纪律:**只能变短**。一条已经不再 XFAIL 的票留在
#: 这里会被 :func:`audit_probes` 报成 ``stale-standing-red``。清一条的正确做法是二选一:
#: 修好缺陷(探针 XPASS ⇒ 摘 xfail 标记 ⇒ 从这里删),或者把票**重开**(重开之后正向那道闸
#: 接手,这里就不该再有它)。把一条假关票改标 ``STANDING-RED`` 来消红是**不允许**的:
#: STANDING-RED 的语义是「这条红是设计上的强制函数」,不是「我不想让 CI 红」。
LEGACY_CLOSED_STILL_RED: dict[str, str] = {
    "qs-shaj": (
        "该票 notes 明写「PR #638 不 merge、票不关」,却处于 closed;三条 pod 重切几何主张仍红。"
        "qs-1kwa 票面猜它是「故意留作 pod 迁移的强制收尾」——**没有核实**,而这正是这道闸"
        "存在的理由:今天分不清「故意延后的红」与「关了但没修」。要清掉它,得先回答那个问题,"
        "然后二选一:重开该票,或在探针里具名声明 STANDING-RED。"
    ),
}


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


@dataclass(frozen=True, slots=True)
class TicketSource:
    """哪个取数口答的这批票,以及它有多旧 —— 这道闸的失败信息必须说得出这两件事。

    实测的教训(qs-1kwa 复审):``bd`` 是**优先**源,而一台开发机上的 bd 库可能停在会话开始
    那一刻;PR 合并后 bd 说某张票还 open、已提交镜像说 closed。于是同一棵干净的树上,
    带陈旧 bd 的人看到闸红,CI(只有镜像)看到闸绿 —— 而失败信息里**没有任何一句**能让他
    判断出「红的是票据数据,不是代码」。两个方向的失效形状不同,都要说出来:

    * 镜像陈旧 ⇒ 闸**变瞎**(刚关的票还显示 open,反向那条腿晚一拍才响);
    * live bd 陈旧 ⇒ 闸**假红**,而且因为 bd 被优先,**陈旧的源赢过新鲜的源**。这是更坏的
      方向:干净的树上一片红,而红的原因不在树里。
    """

    kind: str  # "bd" | "mirror"
    detail: str

    def __str__(self) -> str:
        return f"{self.kind}({self.detail})"


def _mirror_path(root: Path | str) -> Path:
    return Path(root) / "research" / "backlog" / "tickets.jsonl"


def _mirror_age(root: Path | str) -> str:
    p = _mirror_path(root)
    if not p.is_file():
        return "缺失"
    stamp = datetime.fromtimestamp(p.stat().st_mtime, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    return f"mtime {stamp}"


def ticket_source(*, root: Path | str = ".") -> TicketSource:
    """这次取数会用哪个口 —— 供失败信息引用,与 :func:`_bug_tickets` 的选择逻辑同一条。"""
    if shutil.which("bd") and _bd_rows(root, "open") is not None:
        return TicketSource("bd", "live,本机 bd 库;若它停在过去,这道闸会假红")
    return TicketSource("mirror", _mirror_age(root))


def _bd_rows(root: Path | str, status: str) -> list[dict[str, object]] | None:
    """``bd list --status <status> --json``,答不上来返回 ``None``(而不是空表)。

    空表与「答不上来」必须分开:前者是一个事实,后者是没有事实 —— 把后者当成前者,
    就是把闸变成「没意见」。
    """
    if not shutil.which("bd"):
        return None
    try:
        out = subprocess.run(
            ["bd", "list", "--status", status, "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            cwd=str(root),
        ).stdout
        rows = json.loads(out)
    except (subprocess.SubprocessError, ValueError, OSError):
        return None  # bd 在但答不了 -> 用镜像,而不是把闸变成"没意见"
    return rows if isinstance(rows, list) else None


def _mirror_rows(root: Path | str, status: str) -> list[str]:
    mirror = _mirror_path(root)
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
        if str(r.get("issue_type", "")).lower() == "bug" and str(r.get("status", "")) == status:
            out_ids.append(str(r["id"]))
    return sorted(out_ids)


def ticket_source_disagreement(*, root: Path | str = ".") -> dict[str, list[str]]:
    """``bd`` 与已提交镜像对「哪些缺陷票是 open / closed」的分歧 —— 空 dict = 一致。

    **分歧本身是一个可报的状态**,不是要悄悄用 bd 压过镜像的东西。一台开发机的 bd 停在过去
    时,这个函数是「红的是票据数据还是代码」这个问题的**一句话答案**。没有 bd(CI)时它恒空:
    两个源只剩一个,谈不上分歧。
    """
    out: dict[str, list[str]] = {}
    for status in ("open", "closed"):
        rows = _bd_rows(root, status)
        if rows is None:
            return {}
        live = sorted(str(r["id"]) for r in rows if str(r.get("issue_type", "")).lower() == "bug")
        mirror = _mirror_rows(root, status)
        only_bd = sorted(set(live) - set(mirror))
        only_mirror = sorted(set(mirror) - set(live))
        if only_bd:
            out[f"{status}: 只有 bd 这么说"] = only_bd
        if only_mirror:
            out[f"{status}: 只有镜像这么说"] = only_mirror
    return out


def _bug_tickets(root: Path | str, status: str) -> list[str]:
    """某个状态下的缺陷票 —— 有 ``bd`` 就读 live,没有就回落已提交的镜像。

    与文档站看板同一套取数策略(``mkdocs_hooks/live_research.py``):开发机上立票当场生效,
    云端 CI 只有镜像也能跑。滞后的镜像会让新票晚一个刷新周期才被门到,这是**刻意**的取舍 ——
    另一头是 CI 依赖一个它装不了的二进制。

    **镜像作为反方向(``closed``)的判据是否够格 —— 诚实的回答。** 够,但两个方向的失效形状
    不同,必须分开说:

    * ``open`` 方向,镜像滞后 = **漏门**(新立的票还没进镜像)。本地 pre-push 读 live bd,
      是最早的拦截点;CI 只是兜底。
    * ``closed`` 方向,镜像滞后有两种:刚关的票在镜像里还是 open ⇒ 反向闸**晚一拍才响**
      (只漏不误,安全);而**刚重开**的票在镜像里还是 closed ⇒ 反向闸给出**假红**。
      后者是这条腿唯一的假红来源,代价是跑一次 ``scripts/refresh_ticket_mirror.sh``。
      之所以接受它:重开一张缺陷票远比新立一张罕见,而它换来的是这道闸在**唯一一个没人能
      绕过的地方**(云端 CI)也真的有效 —— qs-zadr 那次误关正是在本地与 CI 都无人可见的
      情况下躺了 7 天。
    """
    rows = _bd_rows(root, status)
    if rows is not None:
        return sorted(str(r["id"]) for r in rows if str(r.get("issue_type", "")).lower() == "bug")
    return _mirror_rows(root, status)


def open_bug_tickets(*, root: Path | str = ".") -> list[str]:
    """开放的缺陷票 —— 正方向那道闸的输入(立票必须带探针)。"""
    return _bug_tickets(root, "open")


def closed_bug_tickets(*, root: Path | str = ".") -> list[str]:
    """已关闭的缺陷票 —— 反方向那道闸的输入(关票时探针不许还红着,qs-1kwa)。

    只认 ``closed``。``blocked`` / ``deferred`` / ``in_progress`` 都还是在办的工作,它们的探针
    **本来就该**红 —— 把它们算进来会让这道闸对所有在建工作常亮,而一道常亮的闸等于没有闸。
    """
    return _bug_tickets(root, "closed")


@dataclass(frozen=True, slots=True)
class ProbeShape:
    """一个探针文件的静态形状 —— 三个正交的问题。

    ``has_claim`` / ``has_control``:它在断言吗?它的探测器真的会响吗?
    ``silent_skips``:它会不会把自己变哑?每一条都是一句人话,说清那一行为什么让探针失声。
    ``undeclared_claims``:哪些 strict-xfail 主张**没有**具名声明 :data:`STANDING_RED_MARKER`。
    票还开着时这是常态(红本来就该红);票关掉之后它就是 qs-1kwa 要抓的那个矛盾。
    """

    has_claim: bool
    has_control: bool
    silent_skips: tuple[str, ...] = ()
    undeclared_claims: tuple[str, ...] = ()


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
    undeclared: list[str] = []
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
                if not strict:
                    continue
                has_claim = True
                reason = next(
                    (
                        kw.value.value
                        for kw in (call.keywords if call else [])
                        if kw.arg == "reason"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ),
                    "",
                )
                if STANDING_RED_MARKER not in reason:
                    undeclared.append(node.name)
    return ProbeShape(
        has_claim,
        has_control,
        tuple(msg for _, msg in sorted(silent)),
        tuple(sorted(set(undeclared))),
    )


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


def audit_probes(
    *,
    root: Path | str = ".",
    allow: frozenset[str] | None = None,
    standing_red_allow: dict[str, str] | None = None,
) -> list[ProbeGap]:
    """缺陷票与探针之间的每一条落差 —— 闭环的**两个**方向。

    报七类,而不是只报"缺文件" —— 一个存在但形状不对的探针比没有探针更危险,
    因为它看起来已经守住了:

    * ``missing``      —— 开放缺陷票没有探针文件;
    * ``no-claim``     —— 探针在,但没有 ``xfail(strict=True)`` 的主张(它没有在断言任何东西);
    * ``no-control``   —— 探针在,但没有阳性对照(它可能在量别的东西 —— qs-ge8a 的教训);
    * ``silent-skip``  —— 探针在、形状齐全,但它能把自己变成 ``skipped``,而 strict xfail
      不把 skip 当红(qs-e1nu.22;判据与它的边界见 :func:`probe_shape`);
    * ``stale-allow``  —— 白名单里的票已经有探针了,该把它从白名单里删掉。

    反方向(qs-1kwa)另外两类:

    * ``closed-still-red``    —— 票已 ``closed``,而它的探针仍有未声明 :data:`STANDING_RED_MARKER`
      的 ``xfail(strict=True)`` 主张。strict xfail 在缺陷仍在时是**通过**的,所以这个矛盾不会
      自己响 —— 除非有人来问。qs-zadr 就是这么躺了 7 天的;
    * ``stale-standing-red``  —— :data:`LEGACY_CLOSED_STILL_RED` 里的票已经不红了,该删条目。
      与 ``stale-allow`` 同一条棘轮:白名单只许缩。

    **刻意不报**"白名单里的票已经不在开放缺陷集里"。那看起来是同一条纪律的自然延伸,
    但它把判据建立在**缺席**上,而缺席在这里不是证据:云端 CI 读的是滞后的镜像,一张仍然开着
    的票在那里可能查不到 —— 于是这道闸会在唯一一个没人能绕过的地方给出整批假红。
    ``stale-allow`` 只建立在**探针文件存在**这个正向事实上,它在两种取数下都成立。
    """
    allowed = LEGACY_UNPROBED_BUGS if allow is None else allow
    standing = LEGACY_CLOSED_STILL_RED if standing_red_allow is None else standing_red_allow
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
    gaps.extend(_closed_still_red_gaps(root=root, standing=standing))
    return gaps


def _closed_still_red_gaps(*, root: Path | str, standing: dict[str, str]) -> list[ProbeGap]:
    """反方向:已关闭的缺陷票,探针不许还红着(qs-1kwa)。

    判据是**静态**的,而这正是它能成立的原因:``xfail(strict=True)`` 的存在本身就是矛盾的
    证据。缺陷已修的话,标记早就该被 XPASS 逼着摘掉(摘不掉 = CI 红);标记还在,只可能是
    「缺陷还在,而票关了」。所以不需要跑一遍探针去看它是红是绿 —— 跑起来才知道的那一半在
    这里根本不需要。

    两条 ``stale-standing-red`` 都**只在这棵树里真有那个探针文件时**才表态。与 ``stale-allow``
    同一条纪律:判据建立在**探针文件存在**这个正向事实上,而不是建立在缺席上 —— 一棵没有
    该探针的树(测试夹具、只 checkout 了一部分的仓)对这条豁免没有任何证据,不该有意见。
    """
    gaps: list[ProbeGap] = []
    closed = set(closed_bug_tickets(root=root))
    for ticket in sorted(closed):
        if ticket in standing:
            continue  # 具名存量,由下面的棘轮管
        p = probe_path(ticket, root=root)
        if not p.is_file():
            continue  # 关票之后删掉探针是合法收尾,不是落差
        undeclared = probe_shape(p).undeclared_claims
        if undeclared:
            gaps.append(
                ProbeGap(
                    ticket,
                    "closed-still-red",
                    f"票已 closed,而 {p} 仍在 XFAIL:{', '.join(undeclared)} —— "
                    f"要么缺陷没修好(重开这张票),要么这条红是故意留的"
                    f"(在 xfail 的 reason 里具名声明 {STANDING_RED_MARKER} + 追踪票号)",
                )
            )
    for ticket in sorted(standing):
        p = probe_path(ticket, root=root)
        if not p.is_file():
            continue
        if ticket not in closed:
            gaps.append(
                ProbeGap(
                    ticket,
                    "stale-standing-red",
                    "该票已不在 closed 集里(重开 / 改状态)—— 正方向那道闸接手了,"
                    "从 LEGACY_CLOSED_STILL_RED 删除该条目",
                )
            )
        elif not probe_shape(p).undeclared_claims:
            gaps.append(
                ProbeGap(
                    ticket,
                    "stale-standing-red",
                    f"{p} 已经不红了 —— 从 LEGACY_CLOSED_STILL_RED 删除该条目",
                )
            )
    return gaps


def main() -> int:
    """``python -m quant.probes`` —— 缺陷存在时退出 1。闸本身也是一个探针。"""
    root = os.environ.get("QUANT_REPO_ROOT", ".")
    gaps = audit_probes(root=root)
    src = ticket_source(root=root)
    print(f"ticket source: {src}")
    for why, ids in ticket_source_disagreement(root=root).items():
        print(f"WARN [ticket-source-disagreement] {why}: {', '.join(ids)}")
    if not gaps:
        print(
            f"ok — every open bug ticket carries a probe "
            f"({len(LEGACY_UNPROBED_BUGS)} on the legacy allowlist); "
            f"no closed bug ticket hides a still-red probe "
            f"({len(LEGACY_CLOSED_STILL_RED)} on the standing-red inventory)"
        )
        return 0
    for g in gaps:
        print(f"FAIL [{g.kind}] {g}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
