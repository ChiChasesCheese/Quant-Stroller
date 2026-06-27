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


def _result(
    *,
    verdict: str = "PASS",
    sharpe: float = 1.23,
    exp_id: str = "abc123def456",
    trades: dict[str, float] | None = None,
    gates: list[GateResult] | None = None,
) -> ExperimentResult:
    detail: dict[str, Any] = {
        "max_dd": -0.1234,
        "trades": _trades() if trades is None else trades,
    }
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
