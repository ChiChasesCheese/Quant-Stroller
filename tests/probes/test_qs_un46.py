"""同一条 ledger 行里的两个 Sharpe 跑在不同样本上,而没有任何一列说出这件事(qs-un46)。

`finish_experiment` 把 tearsheet 的 summary 以 ``ts_`` 前缀**摊平进同一条 ledger 行**
(harness.py 的 ``{f"ts_{k}": v for k, v in tearsheet_summary.items() ...}``,f-string 拼的,
所以 grep ``ts_sharpe`` 在 src/ 里一个都搜不到 —— 这条差点让我把这个主张误判成假)。于是一行里:

* ``sharpe`` —— `compute_metrics((1 + oos).cumprod())`,即 OOS **全样本**,但经过
  equity 往返后 `pct_change().dropna()` **掉了第一根**;
* ``ts_sharpe`` —— `strategy_tearsheet` 先 ``pd.concat({...}).dropna()`` 与 benchmark
  **内联**,只在两者共同日期上统计。benchmark 覆盖越短,这个样本越小。

两个数、两个样本、一行、**没有任何一列记录各自的 n**。读一条 PASS 的人无法回答
「这个 0.675 是哪个口径」,除非去读四个文件。

第三个口径在闸里:`deflated_sharpe_gate` 拿的是 `pre.oos` 原样(N 根,没掉第一根),
所以判决用的 sr 和这一行报的 sharpe 也不是同一个数。第四个是 `reconcile._sharpe`
(``ddof=0``,全仓其余地方是 ``ddof=1``),它不写 ledger,但同名同姓。

探针钉的是**可读性契约**:一行里并存的两个 Sharpe,必须能被读出它们各自的样本。
不钉「必须相等」—— 它们本来就该不等(基准相对统计只在重叠期有意义),问题是**没说**。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.metrics import compute_metrics
from quant.experiment.tearsheet import strategy_tearsheet

_PPY = 252


def _oos_and_short_benchmark() -> tuple[pd.Series, pd.Series]:
    """一条 500 根的策略收益 + 一条只覆盖后 200 根的基准。

    「基准比策略短」不是构造出来的极端:新上市的 ETF 基准、换过基准口径的 family、
    以及任何 OOS 起点早于基准可得日期的书,都是这个形状。
    """
    idx = pd.date_range("2020-01-01", periods=500, freq="B", tz="UTC")
    rng = np.random.default_rng(19)
    oos = pd.Series(rng.normal(0.0006, 0.010, len(idx)), index=idx)
    bench = pd.Series(rng.normal(0.0002, 0.008, 200), index=idx[-200:])
    return oos, bench


def _row_shaped_like_the_ledger() -> dict[str, object]:
    """复刻 harness 摊平那一步 —— 断言的对象是**行的形状**,不是某个私有函数。"""
    oos, bench = _oos_and_short_benchmark()
    ts = strategy_tearsheet(oos, benchmark=bench, periods_per_year=_PPY).summary()
    return {
        "sharpe": compute_metrics((1 + oos).cumprod(), periods_per_year=_PPY).sharpe,
        **{f"ts_{k}": v for k, v in ts.items() if not isinstance(v, str)},
    }


@pytest.mark.xfail(strict=True, reason="qs-un46: 一行里两个 Sharpe,但只有一个样本量可读")
def test_every_sharpe_on_a_ledger_row_states_its_own_sample() -> None:
    """核心契约:同一行里的每个 Sharpe 都要能被读出它跑在多少根上。

    今天只有 ``ts_n_obs`` 存在;全样本那个 ``sharpe`` 没有配套的 ``n_obs``,
    于是两个数看起来平级,实际口径不同。
    """
    row = _row_shaped_like_the_ledger()

    assert "n_obs" in row and "ts_n_obs" in row


def test_the_two_sharpes_really_do_differ_positive_control() -> None:
    """阳性对照:它们**确实**是两个不同的数,不是同一个值抄了两遍。

    没有这一条,上面那条红可能只是「少写了一列冗余信息」;正因为两个数不同,
    缺少样本标注才让这一行不可读。
    """
    row = _row_shaped_like_the_ledger()

    assert row["ts_n_obs"] == 200  # 内联后只剩基准覆盖的那段
    assert abs(float(row["sharpe"]) - float(row["ts_sharpe"])) > 0.05


def test_the_gate_sees_a_third_sample_positive_control() -> None:
    """第二个阳性对照:判决用的 sr 跟这一行报的 sharpe 也不是一个数。

    `deflated_sharpe_gate` 收的是原始 `oos`(N 根);ledger 的 `sharpe` 经 equity 往返
    掉了第一根(N-1 根)。差值通常很小 —— 这一条刻意断言的是**不等**而不是「差多少」,
    因为幅度取决于第一根的取值,把它写死会变成一个和缺陷无关的脆弱数字。
    """
    oos, _ = _oos_and_short_benchmark()

    ledger_sharpe = compute_metrics((1 + oos).cumprod(), periods_per_year=_PPY).sharpe
    gate_sr = float(oos.mean() / oos.std() * np.sqrt(_PPY))

    assert len((1 + oos).cumprod().pct_change().dropna()) == len(oos) - 1
    assert ledger_sharpe != gate_sr


def test_a_fourth_spelling_exists_with_a_different_ddof_positive_control() -> None:
    """第三个阳性对照:`reconcile._sharpe` 用 ``ddof=0``,与全仓其余地方相反。

    它不写 ledger,所以不在上面那条主张的范围内 —— 但它同名,而「同名不同义」正是
    这张票要消灭的东西。钉住它,免得日后有人把它当成那个"唯一定义"来复用。
    """
    from quant.experiment.reconcile import _sharpe as reconcile_sharpe

    oos, _ = _oos_and_short_benchmark()

    ddof1 = float(oos.mean() / oos.std() * np.sqrt(_PPY))

    assert reconcile_sharpe(oos, _PPY) != ddof1
