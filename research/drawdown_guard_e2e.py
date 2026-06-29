"""Drawdown guard on a deep-drawdown asset — does the circuit breaker cap the downside?

Long TLT (20y Treasuries) suffered a ~-43% drawdown in the 2022 rate shock — a slow grind
that vol targeting alone doesn't fully catch. The drawdown guard stands aside once the
strategy breaches a drawdown threshold and re-enters on recovery. This shows the classic
tradeoff: the guard caps max drawdown at the cost of some return (it sits out part of the
recovery). It's a risk-management overlay, not an alpha source.

    uv run python research/drawdown_guard_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.portfolio.risk_overlay import apply_drawdown_guard

START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def main() -> None:
    tlt = (
        YahooChartSource()
        .fetch_bars(Symbol(market="us", kind="stock", code="TLT"), START, END)
        .set_index("ts")["close"]
    )
    raw = tlt.pct_change(fill_method=None).dropna()

    print(f"{'overlay':<22}{'Sharpe':>8}{'CAGR':>8}{'MaxDD':>9}")
    m = compute_metrics((1 + raw).cumprod())
    print(f"{'TLT raw (no guard)':<22}{m.sharpe:>8.2f}{m.cagr:>8.1%}{m.max_drawdown:>9.1%}")
    for thr in (0.25, 0.20, 0.15):
        g = apply_drawdown_guard(raw, threshold=thr)
        mg = compute_metrics((1 + g).cumprod())
        print(
            f"{'guard @ ' + f'{thr:.0%}':<22}{mg.sharpe:>8.2f}{mg.cagr:>8.1%}{mg.max_drawdown:>9.1%}"
        )
    print("\n  The guard caps MaxDD (stands aside past the threshold) at some CAGR cost —")
    print("  a risk overlay, not alpha. It composes with vol_target (multiply the scales).")


if __name__ == "__main__":
    main()
