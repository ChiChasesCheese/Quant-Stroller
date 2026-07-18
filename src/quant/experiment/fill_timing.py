"""Fill-timing sensitivity report — next-open vs MOC/close-fill (qs-54e).

Research helper only. Does **not** change ``VectorEngine`` default fill
semantics (close-to-close with a one-bar causal shift). Side-by-side equity
curves and the optional gross-edge WARN live in experiment *summary* so a
fragile edge surfaces without becoming a kill gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import GateResult

# Practitioner red line: avg single-trade gross / round-trip cost < 2 → WARN.
_EDGE_RATIO_THRESHOLD = 2.0


@dataclass(frozen=True)
class FillTimingReport:
    """Side-by-side equity under two fill assumptions (same decision weights)."""

    equity_next_open: pd.Series
    equity_close_fill: pd.Series
    terminal_next_open: float
    terminal_close_fill: float

    def summary(self) -> dict[str, Any]:
        return {
            "equity_next_open": self.equity_next_open,
            "equity_close_fill": self.equity_close_fill,
            "terminal_next_open": self.terminal_next_open,
            "terminal_close_fill": self.terminal_close_fill,
            "terminal_gap": self.terminal_next_open - self.terminal_close_fill,
        }


def _portfolio_equity(
    weights: pd.DataFrame,
    prices: pd.DataFrame,
    *,
    fee: float = 0.0,
) -> pd.Series:
    """Causal held-book equity: ``w.shift(1) * pct_change(prices) - turnover * fee``."""
    w = weights.reindex(index=prices.index, columns=prices.columns).shift(1).fillna(0.0)
    rets = prices.pct_change(fill_method=None).fillna(0.0)
    dw = w.diff().abs().fillna(0.0)
    port = (w * rets).sum(axis=1) - dw.sum(axis=1) * float(fee)
    return (1.0 + port).cumprod()


def compare_fill_timing(
    weights: pd.DataFrame,
    *,
    close: pd.DataFrame,
    open_: pd.DataFrame,
    fee: float = 0.0,
) -> FillTimingReport:
    """Build next-open vs close-fill (MOC) equity curves from the same weights.

    - **close_fill**: open-to-close research default twin — close-to-close returns
      after a one-bar causal shift (matches ``VectorEngine`` mark convention).
    - **next_open**: same held weights, but marks with open-to-open returns
      (next-open fill approximation).

    Both paths are causal. Diverges when the open/close gap is economically
    material; identical when ``open_ == close``.
    """
    open_px = open_.reindex_like(close)
    eq_open = _portfolio_equity(weights, open_px, fee=fee)
    eq_close = _portfolio_equity(weights, close, fee=fee)
    return FillTimingReport(
        equity_next_open=eq_open,
        equity_close_fill=eq_close,
        terminal_next_open=float(eq_open.iloc[-1]) if len(eq_open) else 1.0,
        terminal_close_fill=float(eq_close.iloc[-1]) if len(eq_close) else 1.0,
    )


def fill_timing_edge_warn(
    avg_gross_bps: float,
    round_trip_bps: float,
    *,
    threshold: float = _EDGE_RATIO_THRESHOLD,
) -> GateResult:
    """WARN when average single-trade gross / round-trip cost is below ``threshold``.

    Advisory only — never FAIL. Empty/non-positive round-trip → OK (nothing to
    compare against honestly).
    """
    rt = float(round_trip_bps)
    gross = float(avg_gross_bps)
    if not (rt > 0.0) or not pd.notna(rt) or not pd.notna(gross):
        return GateResult(
            "fill_timing_edge",
            Severity.OK,
            "no round-trip cost basis for edge check",
            {"avg_gross_bps": gross, "round_trip_bps": rt, "ratio": float("nan")},
        )
    ratio = gross / rt
    detail = {
        "avg_gross_bps": gross,
        "round_trip_bps": rt,
        "ratio": float(ratio),
        "threshold": float(threshold),
    }
    if ratio < threshold:
        return GateResult(
            "fill_timing_edge",
            Severity.WARN,
            f"avg gross {gross:.1f} bps / round-trip {rt:.1f} bps = {ratio:.2f} < {threshold:g}",
            detail,
        )
    return GateResult(
        "fill_timing_edge",
        Severity.OK,
        f"avg gross {gross:.1f} bps / round-trip {rt:.1f} bps = {ratio:.2f} ≥ {threshold:g}",
        detail,
    )


def fill_timing_summary(
    weights: pd.DataFrame,
    *,
    close: pd.DataFrame,
    open_: pd.DataFrame | None,
    avg_gross_bps: float,
    round_trip_bps: float,
    fee: float = 0.0,
) -> dict[str, Any]:
    """Bundle equity side-by-side (when open available) + edge WARN for detail dict."""
    edge = fill_timing_edge_warn(avg_gross_bps, round_trip_bps)
    out: dict[str, Any] = {
        "edge": {
            "severity": edge.severity.value,
            "message": edge.message,
            **edge.detail,
        }
    }
    if open_ is not None and not open_.empty:
        report = compare_fill_timing(weights, close=close, open_=open_, fee=fee)
        out.update(report.summary())
    return out
