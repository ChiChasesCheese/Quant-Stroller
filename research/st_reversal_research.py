"""1-week short-term reversal on committed US large-caps — a cost/liquidity capacity test.

The classic short-term reversal (long the recent 5-day losers, short the winners) prints a
glorious *gross* Sharpe and then dies on contact with the trading desk: the signal decays in
days, so the book turns over almost completely every bar, and turnover x spread eats the edge.
This script does the honest accounting on the committed ``market_data/`` US-equity baseline
(no network): gross vs net-of-cost at 5bps and 10bps, the Amihud liquidity ranking, and the
honesty battery (PSR / MinTRL / Harvey-Liu haircut) run on the NET series — because the net
series is the only one a desk could ever trade.

    uv run python -m research.st_reversal_research
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.turnover import cost_drag, portfolio_turnover
from quant.core.symbols import Symbol
from quant.data.liquidity import amihud_illiquidity
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.stats import honesty_report

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
PPY = 252  # US trading days/year

# ~25 liquid large-caps from the committed baseline (drop ETFs; this is single-name reversal).
UNIVERSE = [
    "AAPL", "MSFT", "IBM", "CSCO", "QCOM", "INTC", "TXN", "ORCL", "NVDA", "AMD",
    "JNJ", "PFE", "MRK", "LLY", "MDT",
    "PG", "KO", "PEP", "WMT", "MCD",
    "JPM", "BAC", "WFC", "GS", "AXP",
    "XOM", "CVX",
]


def _panels(symbols: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Committed (close, volume) panels, aligned on the union calendar."""
    store = CsvBarStore()
    closes: dict[str, pd.Series] = {}
    vols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            df = df.set_index("ts")
            closes[s] = df["close"]
            vols[s] = df["volume"]
    close = pd.DataFrame(closes).sort_index().dropna(how="all")
    volume = pd.DataFrame(vols).reindex(index=close.index, columns=close.columns)
    return close, volume


def reversal_weights(rets: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional, gross-1 long/short reversal weights formed through t-1.

    signal = -(trailing 5-day return); demean across names each day; normalize to gross 1
    (sum |w| = 1). These are the *target* weights as of the close of day t; the strategy lags
    them one bar (``.shift(1)``) before earning day t's return, so nothing is forward-looking.
    """
    trailing5 = (1.0 + rets).rolling(5, min_periods=5).apply(lambda x: x.prod() - 1.0, raw=True)
    signal = -trailing5  # reversal: long the losers, short the winners
    demeaned = signal.sub(signal.mean(axis=1), axis=0)  # dollar-neutral
    gross = demeaned.abs().sum(axis=1)
    weights = demeaned.div(gross.where(gross > 0.0), axis=0)
    return weights.dropna(how="all")


def main() -> None:
    close, volume = _panels(UNIVERSE)
    rets = close.pct_change(fill_method=None)
    print(
        f"loaded {close.shape[1]} names, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})"
    )

    weights = reversal_weights(rets)
    # Causal strategy return: weights known through t-1 earn day-t return.
    strat = (weights.shift(1) * rets).sum(axis=1, min_count=1).dropna()

    # --- gross performance ---
    gross_m = compute_metrics((1.0 + strat).cumprod())
    gross_sharpe = gross_m.sharpe
    gross_ann_ret = (1.0 + strat.mean()) ** PPY - 1.0

    # --- the core: turnover -> cost drag -> net ---
    turn = portfolio_turnover(weights)
    drag5 = cost_drag(weights, cost_bps=5, periods_per_year=PPY)
    drag10 = cost_drag(weights, cost_bps=10, periods_per_year=PPY)

    # Net daily series: subtract the per-bar traded-notional cost (both legs) from each day's
    # return, so the Sharpe — not just the mean — reflects the cost. traded_t hits day t.
    traded = weights.fillna(0.0).diff().abs().sum(axis=1)  # Σ|Δw|, one row per bar
    cost5 = traded * (5 / 1e4)
    cost10 = traded * (10 / 1e4)
    net5 = (strat - cost5.reindex(strat.index).fillna(0.0)).dropna()
    net10 = (strat - cost10.reindex(strat.index).fillna(0.0)).dropna()
    net5_sharpe = compute_metrics((1.0 + net5).cumprod()).sharpe
    net10_sharpe = compute_metrics((1.0 + net10).cumprod()).sharpe

    print("\n=== gross vs net (the capacity question) ===")
    print(f"  one-sided turnover/day : {turn:.3f}  (~{turn * PPY:.0f}x/yr book replacement)")
    print(f"  gross  ann.ret {gross_ann_ret:+.1%}   Sharpe {gross_sharpe:+.2f}")
    print(f"  cost drag @ 5bps : {drag5:+.1%}/yr   -> net Sharpe {net5_sharpe:+.2f}")
    print(f"  cost drag @10bps : {drag10:+.1%}/yr   -> net Sharpe {net10_sharpe:+.2f}")

    # --- liquidity: where does the signal live? ---
    illiq = amihud_illiquidity(close, volume).sort_values()
    print("\n=== Amihud illiquidity (impact per $1M; low = deep/liquid) ===")
    print("  most liquid :", ", ".join(f"{n}({v:.3g})" for n, v in illiq.head(5).items()))
    print("  least liquid:", ", ".join(f"{n}({v:.3g})" for n, v in illiq.tail(5).items()))

    # --- honest validation: verdict must be on the NET series ---
    print("\n=== honesty battery (n_trials=10) ===")
    for label, series in (("GROSS", strat), ("NET@5bps", net5)):
        h = honesty_report(series, n_trials=10, periods_per_year=PPY)
        print(
            f"  {label:9s}: naive {h.naive_sharpe:+.2f} | Lo {h.lo_sharpe:+.2f} | "
            f"PSR {h.psr:.3f} | MinTRL {h.required_years:.1f}y vs {h.observed_years:.1f}y obs | "
            f"haircut {h.haircut_ratio:.0%} -> surviving {h.surviving_sharpe:+.2f} | "
            f"significant={h.significant}"
        )

    net_verdict = honesty_report(net5, n_trials=10, periods_per_year=PPY)
    verdict = "PASS" if net_verdict.significant else "REJECT"
    print(f"\nVERDICT on NET@5bps series: {verdict}")
    if verdict == "REJECT":
        print(
            "  classic 'great gross, dead net': the 5-day signal decays in days, so the book "
            "turns over ~fully every bar and turnover x spread erases the gross edge."
        )


if __name__ == "__main__":
    main()
