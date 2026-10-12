"""同一个模块里,「未定义的 Sharpe」有两个不同的值(qs-bzon)。

qs-pbbj(#555)把 `_col_sharpe` 的零方差列从 `0.0` 改成 `-inf`,理由写在它自己的 docstring 里:
把未定义 Sharpe 填成 0 会让**「现金」列在每个分割上同时是 IS 与 OOS 最优**,IS-argmax 于是选中
那个非策略,pbo 退化成现金的排名稳定性(一次纯亏损的 sweep 报出 `pbo = 0.0`)。

同一类误导在 `_series_sharpe`(CPCV 重构路径的 Sharpe)里还在:零方差路径返回 `0.0`。
它只进**报告**、不进选择,所以 #555 没跟着改(diff 只含任务所需)。但报告里一条平坦路径显示
Sharpe **0.0** 而不是「未定义」,读者会把它当成一次真实测量 —— 而 `path_sharpe` 是一张
paths x configs 的表,任何人拿它 `.mean()` 排个序,`0.0` 就会把一条惰性配置排到**所有亏损
配置之上**。这正是 #555 在隔壁那一列上已经杀过一次的失败模式。

**为什么对齐成 `-inf` 而不是 `NaN`**:`NaN` 会被 `.mean()` / `.max()` 之类**静默跳过**,
于是那条惰性路径干脆从排序里消失 —— 那是**宽松**方向。`-inf` 与 `_col_sharpe` 同义,
且在这里是保守方向:一条从不移动的路径不该赢过任何真的承担了风险的路径。同一个模块里
「未定义的 Sharpe」应当只有一个意思。

探针走**公开 API**(`cpcv_pbo`)而不是直接调私有函数,这样它钉的是使用者看得见的那张表。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.overfitting import _col_sharpe, _series_sharpe, cpcv_pbo

_N = 1200
_GROUPS = 6
_TEST_GROUPS = 2


def _matrix_with_an_inert_config() -> pd.DataFrame:
    """三条真的会动的配置 + 一条**从不移动**的(「持有现金」)。

    「惰性列」不是构造出来的极端:一个参数把仓位压到零的格点、一条被风控全程否决的书、
    一个在这段窗口里从未触发的信号,都是这个形状。
    """
    idx = pd.date_range("2020-01-01", periods=_N, freq="B", tz="UTC")
    rng = np.random.default_rng(11)
    cols = {f"live{i}": rng.normal(-0.0004, 0.01, _N) for i in range(3)}  # 三条真亏损的
    cols["cash"] = np.zeros(_N)  # 零方差 => Sharpe 未定义
    return pd.DataFrame(cols, index=idx)


def test_a_flat_path_is_not_reported_as_sharpe_zero() -> None:
    """核心契约:平坦路径的 Sharpe 是**未定义**,不是 0.0。"""
    rep = cpcv_pbo(_matrix_with_an_inert_config(), n_groups=_GROUPS, n_test_groups=_TEST_GROUPS)
    path_sharpe = rep["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)

    cash = path_sharpe["cash"]

    assert not (cash == 0.0).any(), f"惰性配置被报成了真实测量值 0.0:\n{cash}"


def test_the_inert_config_would_outrank_real_losses_positive_control() -> None:
    """阳性对照一:这**确实**会改变排序 —— 不是一条无害的美化。

    三条真配置在这段窗口里都是亏的,所以只要现金记 0.0,它就是 `path_sharpe.mean()` 的头名:
    一条从不承担风险的路径排在每一条真的承担了风险的路径之上。
    """
    rep = cpcv_pbo(_matrix_with_an_inert_config(), n_groups=_GROUPS, n_test_groups=_TEST_GROUPS)
    path_sharpe = rep["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)

    live = path_sharpe[[c for c in path_sharpe.columns if c != "cash"]]

    assert (live.mean() < 0).all(), "三条真配置本该都是负 Sharpe,夹具没搭对"
    # 这是一句关于**数字 0.0** 的陈述,不是关于 `_series_sharpe` 的 —— 所以它在修复前后都成立,
    # 而它证明的正是「填 0.0」的后果是真的:那条从不动的列会排在每一条真亏损之上。
    assert float(live.mean().max()) < 0.0, "夹具没搭对:0.0 本该压过每一条真亏损"


def test_the_neighbouring_column_scorer_already_says_undefined_positive_control() -> None:
    """阳性对照二:**同一个模块**里的隔壁那把尺子早就答对了。

    `_col_sharpe` 对同一条零方差列给 `-inf`。这条同时证明:①「未定义」在这里有现成的语义,
    ②所以上面那条红是**两把尺子不一致**,而不是「Sharpe 本来就没法定义」。
    """
    block = _matrix_with_an_inert_config()

    scored = _col_sharpe(block)

    assert scored["cash"] == -np.inf
    assert np.isfinite(scored.drop("cash")).all()


def test_a_moving_path_is_untouched_positive_control() -> None:
    """阳性对照三:非退化路径逐位不变 —— 这不是一次「把所有数都改一遍」的改动。"""
    x = pd.Series([0.01, -0.02, 0.03, 0.005, -0.001])

    assert _series_sharpe(x) == float(x.mean() / x.std(ddof=0))
