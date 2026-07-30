"""End-to-end: cross-sectional FX momentum on a NEW asset class (fx.spot).

Proves the framework runs cleanly on G10 FX vs USD, fetched through the same
``YahooChartSource`` (Yahoo v8 chart endpoint) that serves us.stock — the only
thing that changed to enable FX was the ``supported_markets`` allowlist, an
``fx_spot.yaml`` market config, and a registry route.

CRITICAL — quote conventions differ across G10. Yahoo quotes some pairs as
``xxxUSD=X`` (USD per 1 unit foreign: EURUSD, GBPUSD, AUDUSD, NZDUSD) and others
as ``USDxxx=X`` (foreign units per 1 USD: USDJPY, USDCAD, USDCHF, USDSEK, USDNOK).
A cross-sectional rank is only meaningful if every series measures the same thing,
so we normalize ALL of them to "value of the foreign currency in USD": keep the
``xxxUSD=X`` pairs as-is, invert (``1/price``) the ``USDxxx=X`` pairs. After that a
rising series always means the foreign currency strengthened against the dollar.

The signal is dollar-neutral cross-sectional momentum: rank the nine currencies by
trailing ~63-day return, go long the strongest tercile / short the weakest, gross
exposure 1.0, net 0.0. It is causal (the rank at t uses prices through t only), so
the truncation-invariance gate stays OK. A REJECT verdict is an acceptable outcome —
the point is the pipeline runs end-to-end on FX and the leakage/truncation gate holds.

    uv run python research/fx_momentum_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# G10 vs USD. Yahoo quote convention is encoded in the ticker itself:
#   xxxUSD=X -> USD per 1 unit foreign (already "foreign value in USD")
#   USDxxx=X -> foreign units per 1 USD (invert to get "foreign value in USD")
PAIRS = [
    "EURUSD=X",
    "GBPUSD=X",
    "AUDUSD=X",
    "NZDUSD=X",
    "USDJPY=X",
    "USDCAD=X",
    "USDCHF=X",
    "USDSEK=X",
    "USDNOK=X",
]
START = datetime(2015, 1, 1, tzinfo=UTC)
END = datetime(2025, 6, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _foreign_ccy(code: str) -> str:
    """The non-USD currency in a Yahoo FX ticker, used as the panel column label."""
    pair = code.replace("=X", "")
    base, quote = pair[:3], pair[3:]
    return quote if base == "USD" else base


def normalized_close(src: YahooChartSource, code: str) -> pd.Series | None:
    """Daily close as 'value of the foreign currency in USD', or None if no data.

    ``USDxxx=X`` pairs are inverted so every series shares one orientation; the
    ``xxxUSD=X`` pairs are already in that orientation and kept as-is."""
    bars = src.fetch_bars(Symbol("fx", "spot", code), start=START, end=END)
    if bars.empty:
        return None
    close = bars.set_index("ts")["close"].astype(float)
    if code.startswith("USD"):
        close = 1.0 / close  # invert: now USD per 1 unit foreign
    return close.rename(_foreign_ccy(code))


def load_fx_panel(src: YahooChartSource) -> pd.DataFrame:
    """(dates x currencies) normalized close panel, inner-joined on shared dates.

    Each column is one foreign currency's value in USD (normalized_close already
    renamed the series to the foreign currency code)."""
    series: dict[str, pd.Series] = {}
    for code in PAIRS:
        s = normalized_close(src, code)
        if s is not None:
            series[str(s.name)] = s
    return pd.DataFrame(series).sort_index().dropna(how="any")


def fx_momentum(bundle: dict[str, pd.DataFrame], *, lookback: int = 63, k: int = 3) -> pd.DataFrame:
    """Dollar-neutral cross-sectional FX momentum: long top-k / short bottom-k by
    trailing ``lookback``-day return, equal-weight within each leg, gross 1.0.

    Causal — the trailing return at date t reads prices through t only, and the
    cross-sectional rank is row-local, so truncating future bars never changes a
    past weight (truncation-invariance gate stays OK)."""
    close = bundle["close"]
    mom = close / close.shift(lookback) - 1.0
    longs = (mom.rank(axis=1, ascending=False) <= k).astype(float)
    shorts = (mom.rank(axis=1, ascending=True) <= k).astype(float)
    w_long = longs.div(longs.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w_short = shorts.div(shorts.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    return (w_long - w_short) * 0.5  # net 0, gross 1


def main() -> None:
    src = YahooChartSource()
    close = load_fx_panel(src)
    print(
        f"normalized FX close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}"
    )
    print(f"currencies (foreign value in USD): {', '.join(close.columns)}\n")

    res = run_experiment(
        fx_momentum,
        {"close": close},
        family="fx_momentum",
        lookback=63,
        holding=21,
        n_trials=5,
        ledger_root=LEDGER,
        exp_id="fx_momentum_g10",
    )
    print(format_report(res))


if __name__ == "__main__":
    main()
