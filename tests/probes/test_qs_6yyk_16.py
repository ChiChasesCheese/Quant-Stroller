"""``execution/positions.py`` 已退休(qs-6yyk.16,收缩 epic qs-6yyk)。

证据(审计 T3/T4,PROBED):``rg 'PositionKeeper\\(|LivePositionMonitor\\('  src`` → 0
处生产构造点,仅剩 docstring 自引用;唯一的运行时消费者是它自己的测试
(``tests/execution/test_positions*.py``,1,116 LOC)和两条 bug 探针
(``tests/probes/test_qs_7hjy.py`` / ``test_qs_9f45.py``)拿 ``PositionState.apply`` 当
均价/反手判据的参照实现。持仓 SoT = broker 账本 + Nautilus ``Position``(ADR-0010)。

同一段「加权平均 / 减仓保留 / 反手贴成交价」的均价 upsert 逻辑逐字拷贝了三份 ——
``broker/paper.py``、``broker/paper_options.py``、``execution/positions.py``
(qs-9f45 原话「逐字拷贝」)。本票把它收敛成 ``quant.broker._position_math.apply_fill``
一份实现,``paper.py`` / ``paper_options.py`` 改为调用它,然后删掉整个
``execution/positions.py`` + 它的测试文件,两条探针的参照实现改指向新 helper。

这是任务票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,**不带** xfail 标记 —— 它的
角色是永久回归守卫(有人再把 positions.py 加回来,或者把均价 upsert 逻辑重新拷贝出
第二份,会立刻红)。

阳性对照钉住:探针测的是「模块存在与否」+「upsert 逻辑只有一份实现」,不是巧合 ——
``quant.execution.boot_reconcile``(常驻对账留下的那半)仍然可 import,两个 paper broker
仍然可 import 且仍然是 ``BaseBroker`` 的正常实现,两条 bug 探针改完之后仍然是绿的。
"""

from __future__ import annotations

import ast
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_SRC_DIRS = (REPO / "src" / "quant" / "broker", REPO / "src" / "quant" / "execution")


def _weighted_avg_upsert_count() -> int:
    """AST 指纹:``(a*b + c*d) / e`` 形状的加权平均表达式在 broker+execution 里出现几次。

    用 AST 形状而不是字面 grep —— 三份拷贝的变量名并不完全一样
    (``existing.avg_price``/``existing.qty`` vs ``old_avg``/``old_qty``),字面匹配会漏掉
    ``execution/positions.py`` 那一份,把「三份拷贝」数成两份。形状匹配的是加权平均公式
    本身:一个 ``Div``,左边是两个 ``Mult`` 相加的 ``Add``。
    """
    count = 0
    for src_dir in _SRC_DIRS:
        for path in sorted(src_dir.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
                    continue
                left = node.left
                if not (isinstance(left, ast.BinOp) and isinstance(left.op, ast.Add)):
                    continue
                if (
                    isinstance(left.left, ast.BinOp)
                    and isinstance(left.left.op, ast.Mult)
                    and isinstance(left.right, ast.BinOp)
                    and isinstance(left.right.op, ast.Mult)
                ):
                    count += 1
    return count


def test_execution_positions_module_is_gone() -> None:
    assert find_spec("quant.execution.positions") is None, (
        "quant.execution.positions 应已退休(0 生产构造点,SoT 归 broker 账本 + Nautilus Position)"
    )


def test_shared_position_math_helper_exists() -> None:
    assert find_spec("quant.broker._position_math") is not None, (
        "均价 upsert 逻辑应收敛进 quant.broker._position_math"
    )


def test_the_weighted_average_upsert_has_exactly_one_implementation() -> None:
    got = _weighted_avg_upsert_count()
    assert got == 1, (
        f"broker/execution 里应该只剩一份加权平均 upsert 实现(_position_math.apply_fill),"
        f"实测 {got} 份 —— 逐字拷贝没收敛干净,或者收敛完又被重新拷贝了一份"
    )


def test_boot_reconcile_still_importable_positive_control() -> None:
    """阳性对照:常驻对账留下的那一半(boot_reconcile)没有被本票误删。"""
    import quant.execution.boot_reconcile as br

    assert hasattr(br, "reconcile_boot")


def test_both_paper_brokers_still_importable_positive_control() -> None:
    """阳性对照:两个 paper broker 仍是正常可用的 BaseBroker 实现,没被本票连坐删掉。"""
    from quant.broker.base import BaseBroker
    from quant.broker.paper import PaperBroker
    from quant.broker.paper_options import PaperOptionsBroker

    assert issubclass(PaperBroker, BaseBroker)
    assert issubclass(PaperOptionsBroker, BaseBroker)


def test_qs_9f45_probe_still_passes_positive_control() -> None:
    """阳性对照:qs-9f45 的参照实现改指向新 helper 之后,那条探针本身仍然是绿的。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/probes/test_qs_9f45.py", "-q"],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=120,
    )
    assert proc.returncode == 0, (
        f"tests/probes/test_qs_9f45.py 应仍然是绿的(它是永久回归守卫,不是本票的施工现场)\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
