"""小研究包迁出 src(qs-6yyk.13,收缩 epic qs-6yyk)。

范围收窄(用户新判据,2026-08-18):静态「零 importer」不等于「没用」——agent 常临场用工具
取结果、不留档式 import,收缩只准删 RETIRED / OUTDATED / DUPLICATE,工具箱模块不迁出
``quant.*`` 命名空间。因此本票最终只做两组迁移:

* ``quant.sit``(876 LOC,7 文件): 唯一消费方 ``research/sit_reproduction/reproduce.py``;
  ledger family ``sit`` 3 REJECT(REJECT 复现包,而非工具箱)。``rg -l "import torch"
  src/quant`` 只命中 sit/*。迁到 ``research/sit_reproduction/sit/``(仍是包,供
  ``reproduce.py`` 相对导入)。
* ``quant.sentiment``(126 LOC): 0 src 消费方,自身 ``from quant.macro.indicators import
  rolling_z``——4 个纯函数与其目标模块本就是同一族(去重,而非"没用"),并入
  ``quant.macro.indicators``,包删除。

Grinold 四模块 ``quant.alpha.{decay,orthogonalize,breadth,forecast}``(287 LOC)**回退**:
最初审计判定 0 src 消费方(把 ``orthogonalize`` 也算了进去,后来发现
``gram_schmidt_orthogonalize`` 是工具箱函数(qs-6yyk 判据修正);消费方 epa_v2 已随 qs-6yyk.12 迁至 research/pods/podF2,
未迁);但 decay/breadth/forecast 属于研究工具箱(信号衰减/广度定律/Grinold 精化规则),
按新判据不因静态零 importer 而迁出——原样留在 ``quant.alpha``,不做任何改动。

这是收尾探针,不是 bug 探针: 同一 PR 内先红后绿,不带 xfail —— 永久回归守卫(有人再把
sit/sentiment 加回 src,或把 Grinold 四模块误迁出 src,会立刻红)。

阳性对照钉住「探针测的是这些模块,不是拼写」: ``quant.macro.overlay``(VRP regime 门,唯一
PASS 行)、``quant.model.ensemble``(5 src 消费方)、``quant.data.sentiment``(另一个同名
前缀但不同的包,数据层,不在本票范围)均须仍可 import;merged 后的 4 个 sentiment 函数名
须已出现在 ``quant.macro.indicators``;Grinold 四模块(含 ``orthogonalize``)须仍在
``quant.alpha`` 且 ``__all__`` 未变。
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


# --- Grinold four: reverted to src, positive controls only -----------------------------


@pytest.mark.parametrize(
    "module",
    [
        "quant.alpha.decay",
        "quant.alpha.breadth",
        "quant.alpha.forecast",
        "quant.alpha.orthogonalize",
    ],
)
def test_grinold_modules_stay_in_src_positive_control(module: str) -> None:
    """工具箱模块不因静态零 importer 迁出 quant.* 命名空间(用户判据,2026-08-18)。"""
    assert find_spec(module) is not None, f"{module} 应仍在 src(工具箱,不是 RETIRED/OUTDATED)"


def test_grinold_alpha_dunder_all_is_unchanged() -> None:
    import quant.alpha as alpha

    for name in (
        "half_life",
        "ic_decay_profile",
        "mean_reversion_speed",
        "information_coefficient",
        "fundamental_law",
        "transfer_coefficient",
        "grinold_forecast",
        "gram_schmidt_orthogonalize",
        "symmetric_orthogonalize",
    ):
        assert name in alpha.__all__, f"{name} 的再导出应仍在 quant.alpha.__all__"
        assert callable(getattr(alpha, name))


def test_no_grinold_research_home_leftover() -> None:
    """Grinold 四模块的 research/ 副本(此前迁移的产物)必须已清理,不留 orphan 文件。"""
    for stem in ("grinold_decay", "grinold_breadth", "grinold_forecast"):
        assert not (REPO / "research" / f"{stem}.py").exists()


def test_earnings_preannouncement_v2_still_imports_orthogonalize_from_src() -> None:
    """真实消费方(orthogonalize 不迁的原因)必须仍走 quant.alpha.orthogonalize。"""
    text = (
        REPO / "research" / "pods" / "podF2_preannounce_neutral" / "earnings_preannouncement_v2.py"
    ).read_text(encoding="utf-8")
    assert "from quant.alpha.orthogonalize import gram_schmidt_orthogonalize" in text


# --- Positive controls: untouched neighbours ------------------------------------------


def test_macro_overlay_still_importable_positive_control() -> None:
    assert find_spec("quant.macro.overlay") is not None


def test_model_ensemble_still_importable_positive_control() -> None:
    assert find_spec("quant.model.ensemble") is not None


def test_data_sentiment_package_still_importable_positive_control() -> None:
    """quant.data.sentiment 是数据采集层(另一个同名前缀的包),不在本票范围,必须原样在。"""
    assert find_spec("quant.data.sentiment") is not None

    from quant.data.sentiment.sources.alt_me_fng_src import SENTIMENT_COLS

    assert SENTIMENT_COLS
