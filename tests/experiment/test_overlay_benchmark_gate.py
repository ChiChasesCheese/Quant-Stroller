"""overlay benchmark 闸 — stack=overlay + benchmark= 按净增益判,非 overlay 字节不变。

票 qs-oqi: overlay 不该再用 vs 零的 DSR 冒充 edge;该问的是 vs 裸 benchmark 的 ΔSharpe /
尾部改善。52wh-vs-MA200 手工原型(research/high52w_timing_e2e.py)应能落成自动闸。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import overlay_net_gain_gate
from quant.experiment.harness import run_experiment


def _panel(n: int = 800, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(1.0 / close.shape[1], index=close.index, columns=close.columns)


def _cash(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(0.0, index=close.index, columns=close.columns)


def test_overlay_net_gain_gate_passes_when_sharpe_beats_benchmark() -> None:
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    bench = pd.Series(rng.normal(0.0001, 0.01, len(idx)), index=idx)
    # strategy = benchmark + positive drift → higher Sharpe
    strat = bench + 0.0005
    g = overlay_net_gain_gate(strat, bench, periods_per_year=252)
    assert g.severity is Severity.OK
    assert g.detail["delta_sharpe"] > 0


def test_overlay_net_gain_gate_fails_when_no_edge_over_benchmark() -> None:
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(2)
    bench = pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx)
    # worse drift than benchmark
    strat = pd.Series(rng.normal(0.00005, 0.012, len(idx)), index=idx)
    g = overlay_net_gain_gate(strat, bench, periods_per_year=252, min_delta_sharpe=0.0)
    assert g.severity is Severity.FAIL
    assert g.detail["delta_sharpe"] < 0


def test_run_experiment_overlay_benchmark_replaces_dsr(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """stack=overlay + benchmark=SignalFn → verdict by net-gain gate, not DSR-vs-zero."""
    # Strong positive drift so buy-hold clears fees and beats cash on ΔSharpe.
    close = _panel(seed=7)
    close = close * (1.0 + np.linspace(0, 2.0, len(close)))[:, None]
    bundle = {"close": close}
    res = run_experiment(
        _buy_hold,
        bundle,
        family="macro_overlay_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        stack="overlay",
        benchmark=_cash,
        fee_bps=0.0,
        exp_id="ovl_bench",
        use_ledger_trials=False,
    )
    names = {g.name for g in res.gates}
    assert "overlay_net_gain" in names
    assert "deflated_sharpe" not in names
    assert res.verdict == "PASS", [(g.name, g.severity, g.message) for g in res.gates]
    row = pd.read_parquet(tmp_path / "ovl_bench.parquet").iloc[0]
    assert row["stack"] == "overlay"
    assert float(row["delta_sharpe"]) > 0


def test_overlay_without_benchmark_is_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """overlay 少了 benchmark= 必须报错,不再静默回落到 DSR-vs-零(qs-armc)。

    这条测试原本是一条**向后兼容钉**:qs-oqi 把净增益闸建对了却留成 opt-in,于是不传
    benchmark 的 overlay 仍旧走 DSR-vs-零。兼容窗口关掉是因为代价被量出来了——本闸要治的
    那两个脚本(`research/high52w_timing_e2e.py` 的 guard 原型、
    `research/macro_vol_target_e2e.py`)一个都没接上,ledger 里因此躺着 7 行 PASS,它们的
    策略臂分数**低于自己声明的 raw 对照**(0.782 vs 0.785、0.796 vs 0.813、0.879 vs 0.900)。
    一条按波动率缩放的多头股票敞口靠 beta 就能过 DSR-vs-零 —— 一道谁都能过的闸等于没有闸。
    """
    with pytest.raises(ValueError, match="overlay-stack experiment"):
        run_experiment(
            _buy_hold,
            {"close": _panel()},
            family="macro_vol_target_probe",
            lookback=20,
            holding=5,
            n_trials=1,
            ledger_root=tmp_path,
            stack="overlay",
            exp_id="ovl_no_bench",
            use_ledger_trials=False,
        )


def test_the_naked_leg_itself_is_registered_as_a_control(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """裸腿本身没有「增益」可言,所以 arm="control" 豁免 benchmark 要求——但它必须显式声明
    自己是对照,这样 scoreboard 不会把它当成家族成果上榜(它正是被当成成果的那 7 行)。"""
    res = run_experiment(
        _buy_hold,
        {"close": _panel()},
        family="macro_vol_target_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        stack="overlay",
        arm="control",
        exp_id="ovl_control",
        use_ledger_trials=False,
    )
    names = {g.name for g in res.gates}
    assert "deflated_sharpe" in names  # a control is scored, just never headlined
    row = pd.read_parquet(tmp_path / "ovl_control.parquet").iloc[0]
    assert row["arm"] == "control"


def test_alpha_stack_ignores_benchmark_kwarg(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """benchmark= 只对 overlay 生效;alpha 层仍 DSR,避免误用。"""
    res = run_experiment(
        _buy_hold,
        {"close": _panel()},
        family="some_alpha",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        stack="alpha",
        benchmark=_cash,
        exp_id="alpha_ignores_bench",
        use_ledger_trials=False,
    )
    names = {g.name for g in res.gates}
    assert "deflated_sharpe" in names
    assert "overlay_net_gain" not in names


def test_high52w_vs_ma200_prototype_as_automatic_gate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """复现 high52w_timing_e2e 的 guard:近高点择时若打不过 MA200 → REJECT。"""
    idx = pd.date_range("2015-01-01", periods=900, freq="B", tz="UTC")
    rng = np.random.default_rng(42)
    # trending series so MA200 has real edge; near-high with tight thresh underperforms
    close = pd.DataFrame(
        {"SPX": 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, len(idx)))},
        index=idx,
    )
    bundle = {"close": close}

    def ma200(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]["SPX"]
        ma = c.rolling(200, min_periods=200).mean()
        return pd.DataFrame({"SPX": (c > ma).astype(float)}).fillna(0.0)

    def near_high_tight(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]["SPX"]
        hi = c.rolling(252, min_periods=252).max()
        # very tight: often flat → should not beat MA200
        return pd.DataFrame({"SPX": (c >= hi * 0.999).astype(float)}).fillna(0.0)

    res = run_experiment(
        near_high_tight,
        bundle,
        family="high52w_timing",
        lookback=252,
        holding=1,
        n_trials=2,
        ledger_root=tmp_path,
        stack="overlay",
        benchmark=ma200,
        market="us.stock",
        exp_id="h52_vs_ma200",
        use_ledger_trials=False,
    )
    gain = next(g for g in res.gates if g.name == "overlay_net_gain")
    # either FAIL (no edge) or PASS with recorded delta — prototype must be wired
    assert "delta_sharpe" in gain.detail
    if gain.detail["delta_sharpe"] < 0:
        assert res.verdict == "REJECT"
