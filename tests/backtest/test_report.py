from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.report import format_report, print_report
from quant.data.quality import Severity
from quant.experiment.gates import GateResult
from quant.experiment.harness import ExperimentResult


def _trades(**over: float) -> dict[str, float]:
    base = {
        "n_trades": 42.0,
        "win_rate": 0.60,
        "profit_factor": 1.80,
        "expectancy": 0.0012,
        "avg_bars": 4.30,
        "best": 0.0500,
        "worst": -0.0300,
    }
    base.update(over)
    return base


def _metrics(**over: float) -> dict[str, float]:
    base = {
        "sharpe": 1.23,
        "sortino": 1.95,
        "calmar": 0.88,
        "cagr": 0.1430,
        "total_return": 0.9200,
        "max_drawdown": -0.1234,
        "max_drawdown_duration": 47.0,
        "best_day": 0.0500,
        "worst_day": -0.0300,
        "avg_daily_return": 0.0006,
        "win_day_pct": 0.54,
    }
    base.update(over)
    return base


def _result(
    *,
    verdict: str = "PASS",
    sharpe: float = 1.23,
    exp_id: str = "abc123def456",
    trades: dict[str, float] | None = None,
    gates: list[GateResult] | None = None,
    family: str | None = "xs_momentum",
    metrics: dict[str, float] | None = None,
    oos_returns: pd.Series | None = None,
) -> ExperimentResult:
    detail: dict[str, Any] = {
        "max_dd": -0.1234,
        "trades": _trades() if trades is None else trades,
    }
    if family is not None:
        detail["family"] = family
    detail["metrics"] = _metrics() if metrics is None else metrics
    if oos_returns is not None:
        detail["oos_returns"] = oos_returns
    if gates is None:
        gates = [
            GateResult("truncation_invariance", Severity.OK, "no lookahead"),
            GateResult("data_quality", Severity.OK, "no impossible returns"),
            GateResult(
                "deflated_sharpe", Severity.FAIL, "Sharpe 1.23, P(real|4 trials)=0.42 (need 0.95)"
            ),
            GateResult("crowding", Severity.WARN, "7 prior 'mom' experiments"),
        ]
    return ExperimentResult(exp_id, verdict, sharpe, gates, detail)


def test_report_contains_headline_and_one_gate_line() -> None:
    out = format_report(_result())
    # headline fields, all read through the public string output
    assert "abc123def456" in out  # exp_id
    assert "PASS" in out  # verdict
    assert "1.23" in out  # OOS Sharpe
    assert "60.0%" in out  # win rate as a percentage
    # at least one gate line: name + status + message
    assert "deflated_sharpe" in out
    assert "FAIL" in out
    # the report is a multi-line aligned table
    assert out.count("\n") > 8


def test_max_drawdown_rendered_as_percent() -> None:
    out = format_report(_result())
    assert "-12.34%" in out


def test_report_shows_family_and_risk_adjusted_block() -> None:
    out = format_report(_result())
    # the family tag is surfaced (no longer an em-dash)
    assert "xs_momentum" in out
    # the previously-discarded risk-adjusted ratios now render
    assert "Sortino" in out
    assert "1.95" in out  # sortino value
    assert "Calmar" in out
    assert "0.88" in out  # calmar value
    # CAGR / total return percentages
    assert "14.30%" in out
    assert "92.00%" in out


def test_report_shows_maxdd_duration_line() -> None:
    out = format_report(_result())
    assert "MaxDD Duration" in out
    assert "47" in out  # the underwater-bar count


def test_missing_metrics_render_dash_not_crash() -> None:
    # an old-style result with no metrics dict must still render (degrades to em-dash)
    out = format_report(_result(metrics={}))
    assert "Sortino" in out
    assert "—" in out


def test_gate_severities_uppercased() -> None:
    out = format_report(_result())
    assert "OK" in out
    assert "WARN" in out
    assert "FAIL" in out


def test_profit_factor_inf_renders_inf() -> None:
    out = format_report(_result(trades=_trades(profit_factor=float("inf"))))
    assert "inf" in out


def test_empty_trades_renders_dash_not_crash() -> None:
    empty = {
        "n_trades": 0.0,
        "win_rate": 0.0,
        "profit_factor": 0.0,
        "expectancy": 0.0,
        "avg_bars": 0.0,
        "best": 0.0,
        "worst": 0.0,
    }
    out = format_report(_result(trades=empty))
    assert "—" in out  # derived stats shown as em-dash, not a misleading 0


def test_nan_sharpe_renders_dash() -> None:
    out = format_report(_result(sharpe=float("nan")))
    assert "—" in out


def test_print_report_smoke(capsys: Any) -> None:
    print_report(_result())
    assert "PASS" in capsys.readouterr().out


def _oos_series(start: str = "2019-01-01", end: str = "2022-12-31", seed: int = 0) -> pd.Series:
    """A daily OOS-return series spanning the covid_2020 / hike_2022 windows."""
    idx = pd.date_range(start, end, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.0005, 0.01, len(idx)), index=idx)


def test_oos_returns_render_regime_block() -> None:
    out = format_report(_result(oos_returns=_oos_series()))
    assert "REGIME" in out
    # the full-sample row is always present, and a stress window that overlaps
    # the data (covid_2020) renders too — at least one regime line.
    assert "full" in out
    assert "covid_2020" in out


def test_no_oos_returns_omits_regime_block() -> None:
    # an old-style result without the key still formats (backward-compat).
    out = format_report(_result())
    assert "REGIME" not in out
    assert "BENCHMARK" not in out
    # the original blocks are intact
    assert "PERFORMANCE" in out
    assert "GATES" in out


def test_benchmark_arg_renders_benchmark_block() -> None:
    oos = _oos_series()
    bench = pd.Series(np.random.default_rng(7).normal(0.0003, 0.008, len(oos)), index=oos.index)
    out = format_report(_result(oos_returns=oos), benchmark=bench)
    assert "BENCHMARK" in out
    assert "beta" in out.lower()
    assert "alpha" in out.lower()
    # regime block is still present alongside the benchmark block
    assert "REGIME" in out


def test_benchmark_without_oos_returns_is_silent() -> None:
    # benchmark supplied but no gated returns to compare -> no new blocks, no crash.
    bench = pd.Series(np.random.default_rng(1).normal(0.0, 0.01, 50))
    out = format_report(_result(), benchmark=bench)
    assert "BENCHMARK" not in out
    assert "REGIME" not in out


def test_empty_oos_returns_omits_blocks() -> None:
    out = format_report(_result(oos_returns=pd.Series(dtype=float)))
    assert "REGIME" not in out
    assert "BENCHMARK" not in out


def test_ungraded_regime_row_says_why_instead_of_dashes() -> None:
    """qs-qqk: a row of ``—`` reads as "no data" to every reader, but the usual cause is that
    the split never graded that window. The report must name which one it is."""
    out = format_report(_result(oos_returns=_oos_series()))
    assert "gfc_2008" in out
    gfc_line = next(ln for ln in out.splitlines() if "gfc_2008" in ln)
    assert "not graded (coverage unknown)" in gfc_line, gfc_line
    assert "Sharpe" not in gfc_line, "an ungraded window must not render a metric row"
