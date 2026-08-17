"""End-to-end demo of the point-in-time universe-selection pipeline.

Exercises ``research/universe_pipeline.py`` (the freqtrade-pairlist analog; moved out of
``quant.data`` in qs-6yyk.1 because this demo was its only consumer) all the
way through the mandatory ``run_experiment`` chokepoint, fully OFFLINE: it loads
the committed daily baseline in ``market_data/`` via ``CsvBarStore`` (cache-first,
zero network), builds a tradable-universe mask with a composable filter pipeline,
and runs a causal cross-sectional 12-1 momentum signal that is masked by that
universe — so the universe pipeline literally decides which names are eligible to
be held each day.

Run: uv run --extra dev --extra backtest --extra app python research/universe_pipeline_demo.py
A REJECT verdict is a fine outcome — the point is to drive the pipeline end-to-end
honestly (causal signal, multiple-testing-deflated Sharpe), not to find alpha.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from universe_pipeline import (  # sibling module in research/ (flat code zone)
    AgeFilter,
    LiquidityFilter,
    PriceFilter,
    build_universe,
    summarize_universe,
)

from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

# US large-cap baseline (no ETFs) committed under market_data/, ~2004 -> present.
SYMBOLS = [
    "AAPL",
    "ABT",
    "ACN",
    "ADBE",
    "AMD",
    "AMGN",
    "AMZN",
    "AXP",
    "BA",
    "BAC",
    "BLK",
    "BMY",
    "C",
    "CAT",
    "CL",
    "CMCSA",
    "COP",
    "COST",
    "CRM",
    "CSCO",
    "CVX",
    "DE",
    "DHR",
    "DIS",
    "DUK",
    "GILD",
    "GOOGL",
    "GS",
    "HD",
    "HON",
    "IBM",
    "INTC",
    "JNJ",
    "JPM",
    "KO",
    "LLY",
    "LMT",
    "LOW",
    "MA",
    "MCD",
    "MDT",
    "META",
    "MO",
    "MRK",
    "MS",
    "MSFT",
    "NEE",
    "NFLX",
    "NKE",
    "NVDA",
    "ORCL",
    "PEP",
    "PFE",
    "PG",
    "PNC",
    "QCOM",
    "RTX",
    "SBUX",
    "SCHW",
    "SLB",
    "SO",
    "SPGI",
    "T",
    "TMO",
    "TXN",
    "UNH",
    "UNP",
    "UPS",
    "USB",
    "V",
    "VZ",
    "WFC",
    "WMT",
    "XOM",
]

START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2023, 12, 31, tzinfo=UTC)
MIN_BARS = 252  # drop tickers with under ~1y of history in-window


def load_bundle() -> dict[str, pd.DataFrame]:
    """Build aligned close & volume panels (dates x tickers) from the committed
    baseline, OFFLINE via CsvBarStore (cache-first; the window is fully covered so
    zero network is hit)."""
    store = CsvBarStore()
    closes: dict[str, pd.Series] = {}
    volumes: dict[str, pd.Series] = {}
    for code in SYMBOLS:
        df = load_bars(Symbol.parse(f"us.stock.{code}"), START, END, store=store)
        if len(df) < MIN_BARS:
            continue
        s = df.set_index("ts")
        closes[code] = s["close"]
        volumes[code] = s["volume"]

    close = pd.DataFrame(closes).sort_index()
    volume = pd.DataFrame(volumes).reindex(index=close.index, columns=close.columns)
    # Keep only tickers with enough non-NaN history; align both panels.
    enough = close.notna().sum() >= MIN_BARS
    cols = close.columns[enough]
    return {"close": close[cols], "volume": volume[cols]}


def xs_momentum(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Causal cross-sectional 12-1 momentum, dollar-neutral, universe-masked.

    Trailing 12-month return skipping the most recent month: pct_change(231) at t
    uses only close[t-231..t], shifted a further 21 bars so the freshest month is
    excluded (no lookahead). Rank within the eligible universe each day, long the
    top decile / short the bottom decile, gross-normalized to 1 per side so the
    book is dollar-neutral. Cells outside the universe mask carry zero weight, so
    the pipeline decides eligibility."""
    close = bundle["close"]

    # Recompute the same tradable-universe mask from the bundle (run_experiment
    # rebuilds the signal per walk-forward fold on a truncated panel, so the mask
    # must be derived from `bundle`, not closed over from a full-sample object).
    mask = build_universe(
        [
            PriceFilter(min_price=5.0),
            AgeFilter(min_bars=MIN_BARS),
            LiquidityFilter(min_dollar_volume=5e7, window=21),
        ],
        bundle,
    )

    mom = close.pct_change(231, fill_method=None).shift(21)
    mom = mom.where(mask)  # only rank names eligible as of each date

    n = mask.sum(axis=1)
    decile = (n // 10).clip(lower=1)  # >=1 name per leg once the universe is non-empty

    rank_hi = mom.rank(axis=1, ascending=False, method="first")
    rank_lo = mom.rank(axis=1, ascending=True, method="first")
    longs = rank_hi.le(decile, axis=0).astype(float)
    shorts = rank_lo.le(decile, axis=0).astype(float)

    raw = longs - shorts
    raw = raw.where(mask, 0.0)  # belt-and-suspenders: zero outside the universe
    gross = raw.abs().sum(axis=1).replace(0, np.nan)
    return raw.div(gross, axis=0).fillna(0.0)


def main() -> None:
    bundle = load_bundle()
    close = bundle["close"]
    print(
        f"[data] offline baseline via CsvBarStore: {close.shape[1]} tickers, "
        f"{close.shape[0]} sessions, {close.index.min().date()} -> {close.index.max().date()}"
    )

    mask = build_universe(
        [
            PriceFilter(min_price=5.0),
            AgeFilter(min_bars=MIN_BARS),
            LiquidityFilter(min_dollar_volume=5e7, window=21),
        ],
        bundle,
    )
    summ = summarize_universe(mask)
    print(
        "\n[universe] freqtrade-pairlist-analog pipeline "
        "(PriceFilter -> AgeFilter -> LiquidityFilter):"
    )
    print(f"  ever-tradable names : {int(summ['n_tickers'])}")
    print(f"  avg names / day     : {summ['avg_names_per_day']:.1f}")
    print(
        f"  min / max per day   : {int(summ['min_names_per_day'])} / "
        f"{int(summ['max_names_per_day'])}"
    )
    print(f"  avg daily churn     : {summ['avg_daily_churn']:.2f} names")

    ledger_root = Path(
        "/tmp/claude-0/-home-user-Quant-Stroller/"
        "1b098222-1cc5-5ac4-a237-51f127367ad0/scratchpad/ledger"
    )
    res = run_experiment(
        xs_momentum,
        bundle,
        family="xs_momentum_universe_demo",
        lookback=252,
        holding=21,
        n_trials=10,
        ledger_root=ledger_root,
        exp_id="universe_pipeline_demo",
    )

    t = res.detail["trades"]
    print(
        f"\n[verdict] {res.verdict}  (OOS Sharpe {res.sharpe:+.2f}, "
        f"MaxDD {res.detail['max_dd']:.1%})"
    )
    print("[gates]")
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")
    print("[trades]")
    print(f"  n_trades      : {int(t['n_trades'])}")
    print(f"  win_rate      : {t['win_rate']:.1%}")
    print(f"  profit_factor : {t['profit_factor']:.2f}")
    print(f"  expectancy    : {t['expectancy']:+.4f}")
    print(f"  avg_bars      : {t['avg_bars']:.1f}")


if __name__ == "__main__":
    main()
