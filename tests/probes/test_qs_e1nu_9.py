"""CLI 与 web 在同一个 `$QUANT_LEDGER` 上对「有几个 family」给出不同答案(qs-e1nu.9)。

ADR-0009 把判决账本迁到了仓外(`$QUANT_LEDGER`,默认 `~/.quant/ledger`),`readable_ledger()`
是那次迁移留下的**唯一取数缝**:canonical(本机有就用)→ git 快照(云端 CI / 文档构建只有仓)
→ 迁移前的仓内旧目录(老 checkout 仍能渲染)。

web 走了这条缝(`web/routers/scoreboard.py` 的 `_LEDGER_ROOT = readable_ledger()`),
**CLI 没有**:`experiment/commands.py` 的 `--ledger` 默认值是字面量 `"research/ledger"`,
而那个目录自迁移起就不存在了。同一台机器、同一份账本,`quant scoreboard` 说
"No experiments in research/ledger",`GET /api/reports/scoreboard` 报出真实的 family 数。

**为什么钉 family 数而不是钉「默认值等于某个字符串」**:后者钉的是实现,改个写法就假绿。
family 数是**用户看得见的那个事实** —— 两个界面对同一个问题必须给同一个答案。

零联网、零 `~/` 依赖:账本是 tmp 目录里现造的 parquet,`$QUANT_LEDGER` 指过去。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from quant.experiment.commands import scoreboard_cmd
from quant.experiment.ledger import LEDGER_ENV, LedgerRoot, readable_ledger, record

_FAMILIES = ("mom", "rev", "carry")


def _row(exp_id: str, family: str) -> dict[str, Any]:
    return {
        "exp_id": exp_id,
        "family": family,
        "n_trials": 3,
        "n_trials_effective": 3,
        "sharpe": 0.5,
        "verdict": "REJECT",
        "stack": "alpha",
    }


def _seed_canonical_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """一份 canonical 账本,三个 family。返回它的 family 数。"""
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "canon"))
    for i, fam in enumerate(_FAMILIES):
        record(_row(f"e{i}", fam), root=LedgerRoot.canonical())
    return len(_FAMILIES)


def _cli_family_count(monkeypatch: pytest.MonkeyPatch) -> int:
    """`quant scoreboard`(**不传 --ledger**)报出的 family 数。"""
    # CliRunner 会把 cwd 留在原地;命令的默认值是相对路径,所以从仓根跑正是它的真实用法。
    out = CliRunner().invoke(scoreboard_cmd, [])
    assert out.exit_code == 0, out.output
    if "No experiments in" in out.output:
        return 0
    tail = [ln for ln in out.output.splitlines() if "families ->" in ln]
    assert tail, f"记分板没有打印汇总行:\n{out.output}"
    return int(tail[-1].split("/")[1].strip().split()[0])


def _web_family_count(monkeypatch: pytest.MonkeyPatch) -> int:
    """`GET /api/reports/scoreboard` 报出的 family 数。

    路由在 **import 期**解析 `_LEDGER_ROOT`,所以这里按同一个函数重解析一次并打补丁 ——
    等价于「用这套环境变量新起一个进程」,而不需要真的 reload 一个 FastAPI 模块。
    """
    from quant.web.routers import scoreboard as web_scoreboard

    monkeypatch.setattr(web_scoreboard, "_LEDGER_ROOT", readable_ledger())
    return int(web_scoreboard.scoreboard_report().counts.families)


def test_the_cli_and_the_web_read_the_same_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """核心契约:同一个 `$QUANT_LEDGER` 下,两个界面对 family 数必须给出同一个答案。"""
    expected = _seed_canonical_ledger(tmp_path, monkeypatch)

    assert _web_family_count(monkeypatch) == expected
    assert _cli_family_count(monkeypatch) == expected


def test_the_web_side_really_does_see_the_ledger_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """阳性对照一:web 那条腿**确实**读到了这份账本。

    没有这一条,上面那条红可能只是「两边都读到 0」—— 那样它量的就不是分叉,而是夹具没搭好。
    """
    expected = _seed_canonical_ledger(tmp_path, monkeypatch)

    assert _web_family_count(monkeypatch) == expected == 3


def test_an_explicit_ledger_flag_still_works_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """阳性对照二:显式 `--ledger` 的行为不变 —— 提取器能从 CLI 输出里读出 family 数。

    这同时证明上面那条红是「默认值指错了地方」,而不是「这个命令根本读不出数」。
    """
    _seed_canonical_ledger(tmp_path, monkeypatch)

    out = CliRunner().invoke(scoreboard_cmd, ["--ledger", str(tmp_path / "canon")])

    assert out.exit_code == 0, out.output
    assert "3 families ->" in out.output


def test_readable_ledger_is_the_one_seam_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """阳性对照三:钉住那条缝的语义 —— canonical 存在时它就该答 canonical。

    若哪天 `readable_ledger()` 自己坏了,这条会先红,免得上面那条主张在缝已经不成立之后
    还挂在那里假装成立。
    """
    _seed_canonical_ledger(tmp_path, monkeypatch)

    assert Path(LedgerRoot.coerce(readable_ledger()).path) == tmp_path / "canon"
