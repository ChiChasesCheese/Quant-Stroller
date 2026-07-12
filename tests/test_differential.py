"""差分引擎测试台 —— 单趟模拟契约 + 引擎无关 harness. 每个测试的 docstring 是 spec,
合成数据、零网络."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.differential import DiffReport, differential_compare
from quant.backtest.engine import VectorEngine
from quant.backtest.fixtures import FixtureCase, universal_fixtures
from quant.backtest.metrics import BacktestResult, compute_metrics


def _bars(close: list[float]) -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=len(close), tz="UTC")
    c = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": 1.0})


# ---------------- VectorEngine.run: 单趟模拟 SimEngine seam ----------------


def test_zero_signal_gives_flat_equity() -> None:
    """零信号 → 平净值,总收益约零。"""
    bars = _bars([100, 101, 102, 103, 104])
    sig = pd.Series(0.0, index=bars.index)
    res = VectorEngine().run(sig, bars)
    assert res.total_return == pytest.approx(0.0)
    assert res.equity.iloc[-1] == pytest.approx(1.0)


def test_long_on_rising_series_is_positive() -> None:
    """满仓做多上涨序列 → 正收益。"""
    bars = _bars([100, 110, 121, 133.1])  # +10%/bar
    sig = pd.Series(1.0, index=bars.index)
    res = VectorEngine().run(sig, bars)
    assert res.total_return > 0.25


def test_fees_reduce_return_under_high_turnover() -> None:
    """高换手下,加费降低总收益。"""
    bars = _bars([100, 101, 100, 101, 100, 101])
    sig = pd.Series([1.0, 0.0, 1.0, 0.0, 1.0, 0.0], index=bars.index)  # 每 bar 翻仓
    no_fee = VectorEngine(fee_bps=0.0).run(sig, bars).total_return
    with_fee = VectorEngine(fee_bps=50.0).run(sig, bars).total_return
    assert with_fee < no_fee


def test_held_position_books_resumption_gap_after_halt() -> None:
    """持仓穿越停牌(NaN close)时,复牌 bar 必须如实记下跳空盈亏——不许静默吞掉。"""
    idx = pd.bdate_range("2020-01-01", periods=7, tz="UTC")
    close = pd.Series([100.0, 100.0, float("nan"), float("nan"), 90.0, 90.0, 90.0], index=idx)
    bars = pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1.0})
    sig = pd.Series(1.0, index=idx)  # 满仓持有穿越停牌
    res = VectorEngine().run(sig, bars)
    # 100 -> 90 的复牌跳空 = -10%,持有者必须承受
    assert res.total_return == pytest.approx(-0.10, abs=1e-9)


def test_no_fees_charged_on_halted_bars() -> None:
    """停牌 bar 不可成交:信号在停牌期间怎么翻仓都不产生成交,也不收费。"""
    idx = pd.bdate_range("2020-01-01", periods=7, tz="UTC")
    close = pd.Series([100.0, 100.0, float("nan"), float("nan"), 100.0, 100.0, 100.0], index=idx)
    bars = pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1.0})
    # bar1 建仓(费用可观测——total_return 按首点归一,bar0 的费看不见);停牌期乱翻仓
    sig = pd.Series([0.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0], index=idx)
    res = VectorEngine(fee_bps=100.0).run(sig, bars)
    # 价格全程 100、复牌无跳空、停牌期的翻仓不可成交 -> 只有 bar1 一道建仓费
    # (修复前会在停牌 bar 多收 2 道翻仓费 -> ≈-3%)
    build_cost = 100.0 / 1e4
    assert res.total_return == pytest.approx(-build_cost, rel=1e-9)


# ---------------- differential_compare: 引擎无关 harness ----------------


class _FakeEngine:
    """忽略输入、返回固定形状结果的 SimEngine —— 证明 harness 引擎无关(零改插入)
    并可确定性地制造一处分歧。"""

    def __init__(self, drift: float) -> None:
        self.drift = drift

    def run(
        self, signal: pd.Series, bars: pd.DataFrame, *, periods_per_year: int = 252
    ) -> BacktestResult:
        eq = pd.Series((1.0 + self.drift) ** np.arange(len(bars)), index=bars.index)
        return compute_metrics(eq, periods_per_year=periods_per_year)


def _case(name: str) -> FixtureCase:
    bars = _bars([100, 101, 102, 103, 104, 105])
    sig = pd.Series(1.0, index=bars.index)
    return FixtureCase(name=name, signal=sig, bars=bars, dims=("long_only",))


def test_identical_engines_all_agree() -> None:
    """两个相同引擎在所有 fixture 上一致,无分歧。"""
    fx = [_case("c1"), _case("c2")]
    rep = differential_compare({"a": VectorEngine(), "b": VectorEngine()}, fx)
    assert rep.n_agree == rep.n_total == 2
    assert rep.divergences() == []


def test_harness_is_engine_agnostic() -> None:
    """加引擎 = dict 一行,harness 零改即插入(假引擎验证)。"""
    fx = [_case("c1")]
    rep = differential_compare({"real": VectorEngine(), "fake": _FakeEngine(0.5)}, fx)
    assert rep.engines == ["real", "fake"]
    assert isinstance(rep, DiffReport)


def test_divergence_is_flagged_with_attribution() -> None:
    """分歧被标记,且带归因(哪个指标、差多少、哪些引擎)。"""
    fx = [_case("c1")]
    rep = differential_compare({"real": VectorEngine(), "fake": _FakeEngine(0.5)}, fx, tol=1e-9)
    divs = rep.divergences()
    assert len(divs) == 1
    worst = divs[0].worst()
    assert worst is not None and worst.max_abs_gap > 0
    assert set(worst.values) == {"real", "fake"}


def test_report_serializes_to_dict() -> None:
    """收据可序列化成 JSON-friendly dict。"""
    fx = [_case("c1")]
    rep = differential_compare({"a": VectorEngine(), "b": VectorEngine()}, fx)
    d = rep.to_dict()
    assert d["n_total"] == 1
    assert "fixtures" in d


# ---------------- 集成:真通用 fixture 跑过 harness ----------------


def test_universal_fixtures_all_run_through_harness() -> None:
    """≥6 个分歧维度的通用 fixture 全部跑过 harness 不崩。"""
    rep = differential_compare({"vector": VectorEngine()}, universal_fixtures())
    assert rep.n_total >= 6
