"""End-to-end: the complete experiment report on real committed OHLCV.

Loads the committed daily close panel (``CsvBarStore(root="market_data")`` — no
network), runs a cross-sectional momentum signal through the mandatory
``run_experiment`` chokepoint, then prints ``format_report`` with a SPY
benchmark. Because the gated result now carries ``detail["oos_returns"]``, the
report renders the full set of blocks: headline + performance + trades +
REGIME (per-stress-window Sharpe/return/drawdown) + BENCHMARK (alpha/beta/IR vs
SPY) + gates.

    uv run python research/full_report_e2e.py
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

STORE = CsvBarStore(root="market_data")
START = datetime(2008, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()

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


def _close(codes: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    cols: dict[str, pd.Series] = {}
    for code in codes:
        bars = STORE.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
        if not bars.empty:
            cols[code] = bars.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().dropna(how="any")


def momentum(bundle: dict[str, pd.DataFrame], *, window: int = 60) -> pd.DataFrame:
    """Causal cross-sectional momentum: long the top-half 60-day winners, equal weight."""
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    winners = past_ret.rank(axis=1, ascending=False) <= (close.shape[1] // 2)
    w = winners.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _spy_returns() -> pd.Series:
    spy = STORE.read_bars(Symbol("us", "stock", "SPY"), "1d", start=START, end=END)
    return spy.set_index("ts")["close"].pct_change(fill_method=None)


def main() -> None:
    close = _close(UNIVERSE)
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    res = run_experiment(
        momentum,
        {"close": close},
        family="xs_momentum",
        lookback=60,
        holding=20,
        n_trials=4,
        ledger_root=LEDGER,
        exp_id="full_report_e2e",
    )
    print(format_report(res, benchmark=_spy_returns()))


if __name__ == "__main__":
    main()
