"""一行自己记了「我的 Sharpe 基本上是 beta」,而记分板仍按绝对 Sharpe 把它排在真 alpha 之上
(qs-e1nu.35)。

``quant.experiment.harness`` 落 ``ts_*`` 扁平列时,注释写明了理由(harness.py:931-935):

    ...so the scoreboard can rank on ALPHA instead of an absolute Sharpe that may be mostly
    market beta.

**这个意图从来没有实现。** :func:`quant.experiment.ledger.scoreboard` 只读 ``sharpe``,
从不读 ``ts_alpha_sharpe`` / ``ts_beta_dominated``;而 :func:`unreviewable_passes` ——
本仓「这一行不能当成赢」的既有通道 —— 的三条理由(no benchmark / no span / below floor)
恰好一条都不覆盖 beta 支配。

主账实测(478 行,14 个 PASS,其中只有 3 行留下了 tearsheet):

===================================  ======  ========  ===============  ==========
row                                  sharpe  ts_beta   ts_alpha_sharpe  dominated
===================================  ======  ========  ===============  ==========
cn_ew_bench/podM_synthetic_ewbench    2.645     1.004           -3.883  True
risk_parity/risk_parity_sleeve        0.688     0.939           -1.428  True
multiasset_tsmom/deep_macro_trend     0.606    -0.030           +0.638  False
===================================  ======  ========  ===============  ==========

两条 beta 支配、residual alpha 为**负**的行,排在唯一一条 residual alpha 为正的行之上。
而且这两行都明确申报了 ``arm="strategy"`` —— PR #662 的 arm 规则按设计碰不到它们,所以这
不是 #662 漏修的,是**另一个洞**。

闸看见了并且记了:``gate_report_beta_dominated`` 对这两行都是 ``warn``。但它 WARN by design
(``tearsheet.report_gate``:"Never itself a FAIL: a deliberate beta-tilt pod is legitimate"),
而那个理由是**对的** —— 争点不在闸该不该 FAIL,而在记分板不该拿绝对 Sharpe 排名:故意的
beta 倾斜 pod 合法,但它不该排在真 alpha 前面,更不该以「本方向试出了什么」的身份出现。

探针用合成 ledger:主张是关于**投影机制**的。
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, scoreboard, unreviewable_passes

_BETA_BOOK = "probe_e1nu35_beta_book"  # 等权基准形状:beta~1,residual alpha 为负
_REAL_ALPHA = "probe_e1nu35_real_alpha"  # 低绝对 Sharpe,但 residual alpha 为正


def _rows() -> pd.DataFrame:
    """两行都是 PASS、都有 span、都在 MIN_DEPLOYABLE_SHARPE 之上、都是 alpha stack。

    刻意让 :func:`unreviewable_passes` 现有的三条理由**一条都不成立**,这样它若仍不标记,
    唯一的解释就是它不看 beta 支配 —— 而不是 fixture 恰好绕开了它。
    """
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_e1nu35_ewbench",
                "family": _BETA_BOOK,
                "verdict": "PASS",
                "sharpe": 2.645,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 450,
                "ts_sharpe": 2.645,
                "ts_beta": 1.004,
                "ts_alpha_sharpe": -3.883,
                "ts_beta_dominated": True,
                "n_trials": 1,
            },
            {
                "exp_id": "probe_e1nu35_trend",
                "family": _REAL_ALPHA,
                "verdict": "PASS",
                "sharpe": 0.606,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 13412,
                "ts_sharpe": 0.606,
                "ts_beta": -0.030,
                "ts_alpha_sharpe": 0.638,
                "ts_beta_dominated": False,
                "n_trials": 1,
            },
        ]
    )


def _flagged(ledger: pd.DataFrame) -> set[str]:
    return set(unreviewable_passes(ledger)["family"].astype(str))


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.35: PASS 行自记 ts_beta_dominated=True,unreviewable_passes 三条理由都不覆盖",
)
def test_a_beta_dominated_pass_cannot_be_presented_as_an_unqualified_result() -> None:
    """核心契约:一行自己记下「我的 Sharpe 主要是 beta、residual alpha 是负的」之后,
    它就不能再以一个未加限定的成绩出现。

    ``unreviewable_passes`` 的文档说它管的是「PASS rows nobody can check」,并且第三条理由
    (below floor)守的正是「清了 delta 不等于绝对水平值得交易」。beta 支配是同一件事的另一
    半:绝对水平够高,但那个高度不是这条策略挣来的。
    """
    assert _BETA_BOOK in _flagged(_rows())


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.35: scoreboard 输出里没有任何一列源自 ts_alpha_sharpe",
)
def test_the_scoreboard_exposes_the_alpha_it_says_it_exists_to_rank_on() -> None:
    """第二条主张,直取 ``harness.py:931-935`` 那句话的字面意思。

    那段注释说落 ``ts_*`` 扁平列是「so the scoreboard can rank on ALPHA instead of an
    absolute Sharpe that may be mostly market beta」。那么记分板上**至少要有一列**承载这个
    alpha —— 今天一列都没有:``scoreboard()`` 把 ``ts_alpha_sharpe`` 整个丢掉了,读者在榜上
    无从知道榜首那一行的 residual alpha 是 **-3.883**。

    这条比上面那条更直接:上面问「有没有被标记」,这条问「这个数字在不在」。修好其中任何
    一条都会 XPASS,正是想要的收尾压力。
    """
    board = scoreboard(_rows())

    assert [c for c in board.columns if "alpha" in str(c).lower()]


def test_the_alpha_number_is_present_in_the_ledger_positive_control() -> None:
    """阳性对照:榜上没有**不是因为账上没有**。

    数据就在那一行里,而且这一行的绝对 Sharpe 是全表最高的 —— 所以只要按 ``sharpe`` 排名,
    它必然是头名。这三个断言在修好之后**仍然成立**(修的是投影,不是这一行的数字)。
    """
    rows = _rows()
    beta = rows.set_index("family").loc[_BETA_BOOK]

    assert float(beta["ts_alpha_sharpe"]) == -3.883
    assert float(beta["ts_beta"]) > 1.0
    assert float(beta["sharpe"]) == float(rows["sharpe"].max())


def test_the_detector_can_fire_at_all_positive_control() -> None:
    """阳性对照一:``unreviewable_passes`` 在这个 fixture 上确实**够得着** —— 把 beta 那行的
    span 抹掉,它立刻被标出来。

    没有这一条,上面那条红可能只是「我构造的 DataFrame 根本没进函数」。
    """
    rows = _rows()
    rows.loc[rows["family"] == _BETA_BOOK, "ts_n_obs"] = pd.NA

    assert _BETA_BOOK in _flagged(rows)


def test_a_positive_alpha_pass_is_never_flagged_positive_control() -> None:
    """阳性对照二:判据必须**能答对** —— residual alpha 为正、样本充足的那行,今天不标、
    修好之后也不许标。一个把所有 PASS 都标掉的检测器等于没有检测器。
    """
    assert _REAL_ALPHA not in _flagged(_rows())


def test_the_beta_row_evades_all_three_existing_reasons_positive_control() -> None:
    """阳性对照三:钉住「为什么它今天躲得掉」,免得将来有人以为是 fixture 巧合。

    三条既有理由逐条不成立:它是 alpha stack(no-benchmark 理由对 alpha 免除)、它有 span、
    它的绝对 Sharpe 远在下限之上 —— 于是绝对 Sharpe 越高越安全,这正是本票要修的反常。
    """
    beta_row = _rows().set_index("family").loc[_BETA_BOOK]

    assert str(beta_row["stack"]) == "alpha"  # no-benchmark 理由不适用
    assert pd.notna(beta_row["ts_n_obs"])  # no-span 理由不适用
    assert float(beta_row["sharpe"]) > MIN_DEPLOYABLE_SHARPE  # below-floor 理由不适用
    assert float(beta_row["ts_alpha_sharpe"]) < 0.0  # 而它的 residual alpha 其实是负的
