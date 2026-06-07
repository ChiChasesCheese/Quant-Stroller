"""Extra investigations beyond the main walk-forward harness.

Specifically:
  - Buy-and-hold baselines for SPY and each FX pair so the regime
    decomposition has something to compare against (criterion 3).
  - Single-asset variants of the strategy on SPY and on each FX pair.
  - A coarser walk-forward (3 folds, 50% min train) to estimate
    average OOS Sharpe over wider test slices (each fold ~290 bars).
  - Per-asset contribution decomposition on the full panel.

Run:  uv run python research/ts_momentum_extra.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from data_loader import fetch_fx, fetch_us_equity, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.ts_momentum import TSMomentum

START = "2019-01-01"
END = "2026-05-01"
INIT_CASH = 100_000.0
FEES_BPS = 3.0
PERIODS = 252


def _series_to_panel(name: str, df: pd.DataFrame) -> pd.Series:
    out = df[["ts", "close"]].dropna().drop_duplicates(subset="ts")
    return out.set_index("ts")["close"].rename(name)


def build_trad_panel() -> pd.DataFrame:
    us = slice_window(fetch_us_equity(), START, END)
    panel = pd.DataFrame({"SPY": _series_to_panel("SPY", us)})
    for label, country in [
        ("EUR", "Euro"),
        ("JPY", "Japan"),
        ("GBP", "United Kingdom"),
        ("CHF", "Switzerland"),
    ]:
        fx_bars = slice_window(fetch_fx(country), START, END)
        panel[label] = _series_to_panel(label, fx_bars)
    return panel.sort_index().ffill().dropna(how="all")


def buy_and_hold_metrics(panel: pd.DataFrame, asset: str) -> dict[str, float]:
    px = panel[asset].dropna()
    eq = (px / px.iloc[0]) * INIT_CASH
    m = compute_metrics(eq, periods_per_year=PERIODS)
    return {
        "asset": asset,
        "sharpe": round(m.sharpe, 3),
        "sortino": round(m.sortino, 3),
        "cagr": round(m.cagr, 4),
        "max_dd": round(m.max_drawdown, 4),
        "total_ret": round(m.total_return, 4),
    }


REGIMES = {
    "2020-2021": ("2020-01-01", "2021-12-31"),
    "2022": ("2022-01-01", "2022-12-31"),
    "2023-2025": ("2023-01-01", "2026-05-01"),
}


def regime_table_bh(panel: pd.DataFrame, asset: str) -> pd.DataFrame:
    rows = []
    px = panel[asset].dropna()
    for label, (s, e) in REGIMES.items():
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        sub = px[(px.index >= s_ts) & (px.index <= e_ts)]
        if len(sub) < 30:
            continue
        eq = (sub / sub.iloc[0]) * INIT_CASH
        m = compute_metrics(eq, periods_per_year=PERIODS)
        rows.append(
            {
                "regime": label,
                "asset": asset,
                "sharpe": round(m.sharpe, 3),
                "max_dd": round(m.max_drawdown, 4),
                "total_ret": round(m.total_return, 4),
            }
        )
    return pd.DataFrame(rows)


def single_asset_backtest(panel: pd.DataFrame, asset: str) -> dict[str, float]:
    sub = panel[[asset]].dropna()
    strat = TSMomentum(
        lookbacks=(21, 63, 252),
        vol_window=60,
        target_vol_per_asset=0.10,
        max_weight_per_asset=1.0,  # single-asset: cap at full
        rebalance_days=21,
        periods_per_year=PERIODS,
    )
    w = strat.target_weights(sub)
    engine = PortfolioEngine(init_cash=INIT_CASH, fees_bps=FEES_BPS, periods_per_year=PERIODS)
    res = engine.run(sub, w)
    return {
        "asset": asset,
        "sharpe": round(res.sharpe, 3),
        "sortino": round(res.sortino, 3),
        "cagr": round(res.cagr, 4),
        "max_dd": round(res.max_drawdown, 4),
        "total_ret": round(res.total_return, 4),
        "avg_weight": round(float(w[asset].mean()), 3),
    }


def main() -> None:
    panel = build_trad_panel()
    print(f"Panel: {panel.shape}  {panel.index[0]} -> {panel.index[-1]}")

    print("\n========== Buy-and-hold baselines per asset ==========")
    bh_rows = [buy_and_hold_metrics(panel, a) for a in panel.columns]
    print(pd.DataFrame(bh_rows).to_string(index=False))

    print("\n========== Buy-and-hold by regime ==========")
    for a in panel.columns:
        print(regime_table_bh(panel, a).to_string(index=False))
        print()

    print("\n========== Single-asset TSMomentum (each traditional instrument) ==========")
    sa_rows = [single_asset_backtest(panel, a) for a in panel.columns]
    print(pd.DataFrame(sa_rows).to_string(index=False))

    print("\n========== Coarser walk-forward (3 folds, 50% min train) ==========")
    n = len(panel)
    min_train = int(n * 0.5)
    test_block = (n - min_train) // 3
    engine = PortfolioEngine(init_cash=INIT_CASH, fees_bps=FEES_BPS, periods_per_year=PERIODS)
    rows = []
    for f in range(3):
        ts0 = min_train + f * test_block
        ts1 = min_train + (f + 1) * test_block if f < 2 else n
        sub = panel.iloc[:ts1]
        strat = TSMomentum()
        w = strat.target_weights(sub)
        res = engine.run(sub, w)
        eq = res.equity.iloc[ts0:ts1]
        eq_norm = (eq / eq.iloc[0]) * INIT_CASH
        m = compute_metrics(eq_norm, periods_per_year=PERIODS)
        rows.append(
            {
                "fold": f,
                "n": len(eq_norm),
                "test_start": str(panel.index[ts0].date()),
                "test_end": str(panel.index[ts1 - 1].date()),
                "sharpe": round(m.sharpe, 3),
                "sortino": round(m.sortino, 3),
                "max_dd": round(m.max_drawdown, 4),
                "cagr": round(m.cagr, 4),
            }
        )
    coarse = pd.DataFrame(rows)
    print(coarse.to_string(index=False))
    print(f"\nMean OOS Sharpe (coarse 3 folds): {coarse['sharpe'].mean():.3f}")
    print(f"Median: {coarse['sharpe'].median():.3f}")

    print("\n========== Per-asset turnover + average weight ==========")
    strat = TSMomentum()
    w = strat.target_weights(panel)
    print("Average weight per asset (full panel):")
    print(w.mean().round(4).to_string())
    print("\nTime fully invested (weight > 0):")
    print((w > 0).mean().round(4).to_string())

    print("\n========== 2022-only zoom: TSMomentum vs SPY buy-and-hold ==========")
    s, e = REGIMES["2022"]
    s_ts = pd.Timestamp(s, tz="UTC")
    e_ts = pd.Timestamp(e, tz="UTC")
    full_run = PortfolioEngine(
        init_cash=INIT_CASH, fees_bps=FEES_BPS, periods_per_year=PERIODS
    ).run(panel, TSMomentum().target_weights(panel))
    eq_22 = full_run.equity[(full_run.equity.index >= s_ts) & (full_run.equity.index <= e_ts)]
    eq_22_norm = (eq_22 / eq_22.iloc[0]) * INIT_CASH
    m_22 = compute_metrics(eq_22_norm, periods_per_year=PERIODS)
    px_22 = panel["SPY"][(panel.index >= s_ts) & (panel.index <= e_ts)].dropna()
    spy_22 = (px_22 / px_22.iloc[0]) * INIT_CASH
    m_spy = compute_metrics(spy_22, periods_per_year=PERIODS)
    print(
        f"TSMomentum 2022: Sharpe {m_22.sharpe:.3f}  MaxDD {m_22.max_drawdown:.4f}  Total {m_22.total_return:.4f}"
    )
    print(
        f"SPY buy-hold 2022: Sharpe {m_spy.sharpe:.3f}  MaxDD {m_spy.max_drawdown:.4f}  Total {m_spy.total_return:.4f}"
    )


if __name__ == "__main__":
    main()
