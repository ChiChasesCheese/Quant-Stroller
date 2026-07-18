"""Fill-timing sensitivity report (qs-54e) — next-open vs MOC/close-fill.

Report-only: never changes VectorEngine default fill semantics. The optional
gross-edge WARN rides in ``run_experiment`` detail summary, not as a kill gate.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.data.quality import Severity
from quant.experiment.fill_timing import (
    FillTimingReport,
    compare_fill_timing,
    fill_timing_edge_warn,
)
from quant.experiment.harness import run_experiment


def _synth_ohlc_with_gap(
    n: int = 80, *, gap: float = 0.02, seed: int = 0
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Close random-walk; open = prior close * (1+gap) so open-to-open ≠ close-to-close."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0002, 0.008, (n, 2)), axis=0),
        index=idx,
        columns=["A", "B"],
    )
    open_ = close.shift(1) * (1.0 + gap)
    open_.iloc[0] = close.iloc[0]
    return open_, close


def _buy_hold_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(1.0, index=close.index, columns=close.columns)


def test_compare_fill_timing_diverges_when_open_gaps_vs_close() -> None:
    open_, close = _synth_ohlc_with_gap(gap=0.03)
    weights = _buy_hold_signal({"close": close})
    report = compare_fill_timing(weights, close=close, open_=open_, fee=0.0)
    assert isinstance(report, FillTimingReport)
    assert not report.equity_next_open.empty
    assert not report.equity_close_fill.empty
    # Same weights, different fill prices → terminal equity must diverge with a planted gap.
    assert (
        abs(float(report.equity_next_open.iloc[-1]) - float(report.equity_close_fill.iloc[-1]))
        > 1e-6
    )
    assert report.terminal_next_open != report.terminal_close_fill


def test_compare_fill_timing_matches_when_open_equals_close() -> None:
    _, close = _synth_ohlc_with_gap(gap=0.0)
    open_ = close.copy()
    weights = _buy_hold_signal({"close": close})
    report = compare_fill_timing(weights, close=close, open_=open_, fee=0.0)
    pd.testing.assert_series_equal(
        report.equity_next_open, report.equity_close_fill, check_names=False
    )


def test_fill_timing_edge_warn_when_gross_below_2x_round_trip() -> None:
    # avg gross 10 bps, round-trip 10 bps → ratio 1.0 < 2 → WARN
    g = fill_timing_edge_warn(avg_gross_bps=10.0, round_trip_bps=10.0)
    assert g.severity is Severity.WARN
    assert g.detail["ratio"] == 1.0
    assert g.detail["threshold"] == 2.0


def test_fill_timing_edge_ok_when_gross_clears_2x_round_trip() -> None:
    g = fill_timing_edge_warn(avg_gross_bps=25.0, round_trip_bps=10.0)
    assert g.severity is Severity.OK
    assert g.detail["ratio"] == 2.5


def test_run_experiment_fill_timing_opt_in_puts_warn_in_detail_only(tmp_path) -> None:  # type: ignore[no-untyped-def]
    open_, close = _synth_ohlc_with_gap(n=400, gap=0.01)
    # Tiny fee so cost doesn't dominate; plant a weak expectancy via noisy buy-hold.
    res = run_experiment(
        _buy_hold_signal,
        {"close": close, "open": open_},
        family="fill_timing_poc",
        lookback=5,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=50.0,  # round-trip 100 bps; buy-hold expectancy << 200 bps → WARN
        fill_timing=True,
        use_ledger_trials=False,
    )
    ft = res.detail["fill_timing"]
    assert "equity_next_open" in ft
    assert "equity_close_fill" in ft
    assert "edge" in ft
    assert ft["edge"]["severity"] in {"ok", "warn"}
    # Optional WARN must not become a kill gate (verdict still driven by FAIL gates only).
    assert not any(g.name == "fill_timing_edge" and g.severity is Severity.FAIL for g in res.gates)
    # Default engine path still used for the OOS Sharpe / ledger row.
    assert "oos_returns" in res.detail


def test_run_experiment_default_skips_fill_timing_and_keeps_engine_fill(tmp_path) -> None:  # type: ignore[no-untyped-def]
    open_, close = _synth_ohlc_with_gap(n=400, gap=0.02)
    bundle = {"close": close, "open": open_}
    res_default = run_experiment(
        _buy_hold_signal,
        bundle,
        family="fill_timing_default",
        lookback=5,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=0.0,
        exp_id="ft_default",
        use_ledger_trials=False,
    )
    assert "fill_timing" not in res_default.detail

    # VectorEngine close-to-close OOS equals a manual close-fill path (default unchanged).
    engine = VectorEngine()
    oos, _, _ = engine.oos_returns(
        _buy_hold_signal, {"close": close}, n_folds=5, embargo=5, fee=0.0
    )
    pd.testing.assert_series_equal(res_default.detail["oos_returns"], oos, check_names=False)
