"""一个自定义 ``construct`` 会静默关掉 ``market=`` 的市场结构强制(qs-e1nu.2)。

``run_experiment(market="cn.stock")`` 本该是「市场只报一次名」的单一入口:年化日历、
``trade_mode`` 闸、**以及** A 股禁做空 / 涨跌停的强制,都由它一处决定。但 harness 里那两处
强制的条件是 ``market is not None and construct is None``:

* ``precompute_experiment`` 的 reestimate 分支(``_ms_re`` 三元式);
* 同一函数的冻结分支(``effective_signal``)。

于是**传任何自定义 construct** —— 哪怕是一个恒等函数、一个只做 vol-target 的仓位层 ——
都会把禁做空/涨跌停一起关掉,而调用者收到的只有一份看起来完全正常的 ledger 行。
这不是"少了一层保护":它让一个 A 股回测**做空了 A 股散户根本借不到的票**,
而 ``trade_mode`` 闸读的是 *intended*(强制前)的簿,所以它照样报 fail 或 ok,
两边都不会说出「你实际成交的那个簿是不合法的」。

代价的可测形式就是下面这条:实际成交簿(``PrecomputedExperiment.oos_weights``,
即引擎真正持有的那个 book)里的空头 gross。市场结构在场时它必须是 0。

探针直接调 stage A(``precompute_experiment``)而不是 ``run_experiment``:后者按定义
就是 ``finish_experiment(precompute_experiment(...))``,走的是同一段构造代码,而 stage A
不写 ledger、也把「成交簿」原样交出来 —— 断言因此落在**权重**上,而不是落在权重的某个下游
摘要(收益率、净敞口)上。

**已修复**(``compose_constructs``:市场的强制永远追加在调用者 construct 之后)。
两条主张的 ``xfail(strict=True)`` 因此已摘除,文件留下来当永久回归守卫 —— 探针同时是
主张、验收判据和守卫,修好之后只有第三个身份还在用。
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import SignalFn
from quant.core.market_structure import ConstructFn, MarketStructure
from quant.experiment.harness import precompute_experiment


def _panel(n: int = 400, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _long_short(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """多赢家 / 空输家 —— 一个 A 股散户账户**做不出来**的簿。"""
    r = bundle["close"].pct_change(20, fill_method=None)
    hi = (r.rank(axis=1, ascending=False) <= 1).astype(float)
    lo = (r.rank(axis=1, ascending=True) <= 1).astype(float)
    return (hi - lo).fillna(0.0)


def _identity_construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """一个什么都不做的仓位层 —— 传它进去不该改变**任何**市场规则。"""
    return weights


def _factory(**params: Any) -> SignalFn:
    scale = float(params["scale"])

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _long_short(bundle) * scale

    return signal


def _short_gross(**kwargs: Any) -> float:
    """实际成交簿里的空头 gross —— 市场结构在场时必须是 0.0。"""
    pre = precompute_experiment(
        _long_short,
        {"close": _panel()},
        family="qs_e1nu_2_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        periods_per_year=243,
        fee_bps=5.0,
        **kwargs,
    )
    return float(pre.oos_weights.clip(upper=0.0).abs().to_numpy().sum())


def _short_gross_reestimate(**kwargs: Any) -> float:
    """同一个量,但走 walk-forward 重估分支(harness 里的**第二处**同样的条件)。"""
    pre = precompute_experiment(
        None,
        {"close": _panel()},
        family="qs_e1nu_2_probe_re",
        lookback=20,
        holding=5,
        n_trials=2,
        periods_per_year=243,
        fee_bps=5.0,
        reestimate="rolling",
        signal_factory=_factory,
        param_grid={"scale": [0.5, 1.0]},
        **kwargs,
    )
    return float(pre.oos_weights.clip(upper=0.0).abs().to_numpy().sum())


def test_a_custom_construct_does_not_disable_market_enforce() -> None:
    """核心契约:``market=`` 一旦报名,实际成交簿就永远合法 —— 与传不传 construct 无关。"""
    assert _short_gross(market="cn.stock", construct=_identity_construct) == 0.0


def test_a_custom_construct_does_not_disable_market_enforce_under_reestimate() -> None:
    """第二处:重估分支自己有一份同样的条件,单点修会让它继续静默漏。"""
    assert _short_gross_reestimate(market="cn.stock", construct=_identity_construct) == 0.0


def test_a_stacked_construct_does_not_disable_market_enforce() -> None:
    """``construct=`` 收 Sequence 之后同理:栈里放几层都不改变市场是最后一层这件事。"""
    halve: ConstructFn = lambda w, _b: w * 0.5  # noqa: E731
    assert _short_gross(market="cn.stock", construct=[_identity_construct, halve]) == 0.0


def test_market_alone_clips_the_shorts_positive_control() -> None:
    """阳性对照一:不传 construct 时强制**确实**生效 —— 否则上面两条量的是别的东西。"""
    assert _short_gross(market="cn.stock") == 0.0
    assert _short_gross_reestimate(market="cn.stock") == 0.0


def test_the_signal_really_shorts_positive_control() -> None:
    """阳性对照二:探测器会响 —— 不报市场时这个信号**做空**,所以 0.0 不是天然成立的。"""
    assert _short_gross() > 0.0
    assert _short_gross_reestimate() > 0.0


def test_no_market_means_no_enforcement_positive_control() -> None:
    """阳性对照三(防过度):没有 ``market=`` 就没有任何市场规则可强制 —— 修法不能顺手
    给所有实验装上禁做空。"""
    assert _short_gross(construct=_identity_construct) > 0.0
    assert _short_gross_reestimate(construct=_identity_construct) > 0.0


def test_a_permissive_market_stays_permissive_positive_control() -> None:
    """阳性对照四(防过度):美股允许做空、没有涨跌停,强制是 no-op —— 空头必须活着。"""
    assert _short_gross(market="us.stock", construct=_identity_construct) > 0.0
    assert _short_gross(market="us.stock") > 0.0


def _limit_panel(n: int = 60) -> pd.DataFrame:
    """一个**真的有涨跌停日**的面板 —— ``_panel`` 的 1% 日波动下 10% 是十个 sigma,永远不会来。"""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0, 0.01, (n, 3))
    rets[10, 0] = 0.12  # 涨停
    rets[11, 1] = -0.13  # 跌停
    rets[30, 2] = 0.15
    return pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=idx, columns=["S0", "S1", "S2"])


def _oos(**kwargs: Any) -> pd.Series:
    return precompute_experiment(
        _long_short,
        {"close": _panel()},
        family="qs_e1nu_2_probe_oos",
        lookback=20,
        holding=5,
        n_trials=1,
        periods_per_year=243,
        fee_bps=5.0,
        **kwargs,
    ).oos


def test_hand_re_applied_enforce_moves_no_existing_curve() -> None:
    """票据 AC 的可执行形式:``cn_pead`` / ``idiosyncratic_cn`` 两条 e2e 同时传 ``market=``
    **和**一个自己造的 ``MarketStructure.as_construct()``(它们当年就是这样绕开这个缺陷的)。

    本次修法让强制在那条路径上被施加**两次**,所以「两条 e2e 的 OOS 曲线 atol=0」这条验收
    等价于:``enforce`` 幂等。它确实是 —— ``clip(lower=0)`` 两次等于一次,而涨跌停那半
    ``mask().ffill()`` 第二遍掩掉的是同一批日子、从同一个前值 ffill —— 但幂等是被**测**出来的,
    不是被推出来的:这两条曲线是别人 ledger 行的来源,不是我可以推理一下就算数的东西。
    """
    cn = MarketStructure.from_market("cn.stock")

    once = _oos(market="cn.stock")
    twice = _oos(market="cn.stock", construct=cn.as_construct())

    pd.testing.assert_series_equal(once, twice, check_exact=True)


def test_a_rescale_after_the_callers_own_enforce_is_re_enforced() -> None:
    """幂等**只**保护"construct 就是 enforce 本身"那一类。`cn_pead_strategy_e2e` 不是那一类:
    它的 construct 先自己 enforce、**再**跑 vol_target + de-lever —— 于是缩放把涨跌停那半又
    解开了(在一个买不进也卖不出的日子上改仓位)。强制放最后会把它按回去,这条曲线因此**会动**,
    而且是该动:动之前的那个数才是错的。

    实测量级(最小复现,涨停日 +12%):de-lever 想在涨停日把 1.0 砍到 0.4,强制放最后把它
    按回昨天的 1.0 —— **0.60 的权重差**,发生在一个根本没有成交的价位上。
    """
    idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 114.24, 115.0, 116.0]}, index=idx)
    ms = MarketStructure(allow_short=False, price_limit_pct=0.10)

    enforced = ms.enforce(pd.DataFrame({"A": [0.0, 1.0, 1.0, 1.0, 1.0, 1.0]}, index=idx), close)
    rescaled = enforced.mul(pd.Series([1.0, 1.0, 1.0, 0.40, 1.0, 1.0], index=idx), axis=0)
    final = ms.enforce(rescaled, close)  # harness 现在追加的那一步

    assert rescaled["A"].iloc[3] == 0.40  # 修法前:在涨停日砍掉 60%
    assert final["A"].iloc[3] == 1.0  # 修法后:carry 昨天的仓位,因为你根本改不了它
    assert float((final - rescaled).abs().to_numpy().max()) == pytest.approx(0.60)


def test_enforce_is_idempotent_positive_control() -> None:
    """阳性对照五:幂等在**权重层**直接量一遍,包含涨跌停那半(上面那条只量到收益曲线,
    一个恰好抵消的差异会从它眼皮底下溜过去)。"""
    cn = MarketStructure.from_market("cn.stock")
    close = _limit_panel()
    assert (close.pct_change(fill_method=None).abs() >= 0.10).to_numpy().sum() >= 3, (
        "面板里必须真的有涨跌停日,否则这条只测到了 clip 那一半"
    )
    w = _long_short({"close": close})

    once = cn.enforce(w, close)
    twice = cn.enforce(once, close)

    pd.testing.assert_frame_equal(once, twice, check_exact=True)
    assert (once.to_numpy() >= 0.0).all()  # clip 那一半确实也在起作用
