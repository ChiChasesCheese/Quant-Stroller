"""一条无法复核的 PASS 不是成果(qs-tuyo / qs-4hvf)。

反事实审计(`research/counterfactual_no_gates.py`)查了 ledger 里全部 15 条 PASS:
**13 条没有记录样本跨度,9 条没有声明对照**。也就是说,对本仓大多数「成功」,你**没法检验**
它的样本够不够长、或它有没有打赢自己该打赢的东西。

后果可以指名道姓:「raw 腿打赢自己的 overlay」正是 `macro_vol_target_SPX` /
`macro_vol_target_momentum` 被判 REJECT 的理由,但同一形状在 `macro_vol_target`(0.785 >
0.782/0.767)和 `mvt_mom`(0.900 > 0.879/0.854)里过了 —— **它们不是通过了闸,是绕过了闸,
而绕过的方式只是没写 `benchmark=`**。

写入侧现在已经堵上(overlay 无 benchmark 直接 raise),但**历史行还挂在那里**,记分板照样把
它们当成果。所以这里定的是读取侧的契约:**闸没跑过的 PASS,必须显示为「不可复核」而不是
「confirmed」。** 沉默地展示它们,和当初沉默地跳过闸门是同一个错误的第二幕。
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, unreviewable_passes


def _led(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_an_overlay_pass_with_no_benchmark_is_unreviewable() -> None:
    """overlay 声明的是「相对裸腿的增量」;没有裸腿,那个主张根本没被检验过。"""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": 2500,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert row["exp_id"] == "e"
    assert "benchmark" in row["reason"]


def test_a_pass_with_no_recorded_span_is_unreviewable() -> None:
    """闸门的严格程度完全由样本长度决定;不知道长度就无法判断这条 PASS 站不站得住。"""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "alpha",
                "benchmark_sharpe": 0.5,
                "ts_n_obs": None,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "span" in row["reason"]


def test_a_pass_below_the_deployable_floor_is_flagged() -> None:
    """ΔSharpe 过闸不代表绝对水平可部署:实测有两行 PASS 的 Sharpe 是 0.102/0.189,
    只因基准更低(0.087)才过。"""
    led = _led(
        [
            {
                "exp_id": "tiny",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.102,
                "stack": "overlay",
                "benchmark_sharpe": 0.087,
                "ts_n_obs": 2500,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "floor" in row["reason"]
    assert MIN_DEPLOYABLE_SHARPE > 0.102


def test_a_fully_reviewable_pass_is_not_flagged() -> None:
    """这条闸必须能保持绿色——一直红等于没有闸。"""
    led = _led(
        [
            {
                "exp_id": "good",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": 0.5,
                "ts_n_obs": 2500,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_rejects_are_never_flagged() -> None:
    """只审查被当成成果的行。一条 REJECT 缺跨度是记账问题,不是有人据此下注。"""
    led = _led(
        [
            {
                "exp_id": "r",
                "family": "f",
                "verdict": "REJECT",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_an_alpha_stack_pass_needs_no_benchmark() -> None:
    """alpha 栈的判据是 DSR-vs-零,本来就不需要裸腿——不能把 overlay 的要求套到它头上。"""
    led = _led(
        [
            {
                "exp_id": "a",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "alpha",
                "benchmark_sharpe": None,
                "ts_n_obs": 2500,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_every_reason_is_reported_not_just_the_first() -> None:
    """一行可能同时缺跨度、缺对照、还低于下限;只报一条会让人修一遍再撞一次。"""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.05,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "benchmark" in row["reason"] and "span" in row["reason"] and "floor" in row["reason"]


def test_a_legacy_ledger_without_the_columns_does_not_crash() -> None:
    """迁移前的行连 stack/ts_n_obs 列都没有;缺列意味着**无法复核**,不是通过。"""
    led = _led([{"exp_id": "old", "family": "f", "verdict": "PASS", "sharpe": 0.9}])

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "span" in row["reason"]


def test_the_scoreboard_marks_them_rather_than_showing_a_clean_win() -> None:
    """记分板是给人看的那一面。把不可复核的 PASS 混在真 PASS 里展示,就是当初静默跳过闸门的第二幕。

    fixture 显式申报 ``arm="strategy"``:这两行考的是「PASS 可不可复核」,而未申报的 overlay 行
    在 qs-e1nu.23 之后连判决都不呈现(``unreviewable`` 也跟着掩掉 —— 那是从被压制的主张派生出来的
    评注)。不写 arm 的话这条测试会变成在考降级,而不是在考它自己声称的那件事。
    """
    from quant.experiment.ledger import scoreboard

    led = _led(
        [
            {
                "exp_id": "bypassed",
                "family": "fam_a",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "arm": "strategy",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
                "n_trials": 1,
            },
            {
                "exp_id": "solid",
                "family": "fam_b",
                "verdict": "PASS",
                "sharpe": 0.8,
                "stack": "overlay",
                "arm": "strategy",
                "benchmark_sharpe": 0.4,
                "ts_n_obs": 2500,
                "n_trials": 1,
            },
        ]
    )

    sb = scoreboard(led).set_index("family")

    assert bool(sb.loc["fam_a", "unreviewable"]) is True
    assert bool(sb.loc["fam_b", "unreviewable"]) is False
