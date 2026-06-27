"""End-to-end: benchmark-relative stats on real committed OHLCV.

Loads the committed daily close panel (``CsvBarStore(root="market_data")`` — no
network), builds a simple long-only cross-sectional momentum basket's daily
return, and compares it to a benchmark — SPY's daily return if present, else an
equal-weight basket of the same names. Prints ``relative_summary``: beta, alpha,
information ratio, and the benchmark's market change, so you can see whether the
strategy's profit is real alpha or just the market it rode.

    uv run python research/benchmark_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.benchmark import relative_summary
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore

UNIVERSE = [
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "JPM",
    "XOM",
    "JNJ",
    "PG",
    "CVX",
    "KO",
    "AXP",
    "BAC",
    "CAT",
    "CSCO",
    "DIS",
]
START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)


def _close_series(store: CsvBarStore, code: str) -> pd.Series | None:
    bars = store.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
    if bars.empty:
        return None
    return bars.set_index("ts")["close"]


def load_close_panel(store: CsvBarStore, symbols: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    series: dict[str, pd.Series] = {}
    for code in symbols:
        s = _close_series(store, code)
        if s is not None:
            series[code] = s
    return pd.DataFrame(series).sort_index().dropna(how="any")


def momentum_basket_return(close: pd.DataFrame, *, window: int = 60) -> pd.Series:
    """Daily return of a long-only top-half 60-day-momentum equal-weight basket.

    Weights are causal (formed from closes through t-1, held over t), so the
    basket return at t is last bar's weights dotted with today's asset returns."""
    asset_ret = close.pct_change(fill_method=None)
    past_ret = close.pct_change(window, fill_method=None)
    winners = past_ret.rank(axis=1, ascending=False) <= (close.shape[1] // 2)
    w = winners.astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    return (w.shift(1) * asset_ret).sum(axis=1).rename("strategy")


def benchmark_return(store: CsvBarStore, close: pd.DataFrame) -> tuple[pd.Series, str]:
    """SPY daily return if the committed baseline has it, else equal-weight basket."""
    spy = _close_series(store, "SPY")
    if spy is not None:
        return spy.pct_change(fill_method=None).rename("benchmark"), "SPY"
    ew = close.pct_change(fill_method=None).mean(axis=1).rename("benchmark")
    return ew, "equal-weight basket"


def main() -> None:
    store = CsvBarStore(root="market_data")
    close = load_close_panel(store, UNIVERSE)
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}"
    )

    strat = momentum_basket_return(close).dropna()
    bench, bench_name = benchmark_return(store, close)
    print(f"benchmark: {bench_name}\n")

    summary = relative_summary(strat, bench)
    print(f"{'beta':<18}{summary['beta']:+.4f}")
    print(f"{'alpha (annualized)':<18}{summary['alpha']:+.4%}")
    print(f"{'information_ratio':<18}{summary['information_ratio']:+.4f}")
    print(f"{'market_change':<18}{summary['market_change']:+.2%}")
    print(f"{'total_return':<18}{summary['total_return']:+.2%}")


if __name__ == "__main__":
    main()
