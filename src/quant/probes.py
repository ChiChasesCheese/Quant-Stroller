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
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

#: 探针住在哪。一个票一个文件,便于 grep、便于随票删除。
PROBE_DIR = Path("tests/probes")
#: 阳性对照的识别方式:函数名里含这个词。约定优于配置——一个需要注册表的约定没人会用。
POSITIVE_CONTROL_MARKER = "positive_control"

#: 本机制落地(2026-08-01)时**已经存在**的缺陷票。它们在探针制度之前就立了,补写探针是
#: 各票自己的工作,不是本机制的前置条件。**只能变短**:一张已经有探针的票留在这里,
#: 会被 :func:`audit_probes` 自己报出来 —— 一条陈旧的豁免正是下一次遗漏的藏身处。
LEGACY_UNPROBED_BUGS: frozenset[str] = frozenset(
    {
        "qs-eqnr",  # fill_log 编解码不对称(PR #626 修复中)
        "qs-3dwd",  # 30 个研究脚本用未复权 Yahoo 价
        "qs-pj1g",  # gate_book 绕过累计计费
        "qs-t435",  # RiskManager 六个控制默认关
        "qs-pg3r",  # 旗舰 PASS 是零成本臂
        "qs-zadr",  # cli.py 里 820 行只能靠 CliRunner 触达
        "qs-zzrq",  # 面板装配尾巴抄了四遍
        "qs-un46",  # 一行 ledger 里三个口径的 Sharpe
        "qs-sa5e",  # top_* overlay 四行 PASS 未接闸
        "qs-q3dn",  # 25 个 research 脚本跑不动
        "qs-g8ml",  # survivorship 判据在填充档案上不携带信息
    }
)


@dataclass(frozen=True, slots=True)
class ProbeGap:
    """一条缺陷主张与它的探针之间的落差。"""

    ticket: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.ticket}: {self.detail}"


def probe_path(ticket: str, *, root: Path | str = ".") -> Path:
    return Path(root) / PROBE_DIR / f"test_{ticket.replace('-', '_')}.py"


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


def _probe_shape(path: Path) -> tuple[bool, bool]:
    """(有没有 strict xfail 的主张, 有没有阳性对照)。用 AST,不用正则 —— 注释里提到
    ``xfail`` 的文件在本仓已经有好几个,正则会把它们误判成有探针。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return False, False
    has_claim = has_control = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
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
    return has_claim, has_control


def audit_probes(*, root: Path | str = ".", allow: frozenset[str] | None = None) -> list[ProbeGap]:
    """开放缺陷票与探针之间的每一条落差。

    报四类,而不是只报"缺文件" —— 一个存在但形状不对的探针比没有探针更危险,
    因为它看起来已经守住了:

    * ``missing``      —— 开放缺陷票没有探针文件;
    * ``no-claim``     —— 探针在,但没有 ``xfail(strict=True)`` 的主张(它没有在断言任何东西);
    * ``no-control``   —— 探针在,但没有阳性对照(它可能在量别的东西 —— qs-ge8a 的教训);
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
        has_claim, has_control = _probe_shape(p)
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
