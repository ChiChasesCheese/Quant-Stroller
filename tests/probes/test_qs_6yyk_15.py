"""组合优化器 zoo 已迁出 src(qs-6yyk.15,收缩 epic qs-6yyk)。

证据(审计 T9,`name_refs.py`):``black_litterman.py``/``kelly.py``/``dynamic_trading.py``/
``timing_luck.py``/``risk/robust.py`` 以及 ``portfolio/construction.py`` 里的
``risk_budget``/``hierarchical_risk_parity``/``minimum_variance``/``maximum_diversification``/
``bounded_max_sharpe``/``rolling_alpha_blend``/``expectancy_weight``(合计约 1,100 行)0 src
调用方 —— 只有 ``quant.portfolio.__init__`` 自己的再导出,research 调用方 ≤2(仅
timing_luck,已改指向新路径)。生产入口实际是 ``allocate``/``erc_weights``/``vol_target``/
``risk_parity``/``optimize_portfolio``(F1 CLI)。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 —— 它的
角色是永久回归守卫(有人再把这些函数加回 ``quant.portfolio``/``quant.risk`` 会立刻红)。

阳性对照钉住的是「探针测的是这批被迁函数,不是模块整体」:``allocate``/
``construction.vol_target``/``risk_parity``/``erc_weights``/``optimize_portfolio`` 仍可
import,``research/portfolio_lab/`` 存在且承接了迁出的实现。
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

_RETIRED_FROM_SRC_MODULES = [
    "quant.portfolio.black_litterman",
    "quant.portfolio.kelly",
    "quant.portfolio.dynamic_trading",
    "quant.portfolio.timing_luck",
    "quant.risk.robust",
]

_RETIRED_CONSTRUCTION_FUNCTIONS = [
    "risk_budget",
    "hierarchical_risk_parity",
    "minimum_variance",
    "maximum_diversification",
    "bounded_max_sharpe",
    "rolling_alpha_blend",
    "expectancy_weight",
]


@pytest.mark.parametrize("module", _RETIRED_FROM_SRC_MODULES)
def test_retired_modules_are_gone_from_src(module: str) -> None:
    assert find_spec(module) is None, f"{module} 应已迁出 src(qs-6yyk.15,0 src 调用方)"


def test_retired_construction_functions_are_gone() -> None:
    import quant.portfolio.construction as construction

    for name in _RETIRED_CONSTRUCTION_FUNCTIONS:
        assert not hasattr(construction, name), (
            f"{name} 应已从 quant.portfolio.construction 迁出(qs-6yyk.15)"
        )


def test_portfolio_package_no_longer_exports_the_moved_zoo() -> None:
    import quant.portfolio as portfolio

    retired = {
        "BlackLittermanResult",
        "black_litterman",
        "implied_equilibrium_returns",
        "kelly_fraction",
        "kelly_growth_rate",
        "kelly_weights",
        "gp_aim_matrix",
        "gp_aim_scale",
        "gp_position_path",
        "gp_position_path_matrix",
        "gp_trade_matrix",
        "gp_trade_rate",
        *_RETIRED_CONSTRUCTION_FUNCTIONS,
    }
    assert retired.isdisjoint(portfolio.__all__)
    assert not any(hasattr(portfolio, name) for name in retired)


def test_risk_package_no_longer_exports_robust() -> None:
    import quant.risk as risk

    retired = {"long_only_min_variance", "mean_cvar_portfolio", "resampled_frontier"}
    assert retired.isdisjoint(risk.__all__)
    assert not any(hasattr(risk, name) for name in retired)


def test_surviving_construction_functions_still_importable_positive_control() -> None:
    """阳性对照:同一判据施加在存活函数上必须为「在」——证明探针测的是函数,不是拼写。"""
    from quant.portfolio.construction import (
        cap_weights,
        mean_variance,
        risk_parity,
        turnover_blend,
        vol_target,
    )

    assert all(
        callable(fn) for fn in (cap_weights, mean_variance, risk_parity, turnover_blend, vol_target)
    )


def test_surviving_portfolio_package_entry_points_positive_control() -> None:
    import quant.portfolio as portfolio

    for name in ("allocate", "erc_weights", "erc_from_cov"):
        assert name in portfolio.__all__
        assert callable(getattr(portfolio, name))


def test_optimize_portfolio_still_importable_positive_control() -> None:
    from quant.risk import optimize_portfolio

    assert callable(optimize_portfolio)


def test_research_portfolio_lab_exists_and_carries_the_moved_code() -> None:
    lab = REPO / "research" / "portfolio_lab"
    assert lab.is_dir()
    assert (lab / "README.md").is_file()
    assert (lab / "construction_lab.py").is_file()
    assert (lab / "black_litterman.py").is_file()
    assert (lab / "kelly.py").is_file()
    assert (lab / "dynamic_trading.py").is_file()
    assert (lab / "timing_luck.py").is_file()
    assert (lab / "robust.py").is_file()

    import sys

    sys.path.insert(0, str(REPO))
    try:
        from research.portfolio_lab.construction_lab import (
            bounded_max_sharpe,
            expectancy_weight,
            hierarchical_risk_parity,
            maximum_diversification,
            minimum_variance,
            risk_budget,
            rolling_alpha_blend,
        )
        from research.portfolio_lab.robust import mean_cvar_portfolio

        assert all(
            callable(fn)
            for fn in (
                risk_budget,
                hierarchical_risk_parity,
                minimum_variance,
                maximum_diversification,
                bounded_max_sharpe,
                rolling_alpha_blend,
                expectancy_weight,
                mean_cvar_portfolio,
            )
        )
    finally:
        sys.path.remove(str(REPO))
