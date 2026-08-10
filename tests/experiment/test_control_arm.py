"""对照臂不得冒充家族成果(qs-armc)。

事故驱动。审计 384 行 ledger 时发现:e2e 脚本习惯把策略臂和对照臂(buy-and-hold、未叠加的
`raw` 腿、MA200 过滤器)写进**同一个 family**,而 scoreboard 取的是 family 内的 max Sharpe。
代价是可数的:

* 8 个家族的「最佳一行」就是它自己的对照;
* 31 个 PASS 里 7 行本身是基准(`e2e_mvt_raw`、`e2e_vrp_buy_hold`、`..._base_ma200` …);
* `macro_vol_target` / `macro_overlay` / `mvt_` / `high52w_timing` 四族的策略臂**打不过自己
  声明的对照**,却全部记着 PASS —— `high52w_timing` 的思路闸本来就写着「必须打败 MA200」。

刻意**不**做的事:对照臂照旧计入 `family_history` 的 trial 费用。剔除它会让闸门变松,而
`family_history` 的契约是「绝不放宽」;多收一点费是保守方向。
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest

from quant.experiment.ledger import ARM_UNDECLARED, ARMS, VERDICT_UNDECLARED, scoreboard


def _row(
    family: str, exp_id: str, sharpe: float, arm: str, verdict: str = "PASS"
) -> dict[str, object]:
    return {
        "exp_id": exp_id,
        "family": family,
        "arm": arm,
        "verdict": verdict,
        "sharpe": sharpe,
        "n_trials": 2,
        "n_trials_effective": 2,
        "n_trials_effective_scope": "local",
        "stack": "overlay",
        "market": "us.stock",
        "dsr_prob": 0.99,
    }


def test_arms_vocabulary_is_closed() -> None:
    assert ARMS == ("strategy", "control")


def test_the_control_never_becomes_the_family_headline() -> None:
    """本仓真实事故的最小复现:对照 0.900 高于策略 0.879,记分板必须报策略那一行。"""
    led = pd.DataFrame(
        [
            _row("macro_vol_target", "mvt_macro_vt", 0.879, "strategy"),
            _row("macro_vol_target", "mvt_raw", 0.900, "control"),
        ]
    )
    sb = scoreboard(led)
    assert len(sb) == 1
    row = sb.iloc[0]
    assert row["sharpe"] == pytest.approx(0.879)
    assert row["control_sharpe"] == pytest.approx(0.900)
    assert row["beats_control"] is False or bool(row["beats_control"]) is False
    # 全部运行次数照旧计入,对照臂并没有从账上消失
    assert int(row["n_runs"]) == 2


def test_a_real_improvement_reads_as_true() -> None:
    led = pd.DataFrame(
        [
            _row("vrp_multihorizon_realvol", "vrp_ewma", 1.000, "strategy"),
            _row("vrp_multihorizon_realvol", "vrp_buy_hold", 0.818, "control"),
        ]
    )
    row = scoreboard(led).iloc[0]
    assert bool(row["beats_control"]) is True


def test_no_declared_control_is_not_the_same_as_passing() -> None:
    """没声明对照 = 没人验证过它比什么都不做更好。必须是 <NA>,不能是 True。"""
    led = pd.DataFrame([_row("overnight_anom_ts_etf", "on_w40", 1.167, "strategy")])
    row = scoreboard(led).iloc[0]
    assert pd.isna(row["beats_control"])
    assert pd.isna(row["control_sharpe"])


def test_a_pre_arm_row_is_still_a_candidate_when_its_claim_is_not_comparative() -> None:
    """整段 pre-arm 历史不因收紧被掏空(qs-e1nu.23)。

    alpha 的判决是「vs 零」,它是哪只臂并不改变那个数字的含义,所以在**没有任何申报**的
    family 里,未申报的 alpha 行仍按候选读。收紧只落在两处判据上:family 已经会申报了,
    或者判决本身是比较性的(overlay)。"""
    led = pd.DataFrame(
        [
            {
                "exp_id": "legacy",
                "family": "some_alpha",
                "verdict": "PASS",
                "sharpe": 0.7,
                "n_trials": 1,
                "n_trials_effective": 1,
                "n_trials_effective_scope": "local",
            }
        ]
    )
    sb = scoreboard(led)
    assert len(sb) == 1
    assert sb.iloc[0]["sharpe"] == pytest.approx(0.7)
    assert pd.isna(sb.iloc[0]["beats_control"])


def test_a_family_with_only_a_control_still_appears_but_claims_nothing() -> None:
    """只有对照臂的家族不该从记分板上消失(静默丢行会藏掉已经做过的工作),但它也没有
    任何可判决的候选 —— 所以行留着,主张列一律不呈现(qs-e1nu.23)。

    收紧前这一行的 ``sharpe`` 列写着 0.5,而 0.5 是**对照臂**跑出来的数;记分板的
    ``sharpe`` 列读作「这个方向试出了什么」,把基准的数字填进去正是 qs-armc 要禁的
    冒名。对照臂的成绩本来就有 ``control_sharpe`` 列可看,不需要冒充家族成果。"""
    led = pd.DataFrame([_row("probe_only_control", "ctrl", 0.5, "control", verdict="REJECT")])
    sb = scoreboard(led)
    assert list(sb["family"]) == ["probe_only_control"]
    assert pd.isna(sb.iloc[0]["sharpe"]), "没有候选臂 = 没有可报的成绩"
    assert sb.iloc[0]["verdict"] == VERDICT_UNDECLARED
    assert sb.iloc[0]["control_sharpe"] == pytest.approx(0.5)  # 对照的数字仍然看得见
    assert int(sb.iloc[0]["n_runs"]) == 1, "做过的工作一次都不许从账上消失"


def test_an_undeclared_row_never_impersonates_a_declared_familys_candidate() -> None:
    """qs-e1nu.23 的实测形状:family 已经会申报 arm 了,那条始终没申报的行就是陈旧行。

    ``top_overlay_rig`` 重跑把四条 naive 基线申报为 control,而两行 look-ahead oracle
    (脚本 docstring 自认 "never a result")重跑够不到、arm 始终空 —— 它们曾是整个
    overlay 段的第一名。已经会申报的 family 里,沉默不是 legacy,是陈旧。"""
    led = pd.DataFrame(
        [
            _row("rig", "rig_naked_control", 0.610, "control", verdict="REJECT"),
            _row("rig", "rig_base_ma200", 0.490, "control", verdict="REJECT"),
            {**_row("rig", "rig_oracle", 1.010, "control", verdict="PASS"), "arm": None},
        ]
    )
    row = scoreboard(led).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED
    assert pd.isna(row["sharpe"]), "1.010 是 arm 空的陈旧行,不许当成 family 的成绩"
    assert pd.isna(row["beats_control"]), "没有候选可比 —— False 会读成「候选输了」"
    assert int(row["n_runs"]) == 3


def test_an_undeclared_overlay_row_cannot_carry_a_comparative_claim() -> None:
    """``top_cn_issuance`` 的形状:六行 arm 全空,榜首是它自己的对照臂。

    overlay 的 PASS 意思是「比裸腿多赚了 ΔSharpe」。一行不说自己站哪侧,这个主张就
    无从成立 —— 而 ``benchmark_sharpe`` 分辨不了:rig 给对照臂也写 ``benchmark=``,
    ``top_cn_issuance_base_voltarget`` 正是记着 benchmark 的对照臂拿了 PASS。"""
    led = pd.DataFrame(
        [
            {**_row("iss", "iss_base_voltarget", 0.447, "control", verdict="PASS"), "arm": None},
            {**_row("iss", "iss_derisk_1", 0.403, "strategy", verdict="REJECT"), "arm": None},
        ]
    )
    row = scoreboard(led).iloc[0]
    assert row["arm"] == ARM_UNDECLARED
    assert row["verdict"] == VERDICT_UNDECLARED


def test_the_board_says_whose_number_the_headline_is() -> None:
    """读者不该需要翻日志才知道榜首那一行是不是申报过的候选。"""
    led = pd.DataFrame(
        [
            _row("declared", "d_strat", 0.9, "strategy"),
            {**_row("legacy_alpha", "l1", 0.7, "strategy"), "arm": None, "stack": "alpha"},
        ]
    )
    sb = scoreboard(led).set_index("family")
    assert sb.loc["declared", "arm"] == "strategy"
    assert sb.loc["legacy_alpha", "arm"] == ARM_UNDECLARED
    assert ARM_UNDECLARED not in ARMS, "「未申报」是投影的渲染,不是可申报的臂"


def test_the_demotion_survives_whatever_dtype_the_ledger_happens_to_have() -> None:
    """被掩的列 dtype 是**数据**决定的:一个每行都记了 ``deployable`` 的账本会给出 numpy
    bool 列,而往 numpy bool 里写 ``pd.NA`` 在 pandas 2 是 FutureWarning、将来直接抛。
    这条钉住掩码走 ``Series.where``(正常升型),而不是 ``.loc`` 就地赋值。"""
    led = pd.DataFrame(
        [
            {**_row("fam", "a", 0.5, "control"), "deployable": True},
            {**_row("fam", "b", 0.4, "control"), "deployable": False},
        ]
    )
    assert led["deployable"].dtype == bool  # fixture 真的给出了 numpy bool 列
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        row = scoreboard(led).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED
    assert row["deployable"] is pd.NA, "掩掉的 deployable 要是 <NA>,不是 nan"


def test_the_demotion_never_shrinks_the_honest_n() -> None:
    """**绝不放宽**:降级只在投影侧,累计计费一分不许少收(ADR-0004 动投影不动日志)。"""
    rows = [
        {**_row("rig", "rig_ctrl", 0.61, "control", verdict="REJECT"), "n_trials_effective": 30},
        {**_row("rig", "rig_stale", 1.01, "control", verdict="PASS"), "arm": None},
    ]
    rows[1]["n_trials_effective"] = 10
    row = scoreboard(pd.DataFrame(rows)).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED  # 降级确实发生了
    assert int(row["cum_trials"]) == 30, "cum_trials 是诚实 N,降级不许让它变小"
    assert int(row["n_runs"]) == 2, "两次搜索都发生过"


def test_the_demotion_takes_the_commentary_on_the_claim_with_it() -> None:
    """``unreviewable`` 是**从被掩掉的那一行派生出来的 claim**,不许留在原地(qs-e1nu.23)。

    ``True`` 在说「这个 PASS 复核不了」,``False`` 更糟 —— 它在说「这一行没问题」。两句都在
    谈一个已经被判定「不该当成这个方向成绩」的行,读者会以为那一行仍有判决可谈。
    """
    # 这一行既是未申报的 overlay(会被降级),又缺 benchmark/span(会被 unreviewable 标红)。
    stale = {**_row("rig", "rig_oracle", 1.01, "control", verdict="PASS"), "arm": None}
    demoted = scoreboard(pd.DataFrame([stale])).iloc[0]
    assert demoted["verdict"] == VERDICT_UNDECLARED
    assert demoted["unreviewable"] is pd.NA, "主张列全掩了,却还留着对主张的评注"

    # 阳性对照:申报过的候选照旧被标红 —— 掩码只针对被降级的行,不许连坐。
    declared = {**stale, "arm": "strategy"}
    kept = scoreboard(pd.DataFrame([declared])).iloc[0]
    assert kept["verdict"] == "PASS"
    assert bool(kept["unreviewable"]) is True


def test_a_candidate_pool_with_no_comparable_score_still_gets_its_line() -> None:
    """收紧把 ``idxmax`` 挪到了子集上,于是「候选行全无 sharpe」第一次可达(qs-e1nu.23)。

    全 NA 的 ``idxmax`` 返回 NaN,``df.loc[[nan]]`` 抛 ``KeyError``,并伴随 pandas 承诺将来
    直接改抛的 ``FutureWarning``。经 harness 不可达(每行都记真 sharpe),但 ``union_by_name``
    会把缺列的旧 parquet 读成 NULL。这一族必须照常出现,而且绝不许因此去借非候选行的分数。
    """
    led = pd.DataFrame(
        [
            {**_row("fam", "cand", 0.0, "strategy", verdict="REJECT"), "sharpe": None},
            _row("fam", "stale", 0.7, "control", verdict="PASS"),
        ]
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        sb = scoreboard(led)
    assert list(sb["family"]) == ["fam"]
    row = sb.iloc[0]
    assert pd.isna(row["sharpe"]), "候选没有分数就是没有分数,不许借对照臂的 0.7"
    assert row["verdict"] == "REJECT", "它有候选,只是候选没分 —— 不是「未申报」"
    assert row["control_sharpe"] == pytest.approx(0.7)


def test_control_arms_still_pay_the_multiple_testing_charge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """绝不放宽:对照臂仍进 family_history 的累计 trial 计费。"""
    from quant.experiment.harness import run_experiment
    from quant.experiment.ledger import family_history

    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    rng = np.random.default_rng(3)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (len(idx), 3)), axis=0),
        index=idx,
        columns=["A", "B", "C"],
    )

    def flat(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)

    run_experiment(
        flat,
        {"close": close},
        family="armcharge",
        lookback=20,
        holding=5,
        n_trials=4,
        ledger_root=tmp_path,
        arm="control",
        exp_id="armcharge_ctrl",
    )
    prior, _ = family_history(tmp_path, "armcharge")
    assert prior == 4, "a control arm must still be charged as search"
