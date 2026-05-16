"""Validation harness for CSReversal.

Runs the full validation matrix asked of every new strategy:
    * Headline OOS Sharpe / MaxDD on a 70/30 split
    * 5-fold expanding walk-forward
    * Parameter-stability grid
    * Regime breakdown (2020 COVID / 2021 bull / 2022 bear / 2023-2024 recovery)
    * Correlation matrix vs existing strategies (CSMomentum, BuyHold)

Traditional-market anchor (per task brief): 5 US tech stocks
(AAPL/MSFT/AMZN/NVDA/INTC), daily 2019-01-01 → 2024-11-29.

Optional crypto cross-check (BTC + ETH) is included at the bottom as
robustness evidence only — acceptance is driven by the US-stock results.

Run:
    uv run python research/cs_reversal_backtest.py
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.backtest.vbt_engine import VBTEngine  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.cs_momentum import CSMomentum  # noqa: E402
from quant.strategy.cs_reversal import CSReversal  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from research.data_loader import fetch_coin, fetch_fx, fetch_stock  # noqa: E402

US_TECH = ["AAPL", "MSFT", "AMZN", "NVDA", "INTC"]
FX_MAJORS = ["EURUSD", "GBPUSD", "AUDUSD"]
CRYPTO = ["btc", "eth"]
STOCK_FEES_BPS = 5.0
FX_FEES_BPS = 2.0
CRYPTO_FEES_BPS = 10.0
PERIODS_PER_YEAR_EQUITY = 252
PERIODS_PER_YEAR_CRYPTO = 365


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def load_stock_panel(
    tickers: list[str], start: str = "2019-01-01", end: str = "2024-11-29"
) -> pd.DataFrame:
    """Aligned close panel for the requested tickers on US trading days."""
    frames = {}
    for t in tickers:
        df = fetch_stock(t)
        s = df.set_index("ts")["close"].astype(float)
        frames[t] = s
    close = pd.DataFrame(frames)
    # Drop weekends / holidays carried over from the source by dropping
    # rows where every column is NaN. Keep partial rows (e.g. one stock
    # halted while others trade) — the strategy tolerates per-asset NaNs.
    close = close.dropna(how="all")
    s_idx = pd.Timestamp(start, tz="UTC")
    e_idx = pd.Timestamp(end, tz="UTC")
    close = close.loc[(close.index >= s_idx) & (close.index <= e_idx)]
    return close.sort_index()


def load_fx_panel(
    pairs: list[str], start: str = "2014-01-01", end: str = "2022-03-04"
) -> pd.DataFrame:
    frames = {}
    for p in pairs:
        df = fetch_fx(p)
        s = df.set_index("ts")["close"].astype(float)
        frames[p] = s
    close = pd.DataFrame(frames).dropna(how="all")
    s_idx = pd.Timestamp(start, tz="UTC")
    e_idx = pd.Timestamp(end, tz="UTC")
    close = close.loc[(close.index >= s_idx) & (close.index <= e_idx)]
    return close.sort_index()


def load_crypto_panel(start: str = "2019-01-01", end: str = "2024-11-29") -> pd.DataFrame:
    frames = {}
    for c in CRYPTO:
        df = fetch_coin(c)
        s = df.set_index("ts")["close"].astype(float)
        frames[c.upper()] = s
    close = pd.DataFrame(frames).dropna(how="all")
    s_idx = pd.Timestamp(start, tz="UTC")
    e_idx = pd.Timestamp(end, tz="UTC")
    close = close.loc[(close.index >= s_idx) & (close.index <= e_idx)]
    return close.sort_index()


# ---------------------------------------------------------------------------
# Backtest primitives
# ---------------------------------------------------------------------------


def run_portfolio(
    close: pd.DataFrame, weights: pd.DataFrame, fees_bps: float, periods_per_year: int
) -> pd.Series:
    """Wrap PortfolioEngine and return just the equity curve."""
    eng = PortfolioEngine(
        init_cash=100_000.0,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    res = eng.run(close, weights)
    return res.equity


def equity_buy_hold(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.Series:
    """Equal-weighted buy-and-hold of the panel via the same engine — gives
    us a comparable cost-aware benchmark with identical reporting."""
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=float)
    eligible = close.notna()
    # First bar: equal weight among assets that have a valid price.
    row0 = eligible.iloc[0].astype(float)
    if row0.sum() > 0:
        w.iloc[0] = row0 / row0.sum()
    # Then hold (no rebalance). Forward-fill below.
    w = w.where(w.sum(axis=1) > 0, np.nan).ffill().fillna(0.0)
    return run_portfolio(close, w, fees_bps, ppy)


def metrics_row(name: str, equity: pd.Series, ppy: int) -> dict[str, float]:
    res = compute_metrics(equity, periods_per_year=ppy)
    return {
        "name": name,
        "sharpe": res.sharpe,
        "sortino": res.sortino,
        "max_dd": res.max_drawdown,
        "cagr": res.cagr,
        "total_ret": res.total_return,
        "calmar": res.calmar,
    }


# ---------------------------------------------------------------------------
# Walk-forward
# ---------------------------------------------------------------------------


def expanding_walk_forward(
    close: pd.DataFrame,
    make_weights: Callable[[pd.DataFrame], pd.DataFrame],
    n_folds: int,
    min_train: int,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    """5-fold expanding OOS. For each fold, we apply ``make_weights`` on the
    *full panel up to the fold end*, then evaluate metrics on the OOS slice.

    Since CSReversal has no in-sample-fit parameters (only fixed
    literature defaults), the "expanding" part is really just a check
    that performance is stable across time, not an in-sample tune.
    """
    n = len(close)
    if min_train >= n:
        return pd.DataFrame()
    test_len = (n - min_train) // n_folds
    rows = []
    for fold in range(n_folds):
        train_end = min_train + fold * test_len
        test_end = train_end + test_len if fold < n_folds - 1 else n
        sub = close.iloc[:test_end]
        w = make_weights(sub)
        eq = run_portfolio(sub, w, fees_bps, ppy)
        # Restrict to the OOS slice.
        eq_oos = eq.iloc[train_end:test_end]
        if len(eq_oos) < 2 or eq_oos.iloc[0] <= 0:
            continue
        eq_oos = eq_oos / eq_oos.iloc[0] * 100_000.0
        row = metrics_row(f"fold_{fold + 1}", eq_oos, ppy)
        row["start"] = str(close.index[train_end].date())
        row["end"] = str(close.index[test_end - 1].date())
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Reporting blocks
# ---------------------------------------------------------------------------


def headline_table(close: pd.DataFrame, label: str, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Three columns of metrics: full-sample, in-sample (first 70%),
    out-of-sample (last 30%). The OOS column is what acceptance depends on.
    """
    strat = CSReversal()
    w = strat.target_weights(close)
    eq_full = run_portfolio(close, w, fees_bps, ppy)

    n = len(close)
    split = int(n * 0.7)
    eq_is = eq_full.iloc[:split]
    eq_oos = eq_full.iloc[split:]
    # Re-base OOS so its Sharpe is on its own returns, MaxDD on its own peak.
    if len(eq_oos) > 1 and eq_oos.iloc[0] > 0:
        eq_oos = eq_oos / eq_oos.iloc[0] * 100_000.0

    return pd.DataFrame(
        [
            {**metrics_row(f"{label}_full", eq_full, ppy), "split": "full"},
            {**metrics_row(f"{label}_is", eq_is, ppy), "split": "is"},
            {**metrics_row(f"{label}_oos", eq_oos, ppy), "split": "oos"},
        ]
    )


