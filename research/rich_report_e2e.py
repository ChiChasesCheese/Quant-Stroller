"""End-to-end: the *now-complete* freqtrade-style report on real committed OHLCV.

``run_experiment`` used to throw away most of what ``compute_metrics`` produced —
the report could only show OOS Sharpe + MaxDD, with the Family as an em-dash.
It now carries the whole metric set (Sortino / Calmar / CAGR / total return /
avg daily return / win-day % / MaxDD duration) and the family tag on
``result.detail``, and ``format_report`` renders them in a PERFORMANCE block.

This script loads the committed daily close panel (``CsvBarStore(root="market_data")``
— no network), runs a simple cross-sectional momentum signal through the mandatory
``run_experiment`` chokepoint, and prints the rich table so you can see every
field populated on *real* data, with real gates and real trade stats.

    uv run python research/rich_report_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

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
LEDGER = LedgerRoot.canonical()


def load_close_panel(symbols: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    store = CsvBarStore(root="market_data")
    series: dict[str, pd.Series] = {}
    for code in symbols:
        bars = store.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
        if bars.empty:
            continue
        series[code] = bars.set_index("ts")["close"]
    return pd.DataFrame(series).sort_index().dropna(how="any")


def momentum_signal(bundle: dict[str, pd.DataFrame], *, window: int = 60) -> pd.DataFrame:
    """Cross-sectional momentum: long the top-half 60-day winners, equal weight.

    Causal (only past closes); rebalanced daily."""
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    winners = past_ret.rank(axis=1, ascending=False) <= (close.shape[1] // 2)
    w = winners.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def main() -> None:
    close = load_close_panel(UNIVERSE)
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    res = run_experiment(
        momentum_signal,
        {"close": close},
        family="xs_momentum",
        lookback=60,
        holding=20,
        n_trials=4,
        ledger_root=LEDGER,
        periods_per_year=252,
        exp_id="rich_report_e2e",
    )
    print(format_report(res))

    # The fields the report could previously not show — now populated end-to-end.
    m = res.detail["metrics"]
    print(
        "\nnow-complete detail['metrics'] keys: "
        + ", ".join(sorted(m))
        + f"\nfamily={res.detail['family']!r}  "
        f"(legacy keys still present: max_dd={res.detail['max_dd']:.4f}, "
        f"n_trades={res.detail['trades']['n_trades']:.0f})"
    )


if __name__ == "__main__":
    main()
