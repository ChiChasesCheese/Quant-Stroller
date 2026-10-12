"""`audit_bars` 的判据不是全都普适的:价格语义 vs level 语义(qs-e1nu.24)。

`quant.data.panel.cross_market_close_panel` 对每条**保留**的序列调 `raise_if_failed()`,
而 `_check_ohlc` 的 `OHLC <= 0` 判据在**收益率/利率 level** 序列上把整段负利率时代误判成缺陷。
实测(committed cross-market 档案):DE1Y **2092** 个负值日、FR3M 2127、ES3M 1913、DE10Y 788;
US3M 10 天(2008/2020 票据挤兑——那反而是真实市场)。于是那个 helper 对收益率面板**根本不可用**,
`research/bond_term_carry_prep.py` 与 `research/cn_fut_carry_round2.py` 只能把它的语义 inline 复刻。

票面低估了扩面。这里逐条列全**五个**隐含价格语义的判据,一次设计接口,而不是只修一条
——只修一条正是本 epic 要消灭的「半截缝」:

| 判据 | 它对 level 问了个什么问题 |
| --- | --- |
| `ohlc_sanity` | 「价格 > 0」—— 负利率时代是诚实数据 |
| `constant_series` | 「close 不动 = 占位数据」—— 央行钉住利率时它真的不动 |
| `staleness` | 数 `volume == 0` —— 收益率面板没有有意义的 volume |
| `outliers` | `log(x_t/x_{t-1})` —— 序列一旦穿过零就**没有定义** |
| `ohlc_basis_consistency` | 「open/close 复权基准是否一致」—— 收益率没有拆股和分红 |

**判据的方向是「哪些问题问得出口」,不是「把闸放松」**(#648 先例:报告不消音,raise 只武装
价格侧)。level 下 raise 一样致命,能问的判据(高低序、跳变、平段)一条不少;换掉的是那些
对这类数据**没有意义**的问法。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity, audit_bars

_N = 800


def _bars(close: np.ndarray) -> pd.DataFrame:
    """一条 close-only 的 OHLC 序列(O=H=L=C),正是跨市场收益率面板的形状。"""
    idx = pd.date_range("2015-01-01", periods=len(close), freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.zeros(len(close)),
        }
    )


def _negative_rate_era() -> pd.DataFrame:
    """一条走进负值区、又走回来的收益率 level —— DE1Y 2015-2022 的形状。"""
    rng = np.random.default_rng(3)
    drift = np.linspace(0.6, -0.7, _N)
    return _bars(drift + rng.normal(0.0, 0.01, _N))


def _price_series() -> pd.DataFrame:
    rng = np.random.default_rng(5)
    return _bars(100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, _N))))


# ---------------------------------------------------------------------------------------
# 1 · level 语义:负利率不再误 FAIL
# ---------------------------------------------------------------------------------------


def test_a_negative_rate_era_does_not_fail_under_level_semantics() -> None:
    """核心契约:声明了 level 之后,负值不再是缺陷。"""
    rep = audit_bars(_negative_rate_era(), semantics="level")

    assert rep.worst is not Severity.FAIL, [
        (c.name, c.severity.value, c.detail) for c in rep.checks if c.severity is Severity.FAIL
    ]
    rep.raise_if_failed()  # 这正是 cross_market_close_panel 走的那一步


def test_the_same_series_does_fail_under_price_semantics_positive_control() -> None:
    """阳性对照:同一条序列在 price 语义下**确实**FAIL —— 所以上面那条绿是「换了问法」,
    不是「夹具本来就没有负值」。"""
    rep = audit_bars(_negative_rate_era(), semantics="price")

    failed = {c.name for c in rep.checks if c.severity is Severity.FAIL}

    assert "ohlc_sanity" in failed


def test_the_fixture_really_is_negative_for_a_long_stretch_positive_control() -> None:
    """第二个阳性对照:夹具真的有大段负值(否则上面两条都是空真)。"""
    close = _negative_rate_era()["close"]

    assert int((close < 0).sum()) > 200


# ---------------------------------------------------------------------------------------
# 2 · level 语义仍然抓得住错刺(验收要求的另一半)
# ---------------------------------------------------------------------------------------


def test_a_zero_fake_print_is_still_caught_under_level_semantics() -> None:
    """验收:level 下仍抓 `0.000` 假打印类错刺 —— 放宽正值断言不等于放弃这条序列的体检。

    这是把「正值断言」换成「绝对跳变」的全部理由:同一个错刺,换一把量得出来的尺子。
    """
    close = np.full(_N, 4.9)
    close[400] = 0.0  # 一天的假打印
    rep = audit_bars(_bars(close), semantics="level")

    assert rep.worst is Severity.FAIL
    ohlc = next(c for c in rep.checks if c.name == "ohlc_sanity")
    assert ohlc.severity is Severity.FAIL
    assert ohlc.detail["level_spikes"] == 1  # 判据数的是**那一根**,不是它的两条腿


def test_a_one_way_regime_step_is_not_a_spike_positive_control() -> None:
    """阳性对照(假阳性方向,也是这条判据最容易伤到的人):一次**单向**的政策台阶不是错刺。

    一条判据若分不清「出去又回来」和「出去就不回来」,会把每一次加息都判成缺陷 —— 那就是
    把 `_check_ohlc` 从一个问错问题的判据换成另一个问错问题的判据。
    """
    from quant.data.quality import _level_spikes

    close = np.concatenate([np.full(400, 0.25), np.full(_N - 400, 2.75)])

    rep = audit_bars(_bars(close), semantics="level")

    assert _level_spikes(close) == 0
    assert next(c for c in rep.checks if c.name == "ohlc_sanity").severity is Severity.OK
    assert rep.worst is not Severity.FAIL


def test_a_pegged_rate_is_reported_but_not_fatal() -> None:
    """央行钉住利率 = close 真的不动。仍然**报**(#648:报告不消音),但不致命。"""
    rep = audit_bars(_bars(np.full(_N, 0.0)), semantics="level")
    const = next(c for c in rep.checks if c.name == "constant_series")

    assert const.severity is Severity.WARN
    assert rep.worst is not Severity.FAIL


def test_a_flat_price_is_still_fatal_positive_control() -> None:
    """阳性对照:同一条判据在 price 语义下仍然 FAIL —— 降级只发生在 level 那一侧。"""
    rep = audit_bars(_bars(np.full(_N, 100.0)), semantics="price")

    assert next(c for c in rep.checks if c.name == "constant_series").severity is Severity.FAIL


def test_level_semantics_drops_the_questions_a_level_cannot_be_asked() -> None:
    """`quote_bounce` / `ohlc_basis_consistency` 在 level 下**不出现**。

    跳过好过自信地回答一个错的问题:前者从 `close.pct_change()` 的一阶自相关推断买卖价跳动,
    后者问 open/close 的**复权**基准是否一致 —— 收益率既没有买卖价跳动的那种构造,也没有拆股。
    """
    names = {c.name for c in audit_bars(_negative_rate_era(), semantics="level").checks}

    assert "quote_bounce" not in names
    assert "ohlc_basis_consistency" not in names


# ---------------------------------------------------------------------------------------
# 3 · price 语义逐位不变(金样)
# ---------------------------------------------------------------------------------------


def test_price_semantics_unchanged() -> None:
    """金样:显式 `semantics="price"` 与不传参**逐字段相同**,且判据集合一条不少。

    这条守的是「新增一个旋钮」没有顺手改动默认那条路径 —— 本仓每一个既有调用方都走默认。
    """
    df = _price_series()

    default = audit_bars(df)
    explicit = audit_bars(df, semantics="price")

    assert [(c.name, c.severity, c.message, c.detail) for c in default.checks] == [
        (c.name, c.severity, c.message, c.detail) for c in explicit.checks
    ]
    assert {c.name for c in default.checks} == {
        "schema",
        "sample_size",
        "ohlc_sanity",
        "constant_series",
        "staleness",
        "quote_bounce",
        "outliers",
        "ohlc_basis_consistency",
        "freshness_regimes",
    }


def test_the_outlier_measure_is_the_one_the_semantics_calls_for() -> None:
    """`outliers` 在 price 下量对数收益,在 level 下量绝对差 —— 因为 level 穿过零之后
    `log(x_t/x_{t-1})` 没有定义,而 0.05% -> 0.10% 是 +69% 的对数收益、却是平平无奇的一天。"""
    price = next(c for c in audit_bars(_price_series()).checks if c.name == "outliers")
    level = next(
        c
        for c in audit_bars(_negative_rate_era(), semantics="level").checks
        if c.name == "outliers"
    )

    assert "threshold_abs_logret" in price.detail
    assert "threshold_abs_level_step" in level.detail


def test_the_log_return_measure_would_have_been_undefined_positive_control() -> None:
    """阳性对照:证明换尺子不是审美问题 —— 旧尺子在这条序列上算出来的是 NaN。"""
    close = _negative_rate_era()["close"].to_numpy(dtype="float64")

    with np.errstate(divide="ignore", invalid="ignore"):
        logret = np.log(close[1:] / close[:-1])

    assert np.isnan(logret).any(), "夹具没穿过零 —— 这条对照没有量到东西"


# ---------------------------------------------------------------------------------------
# 4 · cross_market_close_panel 可用于收益率面板
# ---------------------------------------------------------------------------------------


@pytest.fixture
def yield_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 raw 缝换成两条现造的收益率 level —— 零 fornax 依赖、零磁盘。"""
    import quant.data.raw as raw

    frames = {"DE1Y": _negative_rate_era(), "US10Y": _bars(np.linspace(1.5, 3.0, _N))}
    monkeypatch.setattr(raw, "raw_has_exchange", lambda *a, **k: True)
    monkeypatch.setattr(raw, "raw_bars", lambda _ex, code, **k: frames[code].copy())


def test_cross_market_close_panel_accepts_a_yield_basket(yield_zone: None) -> None:
    """验收:那个 helper 现在能建收益率面板 —— 这正是两个 research 脚本被迫 inline 复刻的东西。"""
    from quant.data.panel import cross_market_close_panel

    close, traded, audit = cross_market_close_panel(
        ["DE1Y", "US10Y"], min_years=1.0, semantics="level"
    )

    assert list(close.columns) == ["DE1Y", "US10Y"]
    assert all(a["kept"] for a in audit.values())
    assert traded.shape == close.shape
    assert (close["DE1Y"] < 0).sum() > 200  # 负利率那段**留下来了**,不是被剔掉换来的绿


def test_the_same_basket_loses_europe_under_price_semantics_positive_control(
    yield_zone: None,
) -> None:
    """阳性对照:同一个篮子在默认(price)语义下**留不住**那条负利率序列。

    实测出的形状比票面写的还早一步:`max_abs_return`(价格规则——一天 >100% 是misprint)
    在审计之前就把 DE1Y 剔了,理由是「impossible move」——因为一条利率从 -0.01 走到 +0.01
    在价格口径下是 -200% 的「收益」。也就是说 price 语义下这个 helper 不是「抛错」,而是
    **静默地删掉欧洲的整段负利率历史**,只留下从未转负的 US10Y。那正是
    `research/bond_term_carry_prep.py` 拒绝使用它的理由,而静默删数据比抛错更难发现。
    """
    from quant.data.panel import cross_market_close_panel

    close, _traded, audit = cross_market_close_panel(["DE1Y", "US10Y"], min_years=1.0)

    assert audit["DE1Y"]["kept"] is False
    assert "impossible" in str(audit["DE1Y"]["reason"])
    assert list(close.columns) == ["US10Y"]
