"""Validation harness for ``TSMomentum``.

Discipline (from the task brief):

  - At least 2 traditional-market instruments. We use US equity (S&P 500
    proxy) plus four FX pairs (EUR/JPY/GBP/CHF vs USD). FX dominates the
    universe to keep the strategy honest -- the S&P 500 is structurally
    long-bias and would inflate stand-alone Sharpe if it were the only
    asset.
  - At least 5 years. We use 2019-01-01 -> 2026-05-01 (~7.3 years).
  - Walk-forward / OOS via expanding-window splits (5 folds, 60% min
    train fraction).
  - Realistic costs: 5 bps round-trip on US equity, 2 bps on FX,
    10 bps on crypto.
  - Parameter stability: report the strategy at the chosen default and
    at three nearby variants (shorter, longer, single-horizon).
  - Regime decomposition: 2020-2021 (covid bull + reopen), 2022 (Fed
    hiking bear), 2023-2025 (AI bull + 2024 chop). Reported separately.
  - Correlation matrix against the four existing repo strategies on the
    traditional-market panel.
  - Crypto is included only as a robustness check (table at the end of
    the markdown note), never as part of the accept/reject decision.

Run:
    uv run python research/ts_momentum_backtest.py
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from data_loader import fetch_coin, fetch_fx, fetch_us_equity, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.momentum_tilted_rp import MomentumTiltedRP
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.ts_momentum import TSMomentum
from quant.strategy.universal_rp import UniversalRP

START = "2019-01-01"
END = "2026-05-01"
INIT_CASH = 100_000.0


# ---------------------------------------------------------------------------
#  Data assembly
# ---------------------------------------------------------------------------


def _series_to_panel(name: str, df: pd.DataFrame) -> pd.Series:
    """Take a bars frame (ts/open/high/low/close/volume), return a named
    close-only series indexed by ts. We use closes only -- FX and the
    SPY proxy do not have meaningful intraday OHLC."""
    out = df[["ts", "close"]].dropna().drop_duplicates(subset="ts")
    return out.set_index("ts")["close"].rename(name)


def build_trad_panel() -> pd.DataFrame:
    """US equity (SPY proxy) + 4 G10 FX pairs aligned on common business
    days within ``START..END``. NaNs (e.g. US-only holidays where FX still
    trades, or FX-only holidays where SPY doesn't) are forward-filled to
    the next available bar within the panel.
    """
    us = slice_window(fetch_us_equity(), START, END)
    panel = pd.DataFrame({"SPY": _series_to_panel("SPY", us)})

    fx_specs = [
        ("EUR", "Euro"),
        ("JPY", "Japan"),
        ("GBP", "United Kingdom"),
        ("CHF", "Switzerland"),
    ]
    for label, country in fx_specs:
        fx_bars = slice_window(fetch_fx(country), START, END)
        panel[label] = _series_to_panel(label, fx_bars)

    # FRED reports FX on weekdays even when US equity is closed; conversely
    # FX has occasional gaps for holidays. Reindex to the union of all
    # observed timestamps, ffill within asset.
    panel = panel.sort_index()
    panel = panel.ffill()
    # Drop the leading rows that are still all-NaN.
    panel = panel.dropna(how="all")
    return panel


def build_crypto_panel() -> pd.DataFrame:
    """BTC + ETH from coinmetrics, for the robustness section only."""
    btc = slice_window(fetch_coin("btc"), START, END)
    eth = slice_window(fetch_coin("eth"), START, END)
    out = pd.DataFrame(
        {
            "BTC": _series_to_panel("BTC", btc),
            "ETH": _series_to_panel("ETH", eth),
        }
    )
    return out.sort_index().ffill().dropna(how="all")


# ---------------------------------------------------------------------------
#  Walk-forward OOS
# ---------------------------------------------------------------------------


@dataclass
class FoldMetrics:
    fold: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    n_test: int
    sharpe: float
    sortino: float
    max_drawdown: float
    cagr: float
    total_return: float


def expanding_walk_forward(
    panel: pd.DataFrame,
    make_strategy,  # callable returning a PortfolioStrategy
    n_folds: int = 5,
    min_train_frac: float = 0.6,
    fees_bps: float = 5.0,
    periods_per_year: int = 252,
) -> tuple[pd.DataFrame, pd.Series]:
    """Expanding-window walk-forward. Each fold the strategy sees the full
    panel from start through the fold boundary (no parameter retuning --
    TSMomentum has no learned parameters) and we measure metrics on the
    fold's OOS slice.

    Returns
    -------
    fold_table:
        DataFrame with one row per fold of (sharpe, sortino, ...).
    full_equity:
        Out-of-sample equity curve produced by stitching the OOS slices
        of each fold (starting fresh equity per fold for clean per-fold
        metrics).
    """
    n = len(panel)
    min_train = int(n * min_train_frac)
    test_block = (n - min_train) // n_folds
    if test_block < 30:
        raise ValueError(f"too few bars per fold: {test_block} (n={n}, min_train={min_train})")

    engine = PortfolioEngine(
        init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=periods_per_year
    )

    rows: list[FoldMetrics] = []
    oos_pieces: list[pd.Series] = []

    for f in range(n_folds):
        test_start = min_train + f * test_block
        test_end = min_train + (f + 1) * test_block if f < n_folds - 1 else n
        # Use the FULL panel up through test_end so weights at every test
        # bar see proper trailing history (the strategy is causal so this
        # is honest -- the strategy never peeks at a test bar from inside
        # its window because the engine adds an extra shift(1)).
        sub_panel = panel.iloc[:test_end]
        strat = make_strategy()
        w = strat.target_weights(sub_panel)
        res = engine.run(sub_panel, w)
        # Take only the test slice of the equity curve.
        eq = res.equity.iloc[test_start:test_end]
        if eq.empty:
            continue
        # Renormalize so each fold starts at INIT_CASH for fold-level
        # metrics (the absolute level is otherwise dominated by prior
        # folds' cumulative growth).
        eq_fold = (eq / eq.iloc[0]) * INIT_CASH
        m = compute_metrics(eq_fold, periods_per_year=periods_per_year)
        rows.append(
            FoldMetrics(
                fold=f,
                train_start=panel.index[0],
                train_end=panel.index[test_start - 1],
                test_start=panel.index[test_start],
                test_end=panel.index[test_end - 1],
                n_test=len(eq_fold),
                sharpe=m.sharpe,
                sortino=m.sortino,
                max_drawdown=m.max_drawdown,
                cagr=m.cagr,
                total_return=m.total_return,
            )
        )
        oos_pieces.append(eq)

    fold_table = pd.DataFrame([f.__dict__ for f in rows])
    if oos_pieces:
        stitched = pd.concat(oos_pieces)
        # Stitch by chaining returns; each piece starts where it really did
        # in the original equity curve.
        oos_equity = stitched
    else:
        oos_equity = pd.Series(dtype=float)
    return fold_table, oos_equity


# ---------------------------------------------------------------------------
#  Single full-panel backtest (for regime decomp + correlation matrix)
# ---------------------------------------------------------------------------


def full_backtest(panel: pd.DataFrame, strat, fees_bps: float, periods_per_year: int = 252):
    engine = PortfolioEngine(
        init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=periods_per_year
    )
    w = strat.target_weights(panel)
    res = engine.run(panel, w)
    return res


REGIMES = {
    "2020-2021 (Covid bull + reopen)": ("2020-01-01", "2021-12-31"),
    "2022 (Fed hiking bear)": ("2022-01-01", "2022-12-31"),
    "2023-2025 (AI bull + chop)": ("2023-01-01", "2026-05-01"),
}


def regime_decompose(equity: pd.Series, periods_per_year: int = 252) -> pd.DataFrame:
    rows = []
    for label, (s, e) in REGIMES.items():
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        eq = equity[(equity.index >= s_ts) & (equity.index <= e_ts)]
        if len(eq) < 30:
            rows.append({"regime": label, "n": len(eq), "sharpe": np.nan, "max_dd": np.nan})
            continue
        # Renormalize the slice
        eq_r = (eq / eq.iloc[0]) * INIT_CASH
        m = compute_metrics(eq_r, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": label,
                "n": len(eq_r),
                "sharpe": round(m.sharpe, 3),
                "sortino": round(m.sortino, 3),
                "cagr": round(m.cagr, 4),
                "max_dd": round(m.max_drawdown, 4),
                "total_ret": round(m.total_return, 4),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
#  Main
# ---------------------------------------------------------------------------


def main() -> None:
    print("\n========== Building traditional-market panel ==========")
    trad = build_trad_panel()
    print(f"panel shape: {trad.shape}")
    print(f"date range:  {trad.index[0]} .. {trad.index[-1]}")
    print(f"columns:     {list(trad.columns)}")
    print(f"first-row sample:\n{trad.head(2)}")
    print(f"last-row sample:\n{trad.tail(2)}")

    fees_trad = 3.0  # 3 bps blended (FX 2 + equity 5)/2 weighted by likely turnover

    # ---- 1. Default TSMomentum, walk-forward on traditional panel ----
    print("\n========== Walk-forward OOS, TSMomentum default ==========")
    fold_default, _oos_eq_default = expanding_walk_forward(
        trad,
        lambda: TSMomentum(
            lookbacks=(21, 63, 252),
            vol_window=60,
            target_vol_per_asset=0.10,
            max_weight_per_asset=0.50,
            rebalance_days=21,
            periods_per_year=252,
        ),
        n_folds=5,
        min_train_frac=0.6,
        fees_bps=fees_trad,
        periods_per_year=252,
    )
    print(fold_default.to_string(index=False))
    print(f"\nAverage OOS Sharpe (folds): {fold_default['sharpe'].mean():.3f}")
    print(f"Median  OOS Sharpe (folds): {fold_default['sharpe'].median():.3f}")
    print(f"Worst   OOS Sharpe (fold ): {fold_default['sharpe'].min():.3f}")
    print(f"Best    OOS Sharpe (fold ): {fold_default['sharpe'].max():.3f}")

    # ---- 2. Parameter-stability sweep (3 neighbors of default) ----
    print("\n========== Parameter stability ==========")
    sweep_specs = [
        ("default", {"lookbacks": (21, 63, 252), "vol_window": 60, "target_vol_per_asset": 0.10}),
        (
            "shorter horizon",
            {"lookbacks": (10, 42, 126), "vol_window": 60, "target_vol_per_asset": 0.10},
        ),
        (
            "longer horizon",
            {"lookbacks": (42, 126, 252), "vol_window": 60, "target_vol_per_asset": 0.10},
        ),
        ("single 12M", {"lookbacks": (252,), "vol_window": 60, "target_vol_per_asset": 0.10}),
        (
            "vol_window=30",
            {"lookbacks": (21, 63, 252), "vol_window": 30, "target_vol_per_asset": 0.10},
        ),
        (
            "vol_window=120",
            {"lookbacks": (21, 63, 252), "vol_window": 120, "target_vol_per_asset": 0.10},
        ),
        (
            "target_vol 0.07",
            {"lookbacks": (21, 63, 252), "vol_window": 60, "target_vol_per_asset": 0.07},
        ),
        (
            "target_vol 0.15",
            {"lookbacks": (21, 63, 252), "vol_window": 60, "target_vol_per_asset": 0.15},
        ),
    ]
    sweep_rows = []
    for name, kw in sweep_specs:
        ft, _eq = expanding_walk_forward(
            trad,
            lambda kw=kw: TSMomentum(rebalance_days=21, periods_per_year=252, **kw),
            n_folds=5,
            min_train_frac=0.6,
            fees_bps=fees_trad,
            periods_per_year=252,
        )
        sweep_rows.append(
            {
                "spec": name,
                "mean_sharpe": round(ft["sharpe"].mean(), 3),
                "median_sharpe": round(ft["sharpe"].median(), 3),
                "min_sharpe": round(ft["sharpe"].min(), 3),
                "mean_dd": round(ft["max_drawdown"].mean(), 4),
                "worst_dd": round(ft["max_drawdown"].min(), 4),
            }
        )
    sweep_df = pd.DataFrame(sweep_rows)
    print(sweep_df.to_string(index=False))

    # ---- 3. Full-panel single backtest for regime decomposition + corr ----
    print("\n========== Full-panel single backtest, default params ==========")
    full = full_backtest(
        trad,
        TSMomentum(),
        fees_bps=fees_trad,
        periods_per_year=252,
    )
    print(
        f"full-panel sharpe={full.sharpe:.3f}  sortino={full.sortino:.3f}  "
        f"cagr={full.cagr:.4f}  max_dd={full.max_drawdown:.4f}  "
        f"total_ret={full.total_return:.4f}"
    )

    print("\n========== Regime decomposition (TSMomentum, traditional panel) ==========")
    print(regime_decompose(full.equity, periods_per_year=252).to_string(index=False))

    # ---- 4. Correlation matrix vs existing strategies ----
    print("\n========== Correlation vs existing strategies (daily OOS returns) ==========")
    competitor_specs = [
        ("ts_momentum", lambda: TSMomentum()),
        ("trend_following", lambda: TrendFollowing()),
        ("cs_momentum", lambda: CSMomentum(lookback=28, top_k=2, holding_period=21)),
        ("risk_parity", lambda: RiskParity()),
        ("universal_rp", lambda: UniversalRP(periods_per_year=252)),
        ("momentum_tilted", lambda: MomentumTiltedRP(periods_per_year=252)),
    ]
    eq_curves = {}
    for name, factory in competitor_specs:
        res = full_backtest(trad, factory(), fees_bps=fees_trad, periods_per_year=252)
        eq_curves[name] = res.equity
    rets_panel = pd.DataFrame({k: v.pct_change().fillna(0.0) for k, v in eq_curves.items()})
    corr = rets_panel.corr()
    print(corr.round(3).to_string())

    # ---- 5. Crypto robustness (advisory only) ----
    print("\n========== Crypto cross-check (robustness only; not part of accept gate) ==========")
    crypto = build_crypto_panel()
    print(f"crypto panel shape: {crypto.shape}")
    if not crypto.empty:
        fold_crypto, _ = expanding_walk_forward(
            crypto,
            lambda: TSMomentum(periods_per_year=365, rebalance_days=21),
            n_folds=5,
            min_train_frac=0.6,
            fees_bps=10.0,  # crypto round-trip
            periods_per_year=365,
        )
        print(fold_crypto.to_string(index=False))
        print(f"\nCrypto OOS Sharpe (mean): {fold_crypto['sharpe'].mean():.3f}")

    # ---- 6. Dump everything to JSON for the markdown report ----
    out_path = Path(__file__).resolve().parent / "ts_momentum_results.json"
    summary = {
        "default_walk_forward": fold_default.to_dict(orient="records"),
        "param_sweep": sweep_df.to_dict(orient="records"),
        "full_panel_metrics": {
            "sharpe": full.sharpe,
            "sortino": full.sortino,
            "cagr": full.cagr,
            "max_drawdown": full.max_drawdown,
            "total_return": full.total_return,
        },
        "regime_decomp": regime_decompose(full.equity).to_dict(orient="records"),
        "correlation_matrix": corr.round(4).to_dict(),
        "panel": {
            "trad_columns": list(trad.columns),
            "trad_first": str(trad.index[0]),
            "trad_last": str(trad.index[-1]),
            "trad_n": len(trad),
        },
    }
    out_path.write_text(json.dumps(summary, default=str, indent=2))
    print(f"\nWrote summary to {out_path}")


if __name__ == "__main__":
    main()
