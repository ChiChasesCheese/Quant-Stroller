"""Validation harness for XSReversal: walk-forward OOS on G10 FX (primary
traditional market), parameter stability, regime breakdown, correlation
against existing strategies, and an optional crypto cross-check.

Acceptance criteria reminder (per task spec -- at least one must hold ON
a traditional-market panel; crypto is supplemental evidence only):

  1. >= 1 stock/forex symbol: OOS Sharpe >= 1.0 AND MaxDD <= 30% AND
     parameter stability (best vs neighbors within 30%).
  2. Equity-curve correlation with existing strategies < 0.4 on
     traditional markets (diversification value).
  3. Strong regime sub-period performance on traditional markets, with a
     clean economic story.

This script does *not* tune parameters on the test set. The headline numbers
are computed with the literature-anchored defaults (lookback=5, top_k=3,
holding_period=5, weighting='inverse_vol'). A parameter grid is run after
the headline to assess stability; we do not pick winners from the grid.

Usage:

    uv run python research/xs_reversal_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx_panel

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.xs_reversal import XSReversal

# ---------------------------------------------------------------------------
# Lightweight close-shared portfolio backtester. We avoid vectorbt here so
# we can run thousands of (param x universe x window) cells without per-call
# overhead and so the harness is self-contained for offline reproduction.
# The math matches PortfolioEngine: weights at t are shifted by 1 (executed
# at t+1), fees applied on absolute weight changes.
# ---------------------------------------------------------------------------


@dataclass
class Result:
    equity: pd.Series
    returns: pd.Series
    sharpe: float
    sortino: float
    max_dd: float
    cagr: float
    total_return: float
    calmar: float


def backtest_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int = 252,
) -> Result:
    """Compute a cash-shared portfolio equity curve from a target-weights panel.

    Same convention as ``quant.backtest.portfolio_engine.PortfolioEngine``:
      - weights at t  -> executed at t+1 (shift(1) inside the harness)
      - fees on absolute weight change per asset per bar
      - per-asset returns computed via close.pct_change on ffilled prices
    """
    if not close.index.equals(weights.index):
        raise ValueError("close / weights index mismatch")
    if not list(close.columns) == list(weights.columns):
        raise ValueError("close / weights columns mismatch")
    close_f = close.ffill()
    rets = close_f.pct_change().fillna(0.0)
    w = weights.shift(1).fillna(0.0)
    pnl = (w * rets).sum(axis=1)
    # Turnover = L1 change in weights per bar.
    turnover = w.diff().abs().sum(axis=1).fillna(w.iloc[0].abs().sum())
    cost = turnover * (fees_bps / 1e4)
    net = pnl - cost
    equity = (1 + net).cumprod()
    metrics = compute_metrics(equity, periods_per_year=periods_per_year)
    return Result(
        equity=equity,
        returns=net,
        sharpe=metrics.sharpe,
        sortino=metrics.sortino,
        max_dd=metrics.max_drawdown,
        cagr=metrics.cagr,
        total_return=metrics.total_return,
        calmar=metrics.calmar,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. For a parameter-free strategy run, the train
# half is unused -- we still split for the report to display "in-sample"
# vs "out-of-sample" numbers separately and run an expanding 5-fold loop.
# ---------------------------------------------------------------------------


def train_test_split(close: pd.DataFrame, ratio: float = 0.7) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(close)
    cut = int(n * ratio)
    return close.iloc[:cut], close.iloc[cut:]


def expanding_walk_forward(
    close: pd.DataFrame,
    strategy_factory: callable,  # type: ignore[valid-type]
    n_folds: int = 5,
    min_train_frac: float = 0.4,
    fees_bps: float = 2.0,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Walk-forward: split the post-min-train tail into ``n_folds`` contiguous
    OOS windows. For each fold, instantiate the strategy (parameters fixed
    a priori), apply on close[: train_end + test], and slice the resulting
    weights/equity into the test window only."""
    n = len(close)
    train_end = int(n * min_train_frac)
    tail = n - train_end
    fold_size = tail // n_folds
    rows = []
    for k in range(n_folds):
        test_start = train_end + k * fold_size
        test_end = test_start + fold_size if k < n_folds - 1 else n
        # Run on close[: test_end] (expanding window) and pull the slice.
        sub = close.iloc[:test_end]
        strat = strategy_factory()
        w = strat.target_weights(sub)
        # Restrict to the test slice; the strategy's weights at t depend
        # only on close[:t+1] (causality verified by the unit test).
        sub_test_close = sub.iloc[test_start:test_end]
        sub_test_w = w.iloc[test_start:test_end]
        # Re-anchor equity at 1.0 within this fold.
        res = backtest_weights(
            sub_test_close, sub_test_w, fees_bps=fees_bps, periods_per_year=periods_per_year
        )
        rows.append(
            {
                "fold": k + 1,
                "start": str(close.index[test_start].date()),
                "end": str(close.index[test_end - 1].date()),
                "sharpe": res.sharpe,
                "cagr": res.cagr,
                "max_dd": res.max_dd,
                "calmar": res.calmar,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

DEFAULT_REGIMES = [
    ("2019", "2019-01-01", "2019-12-31"),
    ("2020-COVID", "2020-01-01", "2020-12-31"),
    ("2021-bull", "2021-01-01", "2021-12-31"),
    ("2022-bear", "2022-01-01", "2022-12-31"),
    ("2023-recovery", "2023-01-01", "2023-12-31"),
    ("2024-2025", "2024-01-01", "2025-12-31"),
    ("2026-YTD", "2026-01-01", "2026-12-31"),
]


def regime_metrics(equity: pd.Series, periods_per_year: int = 252) -> pd.DataFrame:
    rows = []
    eq = equity.dropna()
    for name, start, end in DEFAULT_REGIMES:
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        slc = eq[(eq.index >= s) & (eq.index <= e)]
        if len(slc) < 5:
            continue
        m = compute_metrics(slc / slc.iloc[0], periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": name,
                "n_bars": len(slc),
                "sharpe": round(m.sharpe, 2),
                "cagr": round(m.cagr, 3),
                "max_dd": round(m.max_drawdown, 3),
                "total_return": round(m.total_return, 3),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Per-symbol report (single-asset backtest by passing a 1-column panel).
# ---------------------------------------------------------------------------


def single_asset_report(
    strat_name: str,
    close_col: pd.Series,
    strategy_factory: callable,  # type: ignore[valid-type]
    fees_bps: float,
    periods_per_year: int,
) -> tuple[Result, pd.DataFrame, pd.DataFrame]:
    """Run XSReversal on a single-asset wrapped panel. Returns
    (full-sample Result, walk-forward folds, regime breakdown)."""
    close = close_col.to_frame()
    strat = strategy_factory()
    w = strat.target_weights(close)
    full = backtest_weights(close, w, fees_bps=fees_bps, periods_per_year=periods_per_year)
    folds = expanding_walk_forward(
        close, strategy_factory, n_folds=5, fees_bps=fees_bps, periods_per_year=periods_per_year
    )
    regimes = regime_metrics(full.equity, periods_per_year=periods_per_year)
    print(f"\n== {strat_name} full-sample ==")
    print(
        f"  sharpe={full.sharpe:+.2f}  cagr={full.cagr:+.3f}  "
        f"max_dd={full.max_dd:+.3f}  total_return={full.total_return:+.3f}"
    )
    print("  walk-forward (5-fold expanding):")
    print(folds.to_string(index=False))
    print("  regime breakdown:")
    print(regimes.to_string(index=False))
    return full, folds, regimes


# ---------------------------------------------------------------------------
# Parameter stability grid.
# ---------------------------------------------------------------------------


def param_grid_table(
    close: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
    lookbacks: tuple[int, ...] = (3, 5, 7, 10),
    holds: tuple[int, ...] = (1, 5, 10),
    top_ks: tuple[int, ...] = (2, 3, 4),
) -> pd.DataFrame:
    """Sharpe table across (lookback x holding_period x top_k). For
    parameter-stability reporting only -- we never pick the winner from
    this grid as our "headline" set."""
    rows = []
    for lb in lookbacks:
        for hp in holds:
            for k in top_ks:
                strat = XSReversal(
                    lookback=lb,
                    top_k=k,
                    holding_period=hp,
                    weighting="inverse_vol",
                    vol_window=20,
                    min_valid_history=30,
                )
                w = strat.target_weights(close)
                _, oos = train_test_split(close)
                _, w_oos = train_test_split(w)
                res = backtest_weights(
                    oos, w_oos, fees_bps=fees_bps, periods_per_year=periods_per_year
                )
                rows.append(
                    {
                        "lookback": lb,
                        "hold": hp,
                        "top_k": k,
                        "oos_sharpe": round(res.sharpe, 2),
                        "oos_cagr": round(res.cagr, 3),
                        "oos_max_dd": round(res.max_dd, 3),
                    }
                )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Existing-strategy correlation matrix.
# ---------------------------------------------------------------------------


def existing_strategy_equities(
    close_panel: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
) -> dict[str, pd.Series]:
    """Run a handful of existing portfolio strategies on the same panel and
    return their daily equity curves. Used for the correlation matrix that
    backs criterion 2 (diversification).

    We pick representatives that cover the existing-strategy landscape:
      - TrendFollowing   -- Donchian breakout, the canonical trend
      - CSMomentum       -- cross-sectional positive momentum
      - RiskParity       -- vol-weighted basket (no timing)
    Adding more covers the same axes; these three are enough to detect
    correlation against the procyclical bias of the repo.
    """
    out: dict[str, pd.Series] = {}
    strategies: dict[str, PortfolioStrategy] = {
        "trend_following": TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True),
        "cs_momentum": CSMomentum(lookback=28, top_k=3, holding_period=7),
        "risk_parity": RiskParity(vol_window=20),
    }
    for name, strat in strategies.items():
        w = strat.target_weights(close_panel)
        # Some strategies (TrendFollowing, CSMomentum) emit weights summing to 0
        # for many bars at the start; backtest_weights tolerates that.
        res = backtest_weights(close_panel, w, fees_bps=fees_bps, periods_per_year=periods_per_year)
        out[name] = res.equity
    return out


def correlation_matrix(equities: dict[str, pd.Series]) -> pd.DataFrame:
    """Daily-return Pearson correlation across strategies (forward-aligned)."""
    df = pd.DataFrame({k: v.pct_change() for k, v in equities.items()}).dropna()
    return df.corr().round(2)


# ---------------------------------------------------------------------------
# Main report.
# ---------------------------------------------------------------------------


def main() -> None:
    print("=" * 78)
    print("XSReversal validation -- primary market: G10 FX (USD-per-foreign).")
    print("=" * 78)

    # ------------------------------------------------------------------
    # 1. Load FX panel and slice to a comparable validation window.
    # ------------------------------------------------------------------
    fx = fetch_fx_panel()
    fx = fx[fx.index >= pd.Timestamp("2019-01-01", tz="UTC")]
    # Drop full-NaN rows (rare). FX closed days appear as NaN; ffill happens
    # inside the backtester.
    fx = fx.dropna(how="all")
    print(
        f"\nFX panel: {fx.shape[0]} bars x {fx.shape[1]} pairs "
        f"({fx.index.min().date()} -> {fx.index.max().date()})"
    )
    print(f"Columns: {list(fx.columns)}")

    def default_strat() -> XSReversal:
        # Literature anchors, not tuned:
        #   lookback=5 (~1 week, Lehmann 1990)
        #   top_k=3 (1/3 of a 9-pair basket, conservative)
        #   holding_period=5 (rebalance weekly to keep turnover sane)
        #   inverse_vol weighting (Frazzini-Pedersen style)
        return XSReversal(
            lookback=5,
            top_k=3,
            holding_period=5,
            weighting="inverse_vol",
            vol_window=20,
            min_valid_history=30,
        )

    # ------------------------------------------------------------------
    # 2. Full-sample + walk-forward + regime breakdown on the basket.
    # ------------------------------------------------------------------
    print("\n=========== FX basket: full-sample (2019-01 -> present) ===========")
    strat = default_strat()
    w_basket = strat.target_weights(fx)
    full = backtest_weights(fx, w_basket, fees_bps=2.0, periods_per_year=252)
    print(
        f"  sharpe={full.sharpe:+.2f}  cagr={full.cagr:+.3f}  "
        f"max_dd={full.max_dd:+.3f}  total_return={full.total_return:+.3f}  "
        f"calmar={full.calmar:+.2f}"
    )

    print("\n=========== FX basket: train / test split (70/30) ===========")
    train, test = train_test_split(fx, ratio=0.7)
    print(f"  train: {train.index.min().date()} -> {train.index.max().date()} ({len(train)} bars)")
    print(f"  test:  {test.index.min().date()} -> {test.index.max().date()}  ({len(test)} bars)")
    _, w_test = train_test_split(w_basket, ratio=0.7)
    res_test = backtest_weights(test, w_test, fees_bps=2.0, periods_per_year=252)
    print(
        f"  OOS sharpe={res_test.sharpe:+.2f}  cagr={res_test.cagr:+.3f}  "
        f"max_dd={res_test.max_dd:+.3f}  calmar={res_test.calmar:+.2f}"
    )

    print("\n=========== FX basket: 5-fold expanding walk-forward ===========")
    folds = expanding_walk_forward(fx, default_strat, n_folds=5, fees_bps=2.0, periods_per_year=252)
    print(folds.to_string(index=False))
    print(
        f"  median Sharpe across folds: {folds['sharpe'].median():+.2f}    "
        f"mean: {folds['sharpe'].mean():+.2f}    "
        f"#>0: {(folds['sharpe'] > 0).sum()}/{len(folds)}"
    )

    print("\n=========== FX basket: regime breakdown ===========")
    print(regime_metrics(full.equity, periods_per_year=252).to_string(index=False))

    # ------------------------------------------------------------------
    # 3. Parameter stability grid on FX (OOS half only, default 70/30).
    # ------------------------------------------------------------------
    print("\n=========== FX basket: parameter stability grid (OOS half) ===========")
    grid = param_grid_table(fx, fees_bps=2.0, periods_per_year=252)
    # Pretty-print the grid pivoted by (lookback x hold) at the default top_k=3.
    sub = grid[grid["top_k"] == 3].pivot(index="lookback", columns="hold", values="oos_sharpe")
    print("OOS Sharpe pivot (top_k=3):")
    print(sub)
    best_neighbor = grid["oos_sharpe"].max()
    default_row = grid[(grid["lookback"] == 5) & (grid["hold"] == 5) & (grid["top_k"] == 3)]
    default_sharpe = float(default_row["oos_sharpe"].iloc[0])
    print(f"\n  default (lookback=5, hold=5, top_k=3): OOS Sharpe = {default_sharpe:+.2f}")
    print(
        f"  grid max OOS Sharpe = {best_neighbor:+.2f}; gap = "
        f"{(best_neighbor - default_sharpe):+.2f}"
    )

    # ------------------------------------------------------------------
    # 4. Per-pair single-symbol diagnostic. The strategy is multi-asset
    # by design, but for criterion 1 (which talks about per-symbol Sharpe)
    # we report the basket-level result and also the contribution of
    # each pair to the basket PnL.
    # ------------------------------------------------------------------
    rets_panel = fx.ffill().pct_change().fillna(0.0)
    w_exec = w_basket.shift(1).fillna(0.0)
    pair_pnl = (w_exec * rets_panel).sum(axis=0).sort_values(ascending=False)
    print("\n=========== Per-pair PnL contribution (full-sample) ===========")
    for k, v in pair_pnl.items():
        print(f"  {k}: {v:+.4f}")

    # ------------------------------------------------------------------
    # 5. Correlation against existing strategies on the same FX panel.
    # ------------------------------------------------------------------
    print("\n=========== Correlation vs existing strategies (FX returns) ===========")
    existing = existing_strategy_equities(fx, fees_bps=2.0, periods_per_year=252)
    existing["xs_reversal"] = full.equity
    corr = correlation_matrix(existing)
    print(corr.to_string())

    # ------------------------------------------------------------------
    # 6. Crypto cross-check (SUPPLEMENTAL evidence only -- per task
    # discipline, crypto cannot decide accept/reject).
    # ------------------------------------------------------------------
    print("\n=========== Crypto cross-check (BTC + ETH; supplemental) ===========")
    try:
        btc = fetch_coin("btc")[["ts", "close"]].set_index("ts")["close"]
        eth = fetch_coin("eth")[["ts", "close"]].set_index("ts")["close"]
        crypto = pd.DataFrame({"BTC": btc, "ETH": eth})
        crypto = crypto[crypto.index >= pd.Timestamp("2019-01-01", tz="UTC")]
        crypto = crypto.dropna(how="all")
        # 2-pair basket: at top_k=1, we hold the single weaker recent coin.
        ck_strat = XSReversal(
            lookback=5,
            top_k=1,
            holding_period=5,
            weighting="equal",
            vol_window=20,
            min_valid_history=30,
        )
        w_c = ck_strat.target_weights(crypto)
        rc = backtest_weights(crypto, w_c, fees_bps=10.0, periods_per_year=365)
        print(
            f"  crypto basket sharpe={rc.sharpe:+.2f}  cagr={rc.cagr:+.3f}  "
            f"max_dd={rc.max_dd:+.3f}  calmar={rc.calmar:+.2f}"
        )
        print(regime_metrics(rc.equity, periods_per_year=365).to_string(index=False))
    except Exception as exc:
        print(f"  crypto cross-check skipped: {exc!r}")

    # ------------------------------------------------------------------
    # 7. Summary verdict
    # ------------------------------------------------------------------
    print("\n" + "=" * 78)
    print("SUMMARY (criteria checked on FX, the traditional-market anchor):")
    print("=" * 78)
    print(f"  full-sample Sharpe : {full.sharpe:+.2f}")
    print(f"  OOS (70/30) Sharpe : {res_test.sharpe:+.2f}")
    print(f"  walk-forward median: {folds['sharpe'].median():+.2f}")
    print(f"  max drawdown       : {full.max_dd:+.3f}")
    print(
        f"  max correl. vs existing strategies: "
        f"{corr.loc['xs_reversal'].drop('xs_reversal').abs().max():.2f}"
    )


if __name__ == "__main__":
    main()
