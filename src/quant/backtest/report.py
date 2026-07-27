"""A freqtrade-style tabular summary of an ``ExperimentResult``.

``format_report`` renders a clean, aligned, multi-line ASCII table grouped into
four blocks — a headline (exp_id / verdict / family), a *performance* section
(the full risk-adjusted set surfaced from ``compute_metrics``: Sharpe, Sortino,
Calmar, CAGR, total return, avg daily return, win-day %, MaxDD and its underwater
duration), a *trades* section (the trade-quality stats), and a *gates* section
(each robustness gate's OK/WARN/FAIL verdict and message). It is a pure function:
it only reads the public fields of the result and returns a string.
``print_report`` is a thin convenience that prints it.

Degenerate values are handled gracefully so the table never crashes on a real
result: ``inf`` (e.g. a profit factor with no losing trade) renders ``"inf"``,
``NaN`` renders the em-dash ``"—"``, and an empty trade list renders ``"—"`` for
every derived stat rather than a misleading ``0``.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import pandas as pd

from quant.backtest.benchmark import relative_summary
from quant.backtest.regime import regime_breakdown

if TYPE_CHECKING:
    from quant.experiment.harness import ExperimentResult

_DASH = "—"
_RULE_W = 64
_LABEL_W = 16
_SEV_LABEL = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}


def format_report(result: ExperimentResult, *, benchmark: pd.Series | None = None) -> str:
    """Render ``result`` as a freqtrade-style aligned ASCII table (pure).

    Backward-compatible: ``format_report(result)`` renders the original
    headline / performance / trades / gates blocks unchanged. When
    ``result.detail`` carries a non-empty ``"oos_returns"`` Series an extra
    **REGIME** block (per-stress-window Sharpe / return / drawdown via
    :func:`regime_breakdown`) is inserted before the gates; when a
    ``benchmark`` return Series is also supplied a **BENCHMARK** block
    (beta / alpha / IR / market-change via :func:`relative_summary`) follows
    it. A result lacking ``"oos_returns"`` silently omits both new blocks.
    """
    detail: dict[str, Any] = result.detail
    trades: dict[str, Any] = detail.get("trades") or {}
    metrics: dict[str, Any] = detail.get("metrics") or {}
    oos = detail.get("oos_returns")
    oos = oos if isinstance(oos, pd.Series) and not oos.empty else None

    lines: list[str] = []
    lines.append("=" * _RULE_W)
    lines.append(f"  EXPERIMENT REPORT  ·  {result.exp_id}")
    lines.append("=" * _RULE_W)

    # --- headline ---------------------------------------------------------
    lines.append(_kv("Verdict", str(result.verdict)))
    lines.append(_kv("Family", str(detail.get("family") or _DASH)))

    # --- performance / risk -----------------------------------------------
    lines.append("-" * _RULE_W)
    lines.append("  PERFORMANCE")
    lines.append("-" * _RULE_W)
    lines.append(_kv("OOS Sharpe", _num(result.sharpe, "{:.2f}")))
    lines.append(_kv("Sortino", _num(metrics.get("sortino"), "{:.2f}")))
    lines.append(_kv("Calmar", _num(metrics.get("calmar"), "{:.2f}")))
    lines.append(_kv("CAGR", _pct(metrics.get("cagr"), 2)))
    lines.append(_kv("Total Return", _pct(metrics.get("total_return"), 2)))
    lines.append(_kv("Avg Daily Ret", _pct(metrics.get("avg_daily_return"), 3)))
    lines.append(_kv("Win Day %", _pct(metrics.get("win_day_pct"), 1)))
    lines.append(_kv("Max Drawdown", _pct(detail.get("max_dd"), 2)))
    lines.append(_kv("MaxDD Duration", _bars(metrics.get("max_drawdown_duration"))))

    # --- trades -----------------------------------------------------------
    lines.append("-" * _RULE_W)
    lines.append("  TRADES")
    lines.append("-" * _RULE_W)
    has_trades = _as_float(trades.get("n_trades")) >= 1.0
    lines.append(_kv("# Trades", _int(trades.get("n_trades")) if has_trades else "0"))
    lines.append(_kv("Win Rate", _pct(trades.get("win_rate"), 1) if has_trades else _DASH))
    lines.append(
        _kv("Profit Factor", _num(trades.get("profit_factor"), "{:.2f}") if has_trades else _DASH)
    )
    lines.append(
        _kv("Expectancy", _num(trades.get("expectancy"), "{:.4f}") if has_trades else _DASH)
    )
    lines.append(
        _kv("Avg Bars Held", _num(trades.get("avg_bars"), "{:.2f}") if has_trades else _DASH)
    )
    lines.append(_kv("Best Trade", _num(trades.get("best"), "{:.4f}") if has_trades else _DASH))
    lines.append(_kv("Worst Trade", _num(trades.get("worst"), "{:.4f}") if has_trades else _DASH))

    # --- regime + benchmark (only when gated OOS returns are present) ------
    if oos is not None:
        lines.extend(_regime_block(oos))
        if benchmark is not None:
            lines.extend(_benchmark_block(oos, benchmark))

    # --- gates ------------------------------------------------------------
    lines.append("-" * _RULE_W)
    lines.append("  GATES")
    lines.append("-" * _RULE_W)
    if result.gates:
        name_w = max(len(g.name) for g in result.gates)
        for g in result.gates:
            status = _SEV_LABEL.get(g.severity.value, g.severity.value.upper())
            lines.append(f"  {g.name:<{name_w}}  {status:<4}  {g.message}")
    else:
        lines.append(f"  {_DASH} no gates")

    lines.append("=" * _RULE_W)
    return "\n".join(lines)


def print_report(result: ExperimentResult, *, benchmark: pd.Series | None = None) -> None:
    """Print ``format_report(result)`` — a thin I/O convenience."""
    print(format_report(result, benchmark=benchmark))


def _regime_block(returns: pd.Series, data_index: pd.Index | None = None) -> list[str]:
    """Per-regime rows (Sharpe / total return / max drawdown) from the gated OOS returns.

    qs-qqk: an empty window prints **why** it is empty instead of a row of dashes. Dashes read
    as "no data" to every reader, but the usual cause is that ``purged_embargo_split`` grades
    only the back half of the series, so a crisis sitting in the training half was never scored
    — a methodology problem, not a data gap. ``data_index`` (the panel index the OOS series was
    carved out of) is what separates the two; without it the row says coverage is unknown."""
    breakdown = regime_breakdown(returns, data_index=data_index)
    lines = ["-" * _RULE_W, "  REGIME", "-" * _RULE_W]
    name_w = max((len(str(name)) for name in breakdown.index), default=1)
    for name, row in breakdown.iterrows():
        if not int(row.get("n_days") or 0):
            lines.append(f"  {name!s:<{name_w}}  {row.get('status')}")
            continue
        sharpe = _num(row.get("sharpe"), "{:.2f}")
        ret = _pct(row.get("total_return"), 2)
        dd = _pct(row.get("max_drawdown"), 2)
        lines.append(f"  {name!s:<{name_w}}  Sharpe {sharpe:>7}  Ret {ret:>9}  MaxDD {dd:>9}")
    return lines


def _benchmark_block(returns: pd.Series, benchmark: pd.Series) -> list[str]:
    """Benchmark-relative stats (beta / alpha / IR / market change / total
    return) of the gated OOS returns against ``benchmark`` daily returns."""
    rel = relative_summary(returns, benchmark)
    lines = ["-" * _RULE_W, "  BENCHMARK", "-" * _RULE_W]
    lines.append(_kv("Beta", _num(rel.get("beta"), "{:.2f}")))
    lines.append(_kv("Alpha (ann.)", _pct(rel.get("alpha"), 2)))
    lines.append(_kv("Info Ratio", _num(rel.get("information_ratio"), "{:.2f}")))
    lines.append(_kv("Market Change", _pct(rel.get("market_change"), 2)))
    lines.append(_kv("Total Return", _pct(rel.get("total_return"), 2)))
    return lines


def _kv(label: str, value: str) -> str:
    return f"  {label:<{_LABEL_W}}{value}"


def _as_float(x: object) -> float:
    """Coerce a possibly-``None``/``Any`` value to float; non-numerics -> NaN."""
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        try:
            return float(x)
        except ValueError:
            return float("nan")
    return float("nan")


def _num(x: object, spec: str = "{:.4f}") -> str:
    """Format a scalar, rendering NaN as ``—`` and ±inf as ``inf``/``-inf``."""
    v = _as_float(x)
    if math.isnan(v):
        return _DASH
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return spec.format(v)


def _pct(x: object, decimals: int) -> str:
    """Format a fraction as a percentage (``0.6`` -> ``60.0%``), NaN/inf-safe."""
    v = _as_float(x)
    if math.isnan(v):
        return _DASH
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return f"{v * 100:.{decimals}f}%"


def _int(x: object) -> str:
    v = _as_float(x)
    if math.isnan(v) or math.isinf(v):
        return _DASH
    return str(round(v))


def _bars(x: object) -> str:
    """Render a bar count as ``N bars`` (NaN/inf -> em-dash)."""
    n = _int(x)
    return _DASH if n == _DASH else f"{n} bars"
