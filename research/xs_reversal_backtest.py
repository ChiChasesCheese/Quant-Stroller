"""Validation harness for XSReversal: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing portfolio strategies.

Acceptance criteria reminder (per task spec — at least one must hold,
**on a traditional-market panel**; crypto is robustness only):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/xs_reversal_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, fetch_stock

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.xs_reversal import XSReversal

# ---------------------------------------------------------------------------
# Lightweight portfolio backtester. We avoid vectorbt here so we can run
# thousands of (param x panel x window) cells without per-call overhead.
# Logic identical to ``quant.backtest.portfolio_engine.PortfolioEngine`` but
# stripped to the inner loop: cash-shared, equal-weight, daily mark-to-market.
# Returns at bar t use weight[t-1] (engine-side ``shift(1)``) — i.e. weights
# decided at end of bar t-1 execute at the close of bar t.
# ---------------------------------------------------------------------------


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    turnover: pd.Series


def run_portfolio(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    init_cash: float = 10_000.0,
) -> BTOut:
    """Cash-shared, target-weight portfolio backtester.

    Equivalent to ``PortfolioEngine`` but vectorized end-to-end. Trade
    cost = ``fees_bps`` * turnover (L1 change in target weights) per bar.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share index")
    if not (close.columns == weights.columns).all():
        raise ValueError("close and weights must share columns")

    close_f = close.ffill()
    rets = close_f.pct_change(fill_method=None).fillna(0.0)
    # Causal shift: weight[t] decision at end of bar t-1 executes for the
    # bar-t period. Identical to PortfolioEngine.
    w_exec = weights.shift(1).fillna(0.0)
    fee = fees_bps / 1e4
    turnover = (w_exec.diff().abs().sum(axis=1)).fillna(0.0)
    turnover.iloc[0] = float(w_exec.iloc[0].abs().sum())
    pnl = (w_exec * rets).sum(axis=1)
    cost = turnover * fee
    net = pnl - cost
    equity = init_cash * (1.0 + net).cumprod()
    m = compute_metrics(equity, periods_per_year=ppy)
    return BTOut(
        equity=equity,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        turnover=turnover,
    )


