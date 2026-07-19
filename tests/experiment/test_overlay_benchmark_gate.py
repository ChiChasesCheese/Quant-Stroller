"""overlay benchmark 闸 — stack=overlay + benchmark= 按净增益判,非 overlay 字节不变。

票 qs-oqi: overlay 不该再用 vs 零的 DSR 冒充 edge;该问的是 vs 裸 benchmark 的 ΔSharpe /
尾部改善。52wh-vs-MA200 手工原型(research/high52w_timing_e2e.py)应能落成自动闸。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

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


def test_run_experiment_without_benchmark_keeps_dsr(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """存量:不传 benchmark= 时仍走 deflated_sharpe(字节级契约)。"""
    res = run_experiment(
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
    names = {g.name for g in res.gates}
    assert "deflated_sharpe" in names
    assert "overlay_net_gain" not in names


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
