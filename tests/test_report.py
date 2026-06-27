from __future__ import annotations

from typing import Any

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
) -> ExperimentResult:
    detail: dict[str, Any] = {
        "max_dd": -0.1234,
        "trades": _trades() if trades is None else trades,
    }
    if family is not None:
        detail["family"] = family
    detail["metrics"] = _metrics() if metrics is None else metrics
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
