"""对照臂以策略臂身份注册,于是「打不打得过基准」这一列静默变成 NaN(qs-sa5e)。

`qs-9fp2` 修好 arm/benchmark 之后已重判 5 族,`top_*`(attention flow overlay)那一组没改:
`top_cn_issuance` 2 行 PASS(cn.stock,ppy=242)、`top_funding_saturation` 2 行 PASS
(crypto.spot,ppy=365)。它们各自的 `*_base_ma200` 对照臂**仍以策略臂身份注册**。

后果不是"少了一列":`scoreboard` 的 `_headline_idx` 取的是 `arm == "strategy"` 里 Sharpe
最高的那行。对照臂没标 `arm='control'` 时,它就成了**同一个 family 里的一个候选头条**,
而 `control_sharpe` 因为找不到任何对照臂而变成 NaN —— 于是 `beats_control` 也就无从判断。

一个 family 的整个立意就是「叠加这个 overlay 比裸腿好」。`beats_control` 是 NaN 的时候,
这句话**没有被检验过**,而榜单仍然把它显示成一行 PASS。这与 `unreviewable_passes`
(qs-tuyo)守的是同一件事的另一面:那道闸看的是 `benchmark_sharpe` 缺不缺,
这里缺的是**对照臂本身的身份**,两者都能让一行 PASS 变得不可复核。

探针用合成 ledger:主张是关于**榜单机制**的,不是关于 fornax 上那四行具体数据的。

**这条主张被我自己证否了两次,值得完整记下来。**

第一次:原主张是「overlay family 必须报得出对照臂的成绩」—— 那要求代码**读心**。
对照臂被注册成策略臂时,没有任何信息能让 `scoreboard` 认出它;把标签改回去是**数据**
修复(在 fornax 上重跑那五个脚本)。一条要求代码做做不到的事的主张不是缺陷主张,是许愿。

第二次:我据此给 `unreviewable_passes` 加了一条 `no control arm` 理由,**既有测试当场
把它打回来了** —— `test_a_fully_reviewable_pass_is_not_flagged` 那条 fixture 声明了
`benchmark_sharpe`(overlay 闸确实跑过并收了 ΔSharpe),没有对照臂**也是可复核的**。
我的判据会对它误报,而一道会误报的闸第一次误报之后就会被调宽或绕开。

**结论:这里没有代码缺陷。** 实测这四行的形状(overlay + PASS + 无 `benchmark_sharpe`),
既有的 `unreviewable_passes` 已经报出 `no benchmark (overlay gate never ran)` ——
榜单**没有**静默把它们当成赢。剩下的是重跑取诚实判决,那是研究任务不是缺陷。

本文件因此退化成**回归守卫**:钉住 arm/control 机制本身还工作,以及那四行的形状确实会被
既有闸接住。
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import scoreboard

_FAMILY = "probe_qs_sa5e_top_overlay"


def _rows(*, control_declared: bool) -> pd.DataFrame:
    """一个 overlay family:一条策略臂 + 一条基准臂(*_base_ma200)。

    `control_declared=False` 复刻 top_* 的现状 —— 基准臂也标成 strategy。
    两种情形的**数字完全相同**,只有对照臂的身份不同。
    """
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_sa5e_overlay",
                "family": _FAMILY,
                "verdict": "PASS",
                "sharpe": 0.62,
                "stack": "overlay",
                "arm": "strategy",
                "ts_n_obs": 900,
                "benchmark_sharpe": 0.55,
                "n_trials": 1,
            },
            {
                "exp_id": "probe_sa5e_base_ma200",
                "family": _FAMILY,
                "verdict": "REJECT",
                "sharpe": 0.55,
                "stack": "overlay",
                "arm": "control" if control_declared else "strategy",
                "ts_n_obs": 900,
                "n_trials": 1,
            },
        ]
    )


def _headline(control_declared: bool) -> pd.Series:
    board = scoreboard(_rows(control_declared=control_declared))
    return board[board["family"] == _FAMILY].iloc[0]


def test_the_existing_gate_already_catches_this_shape() -> None:
    """这四行**没有**被静默展示成赢 —— 既有的 `unreviewable_passes` 已经接住了它们。

    这就是本票没有代码缺陷的证据:形状是 overlay + PASS + 无 `benchmark_sharpe`,
    既有闸报 `no benchmark (overlay gate never ran)`。我一度想再加一条
    `no control arm` 理由,被既有测试证否 —— 声明了 benchmark 的行没有对照臂**也是**
    可复核的,那条判据会误报。
    """
    from quant.experiment.ledger import unreviewable_passes

    rows = _rows(control_declared=False).drop(columns=["benchmark_sharpe"])

    flagged = unreviewable_passes(rows)

    assert len(flagged) >= 1
    assert "no benchmark" in str(flagged.iloc[0]["reason"])


def test_declaring_the_arm_fixes_it_positive_control() -> None:
    """阳性对照 —— 也是这张票的论证本身。

    **同样两行、同样的数字**,只把对照臂标成 `arm='control'`,`control_sharpe` 就出现了。
    所以缺的不是数据,是一个字段。
    """
    row = _headline(control_declared=True)

    assert float(row["control_sharpe"]) == 0.55
    assert bool(row["beats_control"]) is True


def test_the_headline_is_still_the_strategy_arm_positive_control() -> None:
    """第二个阳性对照:榜单机制本身没坏 —— 头条仍然取策略臂,不会被对照臂顶掉。

    没有这一条,上面那条红可能只是「这个 family 根本没进榜」,探针就在量别的东西。
    """
    for declared in (True, False):
        # 榜单不带 exp_id,用 Sharpe 区分:策略臂 0.62 vs 对照臂 0.55
        assert float(_headline(declared)["sharpe"]) == 0.62


def test_a_control_arm_can_outscore_the_strategy_positive_control() -> None:
    """第三个阳性对照:把这一列的**用途**钉住 —— 它必须能报出坏消息。

    对照臂反超时 `beats_control` 要是 False。一个只会报 True 的列没有信息量,
    而「裸腿打赢了自己的 overlay」正是 macro_vol_target 那两族被 REJECT 的原因。
    """
    rows = _rows(control_declared=True)
    rows.loc[rows["exp_id"] == "probe_sa5e_base_ma200", "sharpe"] = 0.90

    board = scoreboard(rows)
    row = board[board["family"] == _FAMILY].iloc[0]

    assert bool(row["beats_control"]) is False