def param_grid(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Sharpe across {formation} x {holding_period} x {top_k}. Strategy is
    parameter-stable if the spread max - min is small relative to the
    optimum (the task's criterion-1 bar is 30%)."""
    rows = []
    for formation in (3, 5, 7, 10):
        for holding in (3, 5, 10):
            for k in (1, 2, 3):
                strat = CSReversal(
                    formation=formation, top_k=k, holding_period=holding, skip_recent=1
                )
                w = strat.target_weights(close)
                eq = run_portfolio(close, w, fees_bps, ppy)
                res = compute_metrics(eq, periods_per_year=ppy)
                rows.append(
                    {
                        "formation": formation,
                        "holding": holding,
                        "top_k": k,
                        "sharpe": res.sharpe,
                        "cagr": res.cagr,
                        "max_dd": res.max_drawdown,
                    }
                )
    return pd.DataFrame(rows)


def regime_breakdown(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Per-regime metrics. The 2022 bear-market slice and 2023-2024 recovery
    are the most informative — a contrarian strategy should not blow up
    in 2022 (when the trend filter keeps momentum strategies long into
    drawdowns) and should earn its keep in the choppy 2023-2024 stretch.
    """
    regimes = {
        "2019_calm": ("2019-01-01", "2019-12-31"),
        "2020_COVID": ("2020-01-01", "2020-12-31"),
        "2021_bull": ("2021-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023_2024_recovery": ("2023-01-01", "2024-12-31"),
    }
    strat = CSReversal()
    w = strat.target_weights(close)
    eq = run_portfolio(close, w, fees_bps, ppy)

    rows = []
    for name, (s, e) in regimes.items():
        sl = eq.loc[
            (eq.index >= pd.Timestamp(s, tz="UTC")) & (eq.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(sl) < 5:
            continue
        sl_norm = sl / sl.iloc[0] * 100_000.0
        rows.append({**metrics_row(name, sl_norm, ppy), "regime": name})
    return pd.DataFrame(rows)


def ablation_table(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Strip out one component at a time and report metrics. Useful to
    show that both layers (trend filter, vol target) contribute on
    independent OOS folds (criteria-1 supplementary evidence)."""
    variants = {
        "raw": CSReversal(use_basket_trend_filter=False, target_vol=0.0),
        "+trend": CSReversal(use_basket_trend_filter=True, target_vol=0.0),
        "+vol_target": CSReversal(use_basket_trend_filter=False, target_vol=0.20),
        "+both (default)": CSReversal(),
    }
    rows = []
    for name, strat in variants.items():
        w = strat.target_weights(close)
        eq = run_portfolio(close, w, fees_bps, ppy)
        # Same OOS slice as the headline table for comparability.
        n = len(eq)
        split = int(n * 0.7)
        eq_oos = eq.iloc[split:]
        if len(eq_oos) > 1 and eq_oos.iloc[0] > 0:
            eq_oos = eq_oos / eq_oos.iloc[0] * 100_000.0
        rows.append({**metrics_row(name, eq_oos, ppy), "variant": name})
    return pd.DataFrame(rows)


def correlation_matrix(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Daily-return correlation of CSReversal vs every existing strategy
    in the repo that we can apply to this universe.

    Diversification criterion: CSReversal must correlate < 0.4 with at
    least one existing strategy."""
    rev = CSReversal()
    mom = CSMomentum(lookback=28, top_k=2, holding_period=7)
    trend = TrendFollowing(entry_lookback=20, exit_lookback=10)

    w_rev = rev.target_weights(close)
    w_mom = mom.target_weights(close)
    w_trend = trend.target_weights(close)
    eq_rev = run_portfolio(close, w_rev, fees_bps, ppy)
    eq_mom = run_portfolio(close, w_mom, fees_bps, ppy)
    eq_trend = run_portfolio(close, w_trend, fees_bps, ppy)
    eq_bh = equity_buy_hold(close, fees_bps, ppy)

    # BBReversion is single-asset — apply it to each stock and average the
    # resulting equity curves. This is a fair "what does the repo's other
    # mean-reversion strategy do on this universe?" comparison.
    bb_curves = []
    for col in close.columns:
        s = close[col].dropna()
        if len(s) < 250:
            continue
        bars = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.values,
                "high": s.values,
                "low": s.values,
                "close": s.values,
                "volume": 0.0,
            }
        ).reset_index(drop=True)
        res = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(
            bars, BBReversion(), periods_per_year=ppy
        )
        bb_curves.append(res.equity.reindex(close.index).ffill())
    bb_avg = pd.concat(bb_curves, axis=1).mean(axis=1)

    rets = pd.DataFrame(
        {
            "CSReversal": eq_rev.pct_change(),
            "CSMomentum": eq_mom.pct_change(),
            "TrendFollowing": eq_trend.pct_change(),
            "BBReversion_avg": bb_avg.pct_change(),
            "BuyHold": eq_bh.pct_change(),
        }
    ).dropna()
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def fmt(df: pd.DataFrame) -> str:
    if df.empty:
        return "(empty)"
    return df.to_string(index=False, float_format=lambda v: f"{v: .4f}")


def main(include_crypto: bool = True) -> None:
    print("=" * 80)
    print("CSReversal validation — US tech stocks (2019-01-01 → 2024-11-29)")
    print("=" * 80)
    close = load_stock_panel(US_TECH)
    print(f"Loaded {close.shape[0]} bars x {close.shape[1]} assets ({list(close.columns)})")
    print(f"Sample close head:\n{close.head(2)}\n")
    print(f"Sample close tail:\n{close.tail(2)}\n")

    print("\n=== 1. Headline metrics (full / IS / OOS 70-30) ===")
    head = headline_table(close, "US_TECH", STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print(fmt(head))

    print("\n=== 2. Expanding walk-forward (5 folds, default params) ===")
    wf = expanding_walk_forward(
        close,
        lambda c: CSReversal().target_weights(c),
        n_folds=5,
        min_train=int(len(close) * 0.4),
        fees_bps=STOCK_FEES_BPS,
        ppy=PERIODS_PER_YEAR_EQUITY,
    )
    print(fmt(wf))

    print("\n=== 3. Parameter-stability grid (formation x holding x top_k) ===")
    grid = param_grid(close, STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    # Pivot table view to spot stability visually.
    pivot = grid.pivot_table(index=["formation", "top_k"], columns="holding", values="sharpe")
    print(pivot.to_string(float_format=lambda v: f"{v: .3f}"))
    best = grid.loc[grid["sharpe"].idxmax()]
    worst = grid.loc[grid["sharpe"].idxmin()]
    print(
        f"\nBest:  f={best.formation:.0f} h={best.holding:.0f} k={best.top_k:.0f}  "
        f"Sharpe={best.sharpe:.3f}  CAGR={best.cagr:.3f}  MaxDD={best.max_dd:.3f}"
    )
    print(
        f"Worst: f={worst.formation:.0f} h={worst.holding:.0f} k={worst.top_k:.0f}  "
        f"Sharpe={worst.sharpe:.3f}  CAGR={worst.cagr:.3f}  MaxDD={worst.max_dd:.3f}"
    )

    print("\n=== 4. Regime breakdown (default params) ===")
    reg = regime_breakdown(close, STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print(fmt(reg))

    print("\n=== 4b. Ablation (which layer earns its slot? — OOS metrics) ===")
    abl = ablation_table(close, STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print(fmt(abl))

    print("\n=== 5. Correlation vs existing strategies ===")
    corr = correlation_matrix(close, STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print(corr.to_string(float_format=lambda v: f"{v: .4f}"))

    print("\n=== 6. Buy-hold reference ===")
    bh = equity_buy_hold(close, STOCK_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    bh_m = metrics_row("US_TECH_buy_hold", bh, PERIODS_PER_YEAR_EQUITY)
    print(fmt(pd.DataFrame([bh_m])))

    # FX cross-section as a SECOND traditional market (per task brief: at
    # least 2 traditional-market assets, satisfied by 5 US stocks alone,
    # but FX adds genuine out-of-distribution evidence — different price
    # microstructure, different vol regime, different liquidity profile).
    print("\n" + "=" * 80)
    print("CSReversal — FX cross-section (EURUSD/GBPUSD/AUDUSD, 2014-2022)")
    print("=" * 80)
    fx_close = load_fx_panel(FX_MAJORS)
    print(
        f"Loaded {fx_close.shape[0]} bars x {fx_close.shape[1]} assets ({list(fx_close.columns)})"
    )
    # FX has tighter realized vol so the 200-day trend filter on the
    # equal-weighted basket is appropriate; we keep all other defaults.
    fx_head = headline_table(fx_close, "FX_MAJORS", FX_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print(fmt(fx_head))
    fx_regime = regime_breakdown(fx_close, FX_FEES_BPS, PERIODS_PER_YEAR_EQUITY)
    print("\nFX regime breakdown:")
    print(fmt(fx_regime))

    if include_crypto:
        print("\n" + "=" * 80)
        print("CSReversal — crypto cross-check (BTC + ETH, 2019-2024)")
        print("ROBUSTNESS EVIDENCE ONLY — acceptance is driven by US-stock results")
        print("=" * 80)
        try:
            cclose = load_crypto_panel()
            print(
                f"Loaded {cclose.shape[0]} bars x {cclose.shape[1]} assets ({list(cclose.columns)})"
            )
            chead = headline_table(cclose, "CRYPTO", CRYPTO_FEES_BPS, PERIODS_PER_YEAR_CRYPTO)
            print(fmt(chead))
        except Exception as exc:  # pragma: no cover — auxiliary
            print(f"Crypto cross-check skipped: {exc}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-crypto", action="store_true")
    args = ap.parse_args()
    main(include_crypto=not args.no_crypto)
