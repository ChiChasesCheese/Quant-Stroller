"""一行自己记了「我的比率是按自融资算的,而没人说过我实际是什么」,记分板照样把它当成
未加限定的成绩(qs-e1nu.35 的姊妹洞:financing 侧)。

``Tearsheet.financing_undisclosed`` 与 ``beta_dominated`` 是同一个形状的两个字段:闸看见了、
行自己记下了,但 ``unreviewable_passes`` 的理由表里没有它,于是结论到不了记分板。
``gate_financing_disclosure`` 也是 warn-only(和 ``gate_report_beta_dominated`` 一样,而且
同样是对的 —— 一本真·自融资的 book 合法)。

主账实测(478 行):139 行记了 ``ts_financing_undisclosed``,其中 14 个 PASS 里有 1 行为 True ——
``multiasset_tsmom/deep_macro_trend_mop2012``(sharpe 0.606、residual alpha +0.638、
``financing_source=None``)。qs-e1nu.34/.35 修完之后,**它是整张榜上唯一未加限定的 PASS**。
而它是一本多资产趋势跟踪 book:按构造就是杠杆期货/多空,融资费不是舍入误差。

探针用合成 ledger:主张是关于**投影机制**的。
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, unreviewable_passes

_UNDISCLOSED = "probe_fin_undisclosed"  # 自记 financing_undisclosed=True
_DISCLOSED = "probe_fin_disclosed"  # 同样形状,但申报了融资来源


def _rows() -> pd.DataFrame:
    """两行都是 PASS、都有 span、都在下限之上、都是 alpha stack、都不是 beta 支配。

    刻意让 :func:`unreviewable_passes` 现有的四条理由**一条都不成立**,这样它若仍不标记,
    唯一的解释就是它不看 financing 申报 —— 而不是 fixture 恰好绕开了它。
    """
    base = {
        "verdict": "PASS",
        "stack": "alpha",
        "arm": "strategy",
        "ts_n_obs": 13412,
        "sharpe": 0.606,
        "ts_beta": -0.030,
        "ts_alpha_sharpe": 0.638,
        "ts_beta_dominated": False,
        "n_trials": 1,
    }
    return pd.DataFrame(
        [
            {
                **base,
                "exp_id": "probe_fin_a",
                "family": _UNDISCLOSED,
                "ts_financing_undisclosed": True,
                "financing_source": None,
            },
            {
                **base,
                "exp_id": "probe_fin_b",
                "family": _DISCLOSED,
                "ts_financing_undisclosed": False,
                "financing_source": "ibkr_margin",
            },
        ]
    )


def _flagged(ledger: pd.DataFrame) -> set[str]:
    return set(unreviewable_passes(ledger)["family"].astype(str))


def test_a_financing_undisclosed_pass_cannot_be_presented_as_an_unqualified_result() -> None:
    """核心契约:一行自己记下「我的比率是按自融资算的、而没人说过我实际是什么」之后,
    它就不能再以一个未加限定的成绩出现。"""
    assert _UNDISCLOSED in _flagged(_rows())


def test_a_disclosed_pass_is_never_flagged_positive_control() -> None:
    """阳性对照一:判据必须**能答对** —— 申报了融资来源的那行,今天不标、修好之后也不许标。"""
    assert _DISCLOSED not in _flagged(_rows())


def test_the_row_evades_all_four_existing_reasons_positive_control() -> None:
    """阳性对照二:钉住「为什么它今天躲得掉」,免得将来有人以为是 fixture 巧合。"""
    row = _rows().set_index("family").loc[_UNDISCLOSED]

    assert str(row["stack"]) == "alpha"  # no-benchmark 理由对 alpha 免除
    assert pd.notna(row["ts_n_obs"])  # no-span 理由不适用
    assert float(row["sharpe"]) > MIN_DEPLOYABLE_SHARPE  # below-floor 理由不适用
    assert not bool(row["ts_beta_dominated"])  # beta-dominated 理由不适用
    assert bool(row["ts_financing_undisclosed"])  # 而它确实没申报融资


def test_the_detector_can_fire_at_all_positive_control() -> None:
    """阳性对照三:``unreviewable_passes`` 在这个 fixture 上确实**够得着** —— 抹掉 span,
    它立刻被标出来。没有这一条,上面那条红可能只是「我构造的 DataFrame 根本没进函数」。"""
    rows = _rows()
    rows.loc[rows["family"] == _UNDISCLOSED, "ts_n_obs"] = pd.NA

    assert _UNDISCLOSED in _flagged(rows)
