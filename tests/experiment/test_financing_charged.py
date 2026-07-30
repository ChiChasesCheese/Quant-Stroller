"""净敞口必须付融资费,而且是在任何闸门打分之前(qs-be5w)。

`financing_gate` 从 qs-mrf2 起就用文字说对了这件事(「Sharpe +0.61 is NOT an excess Sharpe」),
但它只是 **WARN**,从未改变过任何判决。实测代价:

* `risk_parity` 以 **PASS / Sharpe 0.944** 躺在 ledger 里,同时跑着 **+1.00 净敞口** ——
  4%/yr 打在 9.21% 波动上是 **0.437 的 Sharpe**,比这个仓库在找的多数 alpha 都大。扣完 0.507,
  而它自己 10.2 年样本的门槛是 0.678 ⇒ **本该 REJECT**。它的 `ts_beta` 是 0.939、IR 是 **-0.407**:
  它就是市场,带着负 alpha,穿着策略的衣服。
* 可交易趋势书测得 0.590、净敞口 +0.40;收费后 0.39-0.46 对门槛 0.660 —— 从「差 0.07」变成
  「差 0.20-0.27」。

关键设计:**收费与净敞口成正比**,所以美元中性的书按构造付近乎零、不需要豁免;而杠杆多头按它借
的比例付。`financing_rate=0.0` 仍然可以显式传(受控对照需要它),区别是**零不再是默认值,而是一个
被写出来、且被 ledger 记录的选择**。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.financing import DEFAULT_ANNUAL_RATE, financing_charge, sharpe_cost_of
from quant.experiment.harness import run_experiment


def _panel(n: int = 800, cols: int = 4, seed: int = 1) -> pd.DataFrame:
    idx = pd.date_range("2016-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0005, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _long_only(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def _dollar_neutral(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    half = c.shape[1] // 2
    w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    for i, col in enumerate(c.columns):
        w[col] = (1.0 if i < half else -1.0) / half
    return w


def _run(fn, tmp_path, exp_id, **kw):  # type: ignore[no-untyped-def]
    return run_experiment(
        fn,
        {"close": _panel()},
        family=f"fin_{exp_id}",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id=exp_id,
        use_ledger_trials=False,
        **kw,
    )


def test_a_dollar_neutral_book_pays_nothing_without_any_exemption(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """这是「不需要豁免」的那半:中性书自动免费,因为收费与净敞口成正比。"""
    res = _run(_dollar_neutral, tmp_path, "neutral")
    fin = res.detail["financing"]
    assert abs(fin["net_exposure"]) < 0.05
    assert fin["drag_ann"] == 0.0
    assert fin["source"] == "self-financing"


def test_a_net_long_book_is_charged_and_it_shows_in_the_sharpe(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """另一半:净多头付费,而且付的钱直接体现在闸门读到的那个 Sharpe 上。"""
    charged = _run(_long_only, tmp_path / "on", "charged")
    free = _run(_long_only, tmp_path / "off", "free", financing_rate=0.0)
    assert charged.detail["financing"]["net_exposure"] > 0.9
    assert charged.detail["financing"]["drag_ann"] > 0.0
    assert charged.sharpe < free.sharpe, "收费必须让 Sharpe 下降,否则它没有真的进收益"


def test_an_explicit_zero_is_recorded_not_silent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """逃生口存在,但它必须留下痕迹 —— 旧的零是默认且隐形的,这是全部区别。"""
    _run(_long_only, tmp_path, "explicit_zero", financing_rate=0.0)
    row = pd.read_parquet(tmp_path / "explicit_zero.parquet").iloc[0]
    assert row["financing_source"] == "explicit"
    assert float(row["financing_rate"]) == 0.0
    assert float(row["financing_drag_ann"]) == 0.0


def test_the_rate_never_silently_falls_back_to_zero() -> None:
    """没有利率数据时回落到 DEFAULT_ANNUAL_RATE 并标注来源 —— 绝不静默回到零。"""
    idx = pd.date_range("1970-01-01", periods=300, freq="B", tz="UTC")  # 早于 UST3M 起点
    w = pd.DataFrame(1.0, index=idx, columns=["A"])
    ch = financing_charge(w, idx, periods_per_year=252)
    assert ch.mean_rate > 0.0
    assert ch.source in {"default", "ust3m", "explicit"} and ch.source != "self-financing"
    assert ch.drag_ann == pytest.approx(ch.mean_net_exposure * ch.mean_rate)


def test_sharpe_cost_puts_the_drag_in_the_units_the_gate_reads() -> None:
    """0.44 —— 这个数字才是让它从 WARN 变成费用的理由。"""
    assert sharpe_cost_of(DEFAULT_ANNUAL_RATE * 1.0, 0.0921) == pytest.approx(0.434, abs=0.01)
    assert np.isnan(sharpe_cost_of(0.04, 0.0))
