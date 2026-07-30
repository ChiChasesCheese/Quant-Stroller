"""End-to-end: the portfolio-construction hook on real committed OHLCV.

Runs the SAME cross-sectional signal through the mandatory ``run_experiment``
chokepoint twice — once raw, once with a turnover-reducing constructor
(``turnover_blend(lam=0.8)``) wired in via the new ``construct=`` hook — and
prints both verdicts, OOS Sharpe, MaxDD and the trade stats. A short-horizon
reversal signal trades a lot; the constructor should hold the book longer
(higher ``avg_bars``), i.e. cut turnover, on real data.

    uv run python research/portfolio_construct_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import ConstructFn, ExperimentResult, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.construction import turnover_blend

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
    panel = pd.DataFrame(series).sort_index()
    return panel.dropna(how="any")


def reversal_signal(bundle: dict[str, pd.DataFrame], *, window: int = 5) -> pd.DataFrame:
    """Short-horizon cross-sectional reversal: long the biggest 5-day losers,
    equal-weight, rebalanced daily. Causal (only past closes), high turnover."""
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    losers = past_ret.rank(axis=1, ascending=True) <= (close.shape[1] // 2)
    w = losers.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def blend(lam: float) -> ConstructFn:
    """Adapt ``turnover_blend`` to the ``(weights, bundle) -> weights`` hook shape."""

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return turnover_blend(weights, lam=lam)

    return _construct


def _report(tag: str, res: ExperimentResult) -> None:
    trades = res.detail["trades"]
    print(
        f"{tag:18} verdict={res.verdict:7}  "
        f"sharpe={res.sharpe:6.2f}  "
        f"maxDD={res.detail['max_dd']:7.2%}  "
        f"n_trades={trades['n_trades']:.0f}  avg_bars={trades['avg_bars']:.2f}  "
        f"profit_factor={trades['profit_factor']:.2f}"
    )


def main() -> None:
    close = load_close_panel(UNIVERSE)
    print(
        f"committed close panel {close.shape}  {close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    bundle = {"close": close}
    common = dict(
        family="xs_reversal",
        lookback=5,
        holding=5,
        n_trials=4,
        periods_per_year=252,
    )

    raw = run_experiment(
        reversal_signal, bundle, ledger_root=LEDGER, exp_id="construct_raw", **common
    )
    blended = run_experiment(
        reversal_signal,
        bundle,
        ledger_root=LEDGER,
        exp_id="construct_blend",
        construct=blend(0.8),
        **common,
    )

    _report("raw", raw)
    _report("turnover_blend.8", blended)

    cut = blended.detail["trades"]["avg_bars"] / max(raw.detail["trades"]["avg_bars"], 1e-9)
    print(
        f"\nconstructor held positions {cut:.1f}x longer on average "
        f"(avg_bars {raw.detail['trades']['avg_bars']:.2f} -> "
        f"{blended.detail['trades']['avg_bars']:.2f}) — lower turnover, same gated pipeline."
    )


if __name__ == "__main__":
    main()
