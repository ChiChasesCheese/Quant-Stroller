"""小研究包迁出 src(qs-6yyk.13,收缩 epic qs-6yyk)。

三组迁移,共同证据: 0 个 src 消费方(除下述例外),ledger/审计已裁决(REJECT 或无 family)。

* ``quant.sit``(876 LOC,7 文件): 唯一消费方 ``research/sit_reproduction/reproduce.py``;
  ledger family ``sit`` 3 REJECT;``rg -l "import torch" src/quant`` 只命中 sit/*。迁到
  ``research/sit_reproduction/sit/``(仍是包,供 ``reproduce.py`` 相对导入)。
* ``quant.sentiment``(126 LOC): 0 src 消费方,自身 ``from quant.macro.indicators import
  rolling_z``。4 个纯函数并入 ``quant.macro.indicators``,包删除。
* Grinold 四模块 ``quant.alpha.{decay,orthogonalize,breadth,forecast}``(287 LOC):审计原判
  0 src 消费方,但复核发现 ``quant.alpha.orthogonalize.gram_schmidt_orthogonalize`` 有一个
  真实 src 消费方(``quant.alpha.earnings_preannouncement_v2``,非 docstring)—— **因此
  orthogonalize.py 不迁,只迁 decay/breadth/forecast** 三个(至 research/grinold_*.py,扁平,
  research/README 的代码区约定)。``backtest/turnover.py`` 里的 3 处提及确认是 docstring。

这是收尾探针,不是 bug 探针: 同一 PR 内先红后绿,不带 xfail —— 永久回归守卫(有人再把这些
模块加回 src 会立刻红)。

阳性对照钉住「探针测的是这些模块,不是拼写」: ``quant.macro.overlay``(VRP regime 门,唯一
PASS 行)、``quant.model.ensemble``(5 src 消费方)、``quant.alpha.orthogonalize``(真实
src 消费方)、``quant.data.sentiment``(另一个同名前缀但不同的包,数据层,不在本票范围)
均须仍可 import;merged 后的 4 个 sentiment 函数名须已出现在 ``quant.macro.indicators``。
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


# --- quant.sit retired from src -------------------------------------------------------


def test_quant_sit_is_gone_from_src() -> None:
    assert find_spec("quant.sit") is None, "quant.sit 应已迁出 src(研究代码,0 src 消费方)"


def test_sit_reproduction_research_home_exists() -> None:
    assert (REPO / "research" / "sit_reproduction" / "reproduce.py").exists()
    assert (REPO / "research" / "sit_reproduction" / "sit" / "__init__.py").exists()


def test_pyproject_has_no_quant_sit_mypy_override() -> None:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "quant.sit.model" not in text
    assert "quant.sit.train" not in text


# --- quant.sentiment merged into quant.macro.indicators --------------------------------


def test_quant_sentiment_package_is_gone() -> None:
    assert find_spec("quant.sentiment") is None, (
        "quant.sentiment(因子化层,4 个纯函数)应已并入 quant.macro.indicators"
    )


@pytest.mark.parametrize(
    "name",
    ["rolling_percentile", "composite_index", "fear_greed_from_macro", "contrarian_signal"],
)
def test_sentiment_functions_now_live_in_macro_indicators(name: str) -> None:
    import quant.macro.indicators as indicators

    assert hasattr(indicators, name), f"{name} 应已并入 quant.macro.indicators"
    assert callable(getattr(indicators, name))


def test_macro_indicators_rolling_z_still_importable_positive_control() -> None:
    """rolling_z 是 macro.indicators 原生函数(sentiment 曾从这里再导出),必须原样在。"""
    from quant.macro.indicators import rolling_z

    assert callable(rolling_z)


# --- Grinold four: decay / breadth / forecast move, orthogonalize stays ----------------


@pytest.mark.parametrize(
    "module", ["quant.alpha.decay", "quant.alpha.breadth", "quant.alpha.forecast"]
)
def test_moved_grinold_modules_are_gone_from_src(module: str) -> None:
    assert find_spec(module) is None, f"{module} 应已迁出 src(0 src 消费方,无 ledger family)"


def test_grinold_alpha_dunder_all_shrinks() -> None:
    import quant.alpha as alpha

    for name in (
        "half_life",
        "ic_decay_profile",
        "mean_reversion_speed",
        "information_coefficient",
        "fundamental_law",
        "transfer_coefficient",
        "grinold_forecast",
    ):
        assert name not in alpha.__all__, f"{name} 的再导出应已从 quant.alpha.__all__ 移除"
        assert not hasattr(alpha, name)


def test_grinold_research_home_exists() -> None:
    for stem in ("grinold_decay", "grinold_breadth", "grinold_forecast"):
        assert (REPO / "research" / f"{stem}.py").exists()


def test_orthogonalize_stays_in_src_positive_control() -> None:
    """orthogonalize.py 不迁:gram_schmidt_orthogonalize 有真实 src 消费方(非 docstring)。"""
    assert find_spec("quant.alpha.orthogonalize") is not None

    from quant.alpha import gram_schmidt_orthogonalize, symmetric_orthogonalize

    assert callable(gram_schmidt_orthogonalize)
    assert callable(symmetric_orthogonalize)

    # earnings_preannouncement_v2 must still import & call it — the real consumer that
    # blocks the move.
    text = (REPO / "src" / "quant" / "alpha" / "earnings_preannouncement_v2.py").read_text(
        encoding="utf-8"
    )
    assert "from quant.alpha.orthogonalize import gram_schmidt_orthogonalize" in text


# --- Positive controls: untouched neighbours ------------------------------------------


def test_macro_overlay_still_importable_positive_control() -> None:
    assert find_spec("quant.macro.overlay") is not None


def test_model_ensemble_still_importable_positive_control() -> None:
    assert find_spec("quant.model.ensemble") is not None


def test_data_sentiment_package_still_importable_positive_control() -> None:
    """quant.data.sentiment 是数据采集层(另一个同名前缀的包),不在本票范围,必须原样在。"""
    assert find_spec("quant.data.sentiment") is not None

    from quant.data.sentiment.base import SENTIMENT_COLS

    assert SENTIMENT_COLS
