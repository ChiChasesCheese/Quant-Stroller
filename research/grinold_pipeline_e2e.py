"""The Grinold-Kahn pipeline on REAL committed data — signal -> forecast -> sizing -> honesty.

Companion to ``citadel_book_e2e.py`` (which proves the pod book): this runs the *alpha* pipeline
end to end on the committed ``market_data/`` US-equity baseline (no network), exercising the
modules added in this initiative together:

    cross-sectional momentum score
      -> information_coefficient (skill)                     [research.grinold_breadth]
      -> grinold_forecast  (alpha = vol . IC . score)         [research.grinold_forecast]
      -> a causal long/short book (demeaned forecast, lag-1)
      -> factor_model_covariance + factor_risk_decomposition  [quant.portfolio]
      -> the HONESTY battery on the realized return stream:
         naive vs Lo-corrected annualized Sharpe, PSR, Minimum Track Record Length,
         Harvey-Liu haircut, Ulcer/Martin                     [quant.experiment.stats / backtest]
      -> Amihud illiquidity of the universe                   [quant.data.liquidity]

    uv run python -m research.grinold_pipeline_e2e
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.backtest.metrics import martin_ratio, ulcer_index
from quant.core.symbols import Symbol
from quant.data.liquidity import amihud_illiquidity
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.stats import (
    haircut_sharpe,
    lo_annualized_sharpe,
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
)
from quant.portfolio.factor_risk import factor_risk_decomposition, fit_factor_risk_model
from research.grinold_breadth import information_coefficient
from research.grinold_forecast import grinold_forecast

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
MARKET = "DIA"
UNIVERSE = [
    "MSFT",
    "IBM",
    "CSCO",
    "QCOM",
    "TXN",
    "ORCL",
    "ACN",
    "AMD",
    "JNJ",
    "AMGN",
    "PG",
    "CL",
    "MCD",
    "COST",
    "HD",
    "GS",
    "BAC",
    "AXP",
    "BLK",
    "CVX",
    "COP",
    "DE",
    "CAT",
    "BA",
    "DIS",
]


def _panel(symbols: list[str], field: str) -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def main() -> None:
    close = _panel([*UNIVERSE, MARKET], "close")
    volume = _panel(UNIVERSE, "volume")
    names = [c for c in UNIVERSE if c in close.columns]
    rets = close[names].pct_change(fill_method=None)
    print(
        f"loaded {len(names)} names, {close.shape[0]} days ({close.index[0].date()} -> {close.index[-1].date()})"
    )

    # 1) cross-sectional 12-1 momentum score, z-scored each day (causal)
    mom = (
        (1.0 + rets)
        .rolling(231, min_periods=231)
        .apply(lambda x: x.prod() - 1.0, raw=True)
        .shift(21)
    )
    z = mom.sub(mom.mean(axis=1), axis=0).div(mom.std(axis=1), axis=0)

    # 2) forecasting skill: IC of yesterday's score vs today's return
    ic = information_coefficient(z.shift(1), rets)
    print(f"\nmomentum IC (rank-free, daily): {ic:+.4f}")

    # 3) Grinold forecast: alpha = vol . IC . score  (per-name trailing vol)
    vol = rets.rolling(63, min_periods=63).std()
    alpha = grinold_forecast(z.fillna(0.0), ic=ic, vol=vol.bfill())

    # 4) a causal long/short book from the forecast (demean -> gross-1 -> lag 1 day)
    raw_w = alpha.sub(alpha.mean(axis=1), axis=0)
    w = raw_w.div(raw_w.abs().sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
    strat = (w.shift(1) * rets).sum(axis=1, min_count=1).dropna()
    equity = (1.0 + strat).cumprod()

    # 5) the book's factor exposure on the last date (structured risk model, market = DIA factor)
    factor = close[MARKET].pct_change(fill_method=None).rename("MKT").to_frame()
    model = fit_factor_risk_model(rets.dropna(), factor.reindex(rets.index).dropna())
    decomp = factor_risk_decomposition(w.iloc[-1].reindex(model.loadings.index).fillna(0.0), model)
    print(
        f"book factor risk: {decomp.factor_fraction:5.1%} systematic / "
        f"{1 - decomp.factor_fraction:5.1%} idiosyncratic (stock selection)"
    )

    # 6) the HONESTY battery on the realized return stream
    n = len(strat)
    periodic = float(strat.mean() / strat.std())
    naive_ann = periodic * math.sqrt(252)
    lo_ann = lo_annualized_sharpe(strat, 252)
    print("\n--- honesty battery (is this edge real?) ---")
    print(
        f"  annualized Sharpe : naive {naive_ann:+.2f}  vs  Lo serial-corr-corrected {lo_ann:+.2f}"
    )
    print(f"  PSR  P(SR>0)      : {probabilistic_sharpe_ratio(naive_ann, n):.3f}")
    mtrl = minimum_track_record_length(naive_ann, prob=0.95)
    print(
        f"  MinTRL @95%       : {mtrl / 252:.1f} yr needed  vs  {n / 252:.1f} yr observed "
        f"-> {'SIGNIFICANT' if n >= mtrl else 'NOT yet significant'}"
    )
    hc = haircut_sharpe(naive_ann, n_obs=n, n_tests=20)
    print(
        f"  Harvey-Liu haircut: {hc.haircut_ratio:.0%} cut at 20 trials -> surviving Sharpe {hc.haircut_sharpe:+.2f}"
    )
    print(
        f"  Ulcer / Martin    : ulcer {ulcer_index(equity):.3f}, martin {martin_ratio(equity):+.2f}"
    )

    # 7) tradeability: Amihud illiquidity of the universe (impact per $1M)
    illiq = amihud_illiquidity(close[names], volume).dropna().sort_values()
    print(
        f"\nAmihud illiquidity (impact per $1M): most liquid {illiq.index[0]} {illiq.iloc[0]:.4f}, "
        f"least liquid {illiq.index[-1]} {illiq.iloc[-1]:.4f}"
    )


if __name__ == "__main__":
    main()
