"""研究脚本必须写 canonical ledger,不许再写退役的 worktree 内路径(qs-ldg 调用点)。

ADR-0009 / qs-ldg 把 ledger 搬出了 git 工作树:canonical 在 ``$QUANT_LEDGER``
(默认 ``~/.quant/ledger``),一台机器上所有 worktree 与 session 共用一份历史,``git clean``
再也擦不掉它 —— 因为累计多重检验计费(``family_history``)就是从这份历史推出来的,**账本碎片化
= 静默少收费**。

但迁移只改了库,**没改调用点**:81 个 ``research/*.py`` 仍硬编码
``LEDGER = Path("research/ledger")``。于是每次研究运行又把判决写回 per-worktree 的
gitignored 目录,把 ADR 治好的病重新种回去,而且:

* 判决随 worktree 被删而消失(本仓一度积压 ~142 个 worktree);
* worktree A 的判决对 worktree B 不可见 → 跨 worktree 少收费;
* canonical 那 384 行因此是**旧快照**:它既没有 ``oos_n_bars`` 也几乎没有 ``ts_n_obs``,
  而这两列是后来才加的 —— 近期研究一行都没落进 SoT。

``os.environ`` 兜底的 smoke 账本(显式声明的一次性沙箱)是允许的例外。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[2] / "research"

#: 硬编码退役路径当写入根 —— 赋给 ledger 变量或直接传给 ledger_root=。
_RETIRED = re.compile(
    r"""(
        ^\s*[A-Z_]+\s*=\s*Path\(\s*["']research/ledger["']\s*\)   # LEDGER = Path("research/ledger")
      | ledger_root\s*=\s*Path\(\s*["']research/ledger["']\s*\)   # ledger_root=Path(...)
      | ledger_root\s*=\s*["']research/ledger["']                  # ledger_root="research/ledger"
    )""",
    re.VERBOSE | re.MULTILINE,
)


def _offenders() -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for path in sorted(RESEARCH.glob("*.py")):
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            if "os.environ" in line:  # explicit sandbox smoke ledger — allowed
                continue
            if _RETIRED.search(line):
                hits.append((path.name, n, line.strip()))
    return hits


def test_no_research_script_writes_the_retired_in_worktree_ledger() -> None:
    offenders = _offenders()
    assert not offenders, (
        "these research scripts write verdicts to the retired in-worktree ledger, so they never "
        "reach the canonical history the cumulative DSR charge is derived from — use "
        "LedgerRoot.canonical():\n" + "\n".join(f"  {f}:{n}  {src}" for f, n, src in offenders)
    )


@pytest.mark.parametrize("script", ["macro_vol_target_e2e.py", "high52w_timing_e2e.py"])
def test_the_readjudicated_scripts_target_canonical(script: str) -> None:
    """本轮重判过的两个脚本尤其不能回退——它们的判决就是修正后的记录。"""
    assert "LedgerRoot.canonical()" in (RESEARCH / script).read_text()
