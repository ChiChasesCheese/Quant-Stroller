"""降险 overlay 的尾部闸(qs-32gd)——它必须能判失败,也必须救不了已经搜索过的东西。

为什么要第二道闸而不是把第一道放松:`overlay_net_gain_gate` 问的是 Sharpe 问题,而对降险 overlay
来说那个问题在本仓拿得到的样本上**无法回答** —— ledger 里每个 overlay 的 ΔSharpe 都在
[-0.09, +0.18],而 22.6 年只能建立 >=0.455,**把 ΔSharpe 0.18 建立成显著要 ~320 年**(10 trials)。
而同一批 overlay 砍回撤又大又可复现(`macro_vt` 把 SPX 最大回撤从 -33.7% 砍到 -19.2%,COVID
-9.2% → -4.7%)。所以主张在尾部,它就该有自己的闸。

本文件钉住四件事,少一件这道闸就是后门:

1. 真实择时能被认出来;
2. **按构造无择时**的计划必须判不显著(特异性 —— 否则它测的是「平均持股少不少」);
3. 它付**同一套**多重检验账 ⇒ 已经花掉 6+ 次搜索的家族**救不回来**;
4. 必须**显式声明**才走这条闸 —— 不能在 Sharpe 问题答错之后再切过来。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import tail_gain_gate


def _bench(n: int = 1500, seed: int = 3) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, 0.011, n)
    if n > 700:
        r[600:660] = rng.normal(-0.012, 0.02, 60)  # 一段真实的崩盘
    return pd.Series(r, index=idx)


def _timed_exposure(bench: pd.Series) -> pd.Series:
    """在崩盘期间真的减仓 —— 有择时。"""
    e = pd.Series(1.0, index=bench.index)
    e.iloc[595:665] = 0.15
    return e


def test_real_timing_is_recognised() -> None:
    b = _bench()
    e = _timed_exposure(b)
    g = tail_gain_gate((e.shift(1).fillna(0.0) * b), b, e, n_trials=1)
    assert g.severity is Severity.OK
    assert g.detail["delta_max_dd"] > 0
    assert g.detail["p_adjusted"] < 0.05


def test_a_schedule_with_no_timing_is_rejected() -> None:
    """特异性:同一计划错位后必须不显著。没有这条,这道闸测的是敞口形状而不是择时。"""
    b = _bench()
    mis = pd.Series(np.roll(_timed_exposure(b).to_numpy(), 700), index=b.index)
    g = tail_gain_gate((mis.shift(1).fillna(0.0) * b), b, mis, n_trials=1)
    assert g.severity is Severity.FAIL


def test_it_pays_the_same_multiple_testing_charge() -> None:
    """已经搜索过的家族救不回来 —— 这正是它不是后门的原因。"""
    b = _bench()
    e = _timed_exposure(b)
    strat = e.shift(1).fillna(0.0) * b
    one = tail_gain_gate(strat, b, e, n_trials=1)
    many = tail_gain_gate(strat, b, e, n_trials=25)
    assert one.detail["p_tail"] == pytest.approx(many.detail["p_tail"])  # 同一个经验 p
    assert many.detail["p_adjusted"] > one.detail["p_adjusted"]
    assert many.severity is Severity.FAIL, "25 次搜索之后不该还能过"


def test_the_null_mean_is_positive_so_zero_is_the_wrong_reference() -> None:
    """低敞口本身就机械地改善回撤,所以必须和零分布比、不能和 0 比。"""
    b = _bench()
    e = _timed_exposure(b)
    g = tail_gain_gate((e.shift(1).fillna(0.0) * b), b, e, n_trials=1)
    assert g.detail["null_mean"] > 0.0
    assert g.detail["resolution"] > 0.0


def test_a_short_sample_is_refused_rather_than_guessed() -> None:
    b = _bench(n=200)
    e = pd.Series(1.0, index=b.index)
    g = tail_gain_gate(b, b, e, n_trials=1)
    assert g.severity is Severity.FAIL
    assert "too few" in g.message


def test_the_claim_must_be_declared_not_fallen_back_on(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """默认仍是 Sharpe 判据;不声明就拿不到尾部闸,所以答错之后切不过来。"""
    from quant.experiment.harness import run_experiment

    idx = pd.date_range("2016-01-01", periods=900, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0004, 0.01, (len(idx), 2)), axis=0),
        index=idx,
        columns=["A", "B"],
    )

    def naked(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        return pd.DataFrame(0.5, index=c.index, columns=c.columns)

    def derisked(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return naked(bundle) * 0.6

    common = dict(
        bundle={"close": close},
        family="tailclaim_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        stack="overlay",
        benchmark=naked,
        use_ledger_trials=False,
        financing_rate=0.0,
    )
    default = run_experiment(derisked, ledger_root=tmp_path / "d", exp_id="sharpe_claim", **common)  # type: ignore[arg-type]
    declared = run_experiment(
        derisked,
        ledger_root=tmp_path / "t",
        exp_id="tail_claim",
        overlay_claim="tail",
        **common,  # type: ignore[arg-type]
    )
    assert {g.name for g in default.gates} & {"overlay_net_gain"}
    assert "tail_gain" not in {g.name for g in default.gates}
    assert "tail_gain" in {g.name for g in declared.gates}
    assert pd.read_parquet(tmp_path / "t" / "tail_claim.parquet").iloc[0]["overlay_claim"] == "tail"
