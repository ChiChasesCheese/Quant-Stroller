"""策略 zoo 迁出 src(qs-6yyk.14,收缩 epic qs-6yyk)。

证据(审计 ``strat_refs.py`` + T1/T2):``PortfolioStrategy`` ABC(生产子类 0)+ 9 个从未过闸的
子类(cs_momentum / dual_momentum / dual_momentum_v2 / momentum_tilted_rp / topk_momentum_rp /
trend_following / risk_parity / universal_rp / regime.HedgedStrategy)+ ``grid.py``
(``GridStrategy``,引擎 3553c178 已退役,0 引用)+ 已 REJECT 的 bb_reversion(REJECT x1)/
overnight_anomaly / relief_gated_rotation(REJECT x12)/ research_adapter(src 调用 0)——全部
迁出 ``src/quant/strategy/`` 到 ``research/strategies/``。``regime.py`` 的 helper
(``apply_vol_target`` / ``realized_vol`` / ``ma_crossover_regime``)审计后发现只被本次一并
迁走的策略消费(universal_rp/topk_momentum_rp/momentum_tilted_rp/dual_momentum_v2/
HedgedStrategy 自身),没有 src 里留下的消费者,所以整个文件随 ``HedgedStrategy`` 一起迁,
不留半成品 helper。``adapter.py`` 只拆走 ``portfolio_signal_fn``(唯一消费者是被迁的
``PortfolioStrategy`` 测试);``strategy_signal_fn`` / ``position_from_signal``(sma_crossover
走的路径,被 golden e2e / data misuse invariants 等多处测试消费)留在 src。

同 PR 内先红后绿,不带 xfail 标记——这是收尾探针,不是 bug 探针,角色是永久回归守卫:
有人再把这些策略挪回 src 会立刻红。

阳性对照钉住「探针测的是这批模块,不是 strategy 包整体」:``quant.strategy.base.Strategy``、
``quant.strategy.sma_crossover``、``quant.strategy.exits``、``quant.strategy.adapter`` 的
``strategy_signal_fn`` / ``position_from_signal`` 仍可 import;``research/strategies/`` 下能
找到全部迁走的模块。
"""

from __future__ import annotations

import ast
from importlib.util import find_spec
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_QUANT = _REPO_ROOT / "src" / "quant"
_RESEARCH_STRATEGIES = _REPO_ROOT / "research" / "strategies"

_RETIRED_MODULES = [
    "quant.strategy.portfolio_base",
    "quant.strategy.cs_momentum",
    "quant.strategy.dual_momentum",
    "quant.strategy.dual_momentum_v2",
    "quant.strategy.momentum_tilted_rp",
    "quant.strategy.topk_momentum_rp",
    "quant.strategy.trend_following",
    "quant.strategy.risk_parity",
    "quant.strategy.universal_rp",
    "quant.strategy.regime",
    "quant.strategy.grid",
    "quant.strategy.bb_reversion",
    "quant.strategy.overnight_anomaly",
    "quant.strategy.relief_gated_rotation",
    "quant.strategy.research_adapter",
]

_MOVED_FILENAMES = [
    "portfolio_base.py",
    "cs_momentum.py",
    "dual_momentum.py",
    "dual_momentum_v2.py",
    "momentum_tilted_rp.py",
    "topk_momentum_rp.py",
    "trend_following.py",
    "risk_parity.py",
    "universal_rp.py",
    "regime.py",
    "grid.py",
    "bb_reversion.py",
    "overnight_anomaly.py",
    "relief_gated_rotation.py",
    "research_adapter.py",
]


@pytest.mark.parametrize("module", _RETIRED_MODULES)
def test_retired_strategy_modules_are_gone_from_src(module: str) -> None:
    assert find_spec(module) is None, f"{module} 应已迁出 src(见 qs-6yyk.14)"


def test_no_portfoliostrategy_subclass_remains_under_src() -> None:
    """AST 扫描 ``src/quant``,确认没有任何 ``class X(PortfolioStrategy)`` 残留。"""
    hits: list[str] = []
    for path in _SRC_QUANT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                if any("PortfolioStrategy" in b for b in bases):
                    hits.append(f"{path.relative_to(_REPO_ROOT)}:{node.name}")
    assert hits == [], f"PortfolioStrategy 子类残留在 src: {hits}"


def test_portfolio_signal_fn_no_longer_in_src_adapter() -> None:
    import quant.strategy.adapter as adapter

    assert not hasattr(adapter, "portfolio_signal_fn"), (
        "portfolio_signal_fn 应随 PortfolioStrategy 一起迁到 research/strategies/adapter.py"
    )


@pytest.mark.parametrize("name", _MOVED_FILENAMES)
def test_moved_module_lands_in_research_strategies(name: str) -> None:
    assert (_RESEARCH_STRATEGIES / name).is_file(), f"{name} 应迁入 research/strategies/"


def test_positive_control_kept_strategy_modules_still_importable() -> None:
    assert find_spec("quant.strategy.base") is not None
    assert find_spec("quant.strategy.sma_crossover") is not None
    assert find_spec("quant.strategy.exits") is not None

    from quant.strategy.adapter import position_from_signal, strategy_signal_fn
    from quant.strategy.base import Strategy
    from quant.strategy.sma_crossover import SmaCrossover

    assert Strategy is not None
    assert SmaCrossover is not None
    assert callable(strategy_signal_fn)
    assert callable(position_from_signal)