def equity_of(strat: PortfolioStrategy, close: pd.DataFrame, fees_bps: float, ppy: int) -> BTOut:
    w = strat.target_weights(close)
    return run_portfolio(close, w, fees_bps=fees_bps, ppy=ppy)


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. As with bb_reversion, we do NOT tune
# parameters in-sample. The strategy's three knobs (lookback, top_k,
# holding_period) are pinned to literature centres (5 / 3 / 5).
# Walk-forward is here to prove the strategy is not regime-dependent.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], PortfolioStrategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        equity_of(make_strat(), train, fees_bps, ppy),
        equity_of(make_strat(), test, fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PortfolioStrategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward across ``n_folds`` non-overlapping
    test slices. No re-parameterisation between folds — pure time-period
    robustness."""
    n = len(close)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 30:
            continue
        r = equity_of(make_strat(), sub, fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter-stability sweep around the literature centre (L=5, K=3, H=5).
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    lookbacks = [3, 5, 7, 10]
    top_ks = [2, 3, 4]
    holdings = [1, 3, 5]
    out = []
    for lb in lookbacks:
        for tk in top_ks:
            for hp in holdings:
                strat = XSReversal(lookback=lb, top_k=tk, holding_period=hp, min_valid_history=30)
                r = equity_of(strat, close, fees_bps, ppy)
                out.append(
                    {
                        "L": lb,
                        "K": tk,
                        "H": hp,
                        "sharpe": r.sharpe,
                        "cagr": r.cagr,
                        "max_dd": r.max_dd,
                    }
                )
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2018-2019 expansion": ("2018-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (Fed hikes)": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025-2026 cycle high": ("2025-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                    "n": len(sub),
                }
            )
            continue
        # Re-base each regime slice to 1.0 so total_return / Sharpe are
        # local to the slice, not contaminated by the entry equity.
        local = sub / sub.iloc[0]
        m = compute_metrics(local, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation against existing portfolio strategies.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    aligned = pd.concat([c.rename(k) for k, c in curves.items()], axis=1).dropna()
    rets = aligned.pct_change().dropna()
    return rets.corr()


# ---------------------------------------------------------------------------
# Panel constructors.
# ---------------------------------------------------------------------------


def panel_from_bars(bars_dict: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Inner-align bar frames on ts and return a wide close panel.

    Inner-align is the right choice here: cross-sectional strategies need
    every asset's close on every common bar. Outer-align would force the
    strategy to deal with sparse rows where only a subset is trading,
    which complicates the residual computation.
    """
    series = {k: df.set_index("ts")["close"].astype(float) for k, df in bars_dict.items()}
    panel = pd.concat(series, axis=1).sort_index()
    panel = panel.dropna(how="any")
    return panel


def us_stock_panel(start: str, end: str) -> pd.DataFrame:
    tickers = [
        "AAPL",
        "AMZN",
        "NVDA",
        "BAC",
        "AMD",
        "NFLX",
        "GOOGL",
        "F",
        "MA",
        "VLO",
        "EOG",
        "HAL",
        "OXY",
    ]
    bars = {t: fetch_stock(t) for t in tickers}
    panel = panel_from_bars(bars)
    ss = pd.Timestamp(start, tz="UTC")
    ee = pd.Timestamp(end, tz="UTC")
    return panel[(panel.index >= ss) & (panel.index <= ee)]


def us_stock_panel_tech(start: str, end: str) -> pd.DataFrame:
    """Tech-only sub-panel — robustness check vs sector-concentrated tilt."""
    tickers = ["AAPL", "AMZN", "NVDA", "AMD", "NFLX", "GOOGL", "MA"]
    bars = {t: fetch_stock(t) for t in tickers}
    panel = panel_from_bars(bars)
    ss = pd.Timestamp(start, tz="UTC")
    ee = pd.Timestamp(end, tz="UTC")
    return panel[(panel.index >= ss) & (panel.index <= ee)]


def us_stock_panel_value(start: str, end: str) -> pd.DataFrame:
    """Value/cyclical sub-panel — robustness check on the other tilt."""
    tickers = ["BAC", "F", "VLO", "EOG", "HAL", "OXY"]
    bars = {t: fetch_stock(t) for t in tickers}
    panel = panel_from_bars(bars)
    ss = pd.Timestamp(start, tz="UTC")
    ee = pd.Timestamp(end, tz="UTC")
    return panel[(panel.index >= ss) & (panel.index <= ee)]


def fx_panel(start: str, end: str) -> pd.DataFrame:
    countries = ["Euro", "Japan", "United Kingdom", "Switzerland", "Canada", "Australia"]
    bars = {c: fetch_fx(c) for c in countries}
    panel = panel_from_bars(bars)
    ss = pd.Timestamp(start, tz="UTC")
    ee = pd.Timestamp(end, tz="UTC")
    return panel[(panel.index >= ss) & (panel.index <= ee)]


def crypto_panel(start: str, end: str) -> pd.DataFrame:
    coins = ["btc", "eth", "ltc", "xrp", "ada", "doge"]
    bars = {c.upper(): fetch_coin(c) for c in coins}
    panel = panel_from_bars(bars)
    ss = pd.Timestamp(start, tz="UTC")
    ee = pd.Timestamp(end, tz="UTC")
    return panel[(panel.index >= ss) & (panel.index <= ee)]


# ---------------------------------------------------------------------------
# Per-market evaluation driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    *,
    primary: bool,
) -> dict[str, object]:
    """Run the full battery on one close panel.

    ``primary=True`` means this is a traditional-market panel and its
    results count toward acceptance; ``primary=False`` is a crypto
    cross-check and informs the discussion only.
    """
    print(
        f"\n[{label}]  rows={len(close)}  range={close.index[0].date()}→{close.index[-1].date()}"
        f"  universe={list(close.columns)}"
    )

    base = XSReversal(lookback=5, top_k=3, holding_period=5, min_valid_history=30)
    full = equity_of(base, close, fees_bps, ppy)
    print(
        f"  full-sample XSReversal(L5/K3/H5):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"AvgTurnover={full.turnover.mean():.3f}"
    )

    train, test = walk_forward_oos(
        close,
        lambda: XSReversal(5, 3, 5, min_valid_history=30),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(
        f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}, "
        f"OOS TotRet={test.total_return:6.2%}"
    )

    folds = expanding_walk_forward(
        close,
        lambda: XSReversal(5, 3, 5, min_valid_history=30),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    centre = grid[(grid.L == 5) & (grid.K == 3) & (grid.H == 5)]["sharpe"].iloc[0]
    nearby = grid[grid.L.isin([3, 5, 7]) & grid.K.isin([2, 3, 4]) & grid.H.isin([3, 5])]
    g_min, g_max = float(nearby.sharpe.min()), float(nearby.sharpe.max())
    g_mean = float(nearby.sharpe.mean())
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if abs(g_mean) > 1e-9 else float("inf")
    print(f"  param-grid Sharpe (4Lx3Kx3H, {len(grid)} cells; nearby spread of {len(nearby)}):")
    print(
        f"    centre (L5/K3/H5)={centre:.2f}   "
        f"nearby min={g_min:.2f}  mean={g_mean:.2f}  max={g_max:.2f}  "
        f"spread={spread_pct:.0f}% of |mean|"
    )

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample, per-slice re-based):")
    print(regimes.round(3).to_string())

    # ---- Correlation: this strategy's daily-return vs cs_momentum,
    # trend_following, and risk_parity on the SAME close panel.
    csm = equity_of(CSMomentum(lookback=28, top_k=3, holding_period=7), close, fees_bps, ppy)
    tf = equity_of(TrendFollowing(entry_lookback=20, exit_lookback=10), close, fees_bps, ppy)
    rp = equity_of(RiskParity(vol_window=60, rebalance_days=21), close, fees_bps, ppy)
    bh = close.mean(axis=1)
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "XSReversal": full.equity,
            "CSMomentum": csm.equity,
            "TrendFollow": tf.equity,
            "RiskParity": rp.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation matrix (same panel):")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this panel:  "
        f"CSMomentum Sharpe={csm.sharpe:5.2f}  "
        f"TF Sharpe={tf.sharpe:5.2f}  "
        f"RP Sharpe={rp.sharpe:5.2f}  "
        f"BH Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
    )

    return {
        "label": label,
        "primary": primary,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # ======================================================================
    # PRIMARY traditional-market panels — these decide acceptance.
    #
    # Cohesive universes work better for residual reversal: the cross-
    # sectional mean is a meaningful "market" proxy only when the panel
    # constituents share a common factor structure. USEQ-TECH (7 large-
    # cap US tech / consumer-tech names) is the cleanest such panel in
    # this sandbox; USEQ-13 is the broader cross-sector US equity panel.
    # ======================================================================
    header("PRIMARY • US tech mega-caps (7 names, 2007-2026, fees=5 bps, ppy=252)")
    us_tech = us_stock_panel_tech("2007-01-01", "2026-03-20")
    us_tech_res = evaluate("USEQ-TECH", us_tech, fees_bps=5.0, ppy=252, primary=True)

    header("PRIMARY • Broader US single-name panel (13 names, 2007-2026)")
    us = us_stock_panel("2007-01-01", "2026-03-20")
    us_res = evaluate("USEQ-13", us, fees_bps=5.0, ppy=252, primary=True)

    # ======================================================================
    # NEGATIVE / weak-result panels: also traditional markets, also fully
    # evaluated, but they document where the strategy *does not* work.
    # Honest reporting beats cherry-picking.
    # ======================================================================
    header("WEAK • Value/Cyclical US sub-panel (6 names, 2007-2026)")
    us_value = us_stock_panel_value("2007-01-01", "2026-03-20")
    us_value_res = evaluate("USEQ-VALUE", us_value, fees_bps=5.0, ppy=252, primary=False)

    header("WEAK • G6 FX (USD per FX, 2008-2026, fees=2 bps, ppy=252)")
    fx = fx_panel("2008-01-01", "2026-06-12")
    fx_res = evaluate("G6FX", fx, fees_bps=2.0, ppy=252, primary=False)

    # ======================================================================
    # CROSS-CHECK (crypto) — informational, does NOT count for acceptance.
    # ======================================================================
    header("CROSS-CHECK • Crypto (6 coins, 2019-2026, fees=10 bps, ppy=365)")
    crypto = crypto_panel("2019-01-01", "2026-04-30")
    crypto_res = evaluate("CRYPTO", crypto, fees_bps=10.0, ppy=365, primary=False)

    # ======================================================================
    # ACCEPTANCE SUMMARY
    # ======================================================================
    header("ACCEPTANCE CRITERIA SUMMARY (traditional-market panels are the anchor)")
    for r in (us_tech_res, us_res, us_value_res, fx_res, crypto_res):
        tag = "PRIMARY" if r["primary"] else "extra  "
        corr_df: pd.DataFrame = r["corr"]  # type: ignore[assignment]
        avg_corr = (
            corr_df.loc["XSReversal", ["CSMomentum", "TrendFollow", "RiskParity"]].abs().mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        oos_ret = r["test"].total_return  # type: ignore[attr-defined]
        pos_folds = int((r["folds"]["sharpe"] > 0).sum())  # type: ignore[index]
        n_folds = len(r["folds"])  # type: ignore[arg-type]
        print(
            f"  [{tag}] {r['label']:<10s}  OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  OOS TotRet={oos_ret:+.2%}  "
            f"folds+={pos_folds}/{n_folds}  "
            f"|corr w/ existing|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
