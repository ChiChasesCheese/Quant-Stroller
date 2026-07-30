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

import numpy as np
import pandas as pd
import pytest

from quant.experiment.ledger import ARMS, scoreboard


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


def test_legacy_rows_without_an_arm_column_are_treated_as_strategy() -> None:
    """历史行不做静默追认标注:受影响的脚本显式声明 arm 后重跑,行按 exp_id 自愈。"""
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


def test_a_family_with_only_a_control_still_appears() -> None:
    """只有对照臂的家族不该从记分板上消失(静默丢行会藏掉已经做过的工作)。"""
    led = pd.DataFrame([_row("probe_only_control", "ctrl", 0.5, "control", verdict="REJECT")])
    sb = scoreboard(led)
    assert list(sb["family"]) == ["probe_only_control"]
    assert sb.iloc[0]["sharpe"] == pytest.approx(0.5)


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
