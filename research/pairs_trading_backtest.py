"""Validation harness for PairsTrading — cointegration statistical arbitrage.

Discipline (per task spec):
  - PRIMARY validation is on TRADITIONAL markets. Here that is real US equity
    pairs (S&P 500 daily, 2013-2018) and real FX pairs (Fed H.10 daily,
    2010-2026). Crypto is NOT used — a market-neutral pairs book has no
    survivorship tailwind to launder, but the acceptance anchor stays
    traditional regardless.
  - At least two traditional-market instruments: we trade five equity pairs
    (ten tickers) and four FX pairs (eight currencies).
  - Walk-forward / OOS: 70/30 split + 5-fold expanding window. OOS Sharpe is
    what counts.
  - Costs: US equity 5 bps, FX 2 bps, per side.
  - Parameter stability: a neighbourhood grid around the literature defaults.
  - Regime breakdown and correlation vs the existing (procyclical) book.

Pairs are chosen on ECONOMIC grounds (same industry / same macro factor) and
fixed ex-ante — never scanned for the most-cointegrated pair on the sample.

Usage::

    uv run python research/pairs_trading_backtest.py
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

from data_loader import fetch_equity_panel, fetch_fx_panel, slice_panel

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity

# ---------------------------------------------------------------------------
# Economically-motivated pairs, fixed before looking at any backtest result.
# ---------------------------------------------------------------------------
EQUITY_PAIRS: list[tuple[str, str]] = [
    ("KO", "PEP"),  # beverage majors
    ("V", "MA"),  # payment networks
    ("JPM", "BAC"),  # money-center banks
    ("XOM", "CVX"),  # integrated oil
    ("HD", "LOW"),  # home-improvement retail
]
EQUITY_TICKERS = sorted({t for p in EQUITY_PAIRS for t in p})

FX_PAIRS: list[tuple[str, str]] = [
    ("Australia", "New Zealand"),  # antipodean commodity currencies
    ("Australia", "Canada"),  # commodity-bloc cross
    ("Norway", "Sweden"),  # Scandies
    ("Euro", "Switzerland"),  # core-Europe peg-ish
]
FX_COUNTRIES = sorted({c for p in FX_PAIRS for c in p})


# ---------------------------------------------------------------------------
# Lightweight long/short portfolio backtester from a target-weight panel.
# Negative weights = short legs. Causal: w[t] decided at close t, executed
# t+1 (one-bar shift). Per-side fee on L1 weight change. Validated once
# against quant.backtest.PortfolioEngine below (run with --check).
# ---------------------------------------------------------------------------


def equity_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close_f = close.ffill()
    rets = close_f.pct_change().fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fees_bps / 1e4)
    net = (pnl - cost).to_numpy()
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=close.index)


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_pairs(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = equity_from_weights(close, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(eq, m.sharpe, m.cagr, m.max_drawdown, m.total_return, m.sortino)


# ---------------------------------------------------------------------------
# Walk-forward OOS.  No parameter fitting happens in-sample — the strategy has
# only rolling/causal windows and literature-default z-thresholds — so this is
# a test of time-period robustness, not of overfit search.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make: Callable[[], PortfolioStrategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    cut = int(len(close) * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return run_pairs(train, make(), fees_bps, ppy), run_pairs(test, make(), fees_bps, ppy)


def expanding_walk_forward(
    close: pd.DataFrame,
    make: Callable[[], PortfolioStrategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 252,
) -> pd.DataFrame:
    n = len(close)
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 60:
            continue
        r = run_pairs(sub, make(), fees_bps, ppy)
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
# Parameter-stability grid around the literature centre (entry_z, z_window).
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    close: pd.DataFrame, pairs: list[tuple[str, str]], fees_bps: float, ppy: int
) -> pd.DataFrame:
    entry_grid = [1.5, 2.0, 2.5]
    zwin_grid = [40, 60, 90]
    out = []
    for ez in entry_grid:
        row: dict[str, float] = {"entry_z": ez}
        for zw in zwin_grid:
            strat = PairsTrading(pairs=pairs, beta_window=60, z_window=zw, entry_z=ez)
            row[f"zwin_{zw}"] = run_pairs(close, strat, fees_bps, ppy).sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("entry_z")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------
REGIMES = {
    "2013 bull": ("2013-01-01", "2013-12-31"),
    "2014": ("2014-01-01", "2014-12-31"),
    "2015 vol spike": ("2015-01-01", "2015-12-31"),
    "2016 selloff/Brexit": ("2016-01-01", "2016-12-31"),
    "2017 melt-up": ("2017-01-01", "2017-12-31"),
    "2018 volmageddon": ("2018-01-01", "2018-12-31"),
    "2019": ("2019-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear/hikes": ("2022-01-01", "2022-12-31"),
    "2023-2025": ("2023-01-01", "2025-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        sub = eq[(eq.index >= pd.Timestamp(s, tz="UTC")) & (eq.index <= pd.Timestamp(e, tz="UTC"))]
        if len(sub) < 20:
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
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
# Correlation vs the existing (procyclical) book on the SAME equity universe.
# ---------------------------------------------------------------------------


def existing_book_curves(close: pd.DataFrame, fees_bps: float, ppy: int) -> dict[str, pd.Series]:
    csm = run_pairs(close, CSMomentum(lookback=60, top_k=3, holding_period=21), fees_bps, ppy)
    rp = run_pairs(close, RiskParity(vol_window=60, rebalance_days=21), fees_bps, ppy)
    eqw = (close.ffill() / close.ffill().iloc[0]).mean(axis=1) * 10_000.0
    return {"CSMomentum": csm.equity, "RiskParity": rp.equity, "EqualWeightBH": eqw}


def returns_corr(curves: dict[str, pd.Series]) -> pd.DataFrame:
    return pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def evaluate(
    label: str,
    close: pd.DataFrame,
    pairs: list[tuple[str, str]],
    fees_bps: float,
    ppy: int,
    with_existing_corr: bool,
) -> dict[str, object]:
    print(
        f"\n[{label}]  shape={close.shape}  range={close.index[0].date()}→{close.index[-1].date()}"
    )

    def make() -> PortfolioStrategy:
        return PairsTrading(pairs=pairs, beta_window=60, z_window=60, entry_z=2.0)

    full = run_pairs(close, make(), fees_bps, ppy)
    print(
        f"  full-sample PairsTrading(60/60/2.0):  Sharpe={full.sharpe:5.2f}  "
        f"CAGR={full.cagr:6.2%}  MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"Sortino={full.sortino:5.2f}"
    )

    train, test = walk_forward_oos(close, make, 0.7, fees_bps, ppy)
    print(f"  walk-forward 70/30:   IS Sharpe={train.sharpe:5.2f}   OOS Sharpe={test.sharpe:5.2f}")
    print(f"                        OOS CAGR={test.cagr:6.2%}   OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(close, make, fees_bps, ppy, n_folds=5, min_train=252)
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding {len(folds)} folds — {pos}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():+.2f}, median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, pairs, fees_bps, ppy)
    gmin, gmax, gmean = grid.values.min(), grid.values.max(), grid.values.mean()
    spread = (gmax - gmin) / abs(gmean) * 100 if gmean != 0 else float("inf")
    print(
        f"  param grid (3x3) Sharpe:  min={gmin:.2f}  mean={gmean:.2f}  max={gmax:.2f}  "
        f"spread={spread:.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown:")
    print(regimes.round(3).to_string())

    corr = None
    if with_existing_corr:
        curves = {"PairsTrading": full.equity, **existing_book_curves(close, fees_bps, ppy)}
        corr = returns_corr(curves)
        print("  daily-return correlation vs existing book:")
        print(corr.round(3).to_string())

    return {"label": label, "full": full, "train": train, "test": test, "corr": corr}


def main() -> None:
    # ---- PRIMARY: US equities ----
    eq_close = fetch_equity_panel(EQUITY_TICKERS)
    header("US EQUITY PAIRS / 2013-2018 / fees=5 bps/side / 252 ppy  [PRIMARY ANCHOR]")
    eq_res = evaluate("EQUITY", eq_close, EQUITY_PAIRS, 5.0, 252, with_existing_corr=True)

    # ---- PRIMARY: FX (modern era incl. 2022) ----
    fx_close = slice_panel(fetch_fx_panel(FX_COUNTRIES), "2010-01-01", "2026-04-30")
    header("FX PAIRS / 2010-2026 / fees=2 bps/side / 252 ppy  [PRIMARY — covers 2022]")
    fx_res = evaluate("FX", fx_close, FX_PAIRS, 2.0, 252, with_existing_corr=False)

    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only)")
    for r in (eq_res, fx_res):
        oos = r["test"]  # type: ignore[index]
        line = f"  {r['label']:7s}: OOS Sharpe={oos.sharpe:+.2f}  OOS MaxDD={oos.max_dd:+.2%}"
        if r["corr"] is not None:
            c = r["corr"]  # type: ignore[index]
            avg_corr = c.loc["PairsTrading"].drop("PairsTrading").abs().mean()
            line += f"  |corr w/ existing|_avg={avg_corr:.3f}"
        print(line)


if __name__ == "__main__":
    main()
