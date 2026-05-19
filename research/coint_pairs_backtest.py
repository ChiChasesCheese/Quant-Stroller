"""Validation harness for CointegrationPairs.

Acceptance criteria reminder (at least one must hold on traditional markets):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability across +-30% of best.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance (2020 COVID / 2022 hike) on a
     traditional-market instrument, with a clean economic story.

Run::

    uv run python research/coint_pairs_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, slice_window
from data_loader_tradfi import (
    fetch_equity,
    fetch_fx_daily,
    two_asset_close_panel,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.coint_pairs import CointegrationPairs
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.trend_following import TrendFollowing

# ---------------------------------------------------------------------------
# Lightweight close-to-close multi-asset backtester.
# Because vectorbt's PortfolioEngine is OK but allocates a lot per call, we
# implement the bare minimum for thousands of (param x pair x window) cells.
#
# Inputs:
#   close:   (T x K) close-price DataFrame
#   weights: (T x K) target-weight DataFrame, same index and columns
# Discipline:
#   - weights at bar t are shifted by 1 before being applied (causal exec)
#   - per-trade fee = fees_bps applied to L1 weight change (both buy and sell)
# Output:
#   equity series (pd.Series indexed by ts)
# ---------------------------------------------------------------------------


def portfolio_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Long-only, cash-shared, rebalance-on-weight-change backtester."""
    if close.shape != weights.shape:
        raise ValueError("close and weights must match shape")
    cls = close.ffill().to_numpy(dtype=float)
    w = weights.shift(1).fillna(0.0).to_numpy(dtype=float)
    rets = np.zeros_like(cls)
    rets[1:] = cls[1:] / cls[:-1] - 1.0
    # asset-level pnl per bar
    pnl = (w * rets).sum(axis=1)
    # turnover = L1 change in weights
    dw = np.zeros_like(w)
    dw[1:] = np.abs(w[1:] - w[:-1])
    cost = dw.sum(axis=1) * (fees_bps / 1e4)
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=close.index)


# ---------------------------------------------------------------------------
# Single-asset buy-and-hold helper (for correlation matrix / benchmarks).
# ---------------------------------------------------------------------------


def buy_and_hold(close: pd.Series, fees_bps: float = 0.0, init_cash: float = 10_000.0) -> pd.Series:
    cls = close.ffill().to_numpy(dtype=float)
    eq = init_cash * (cls / cls[0])
    if fees_bps > 0.0:
        eq[0] = init_cash * (1.0 - fees_bps / 1e4)
    return pd.Series(eq, index=close.index)


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    invested_frac: float
    n_trades: int


def run(
    panel: pd.DataFrame,
    strat: CointegrationPairs,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(panel)
    eq = portfolio_equity(panel, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    # State stats
    state = w.iloc[:, 0].to_numpy() - w.iloc[:, 1].to_numpy()
    invested = float((np.abs(state) > 0.5).mean())
    # n_trades = # of state changes (counting both entries and exits)
    n_trades = int((np.diff(state) != 0).sum())
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        invested_frac=invested,
        n_trades=n_trades,
    )


# ---------------------------------------------------------------------------
# Walk-forward / OOS scaffolding (identical contract to the BB harness)
# ---------------------------------------------------------------------------


def walk_forward_oos(
    panel: pd.DataFrame,
    make_strat: Callable[[], CointegrationPairs],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(panel)
    cut = int(n * train_frac)
    train = panel.iloc[:cut]
    test = panel.iloc[cut:]
    return run(train, make_strat(), fees_bps, ppy), run(test, make_strat(), fees_bps, ppy)


def expanding_walk_forward(
    panel: pd.DataFrame,
    make_strat: Callable[[], CointegrationPairs],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(panel)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = int(edges[i]), int(edges[i + 1])
        sub = panel.iloc[a:b]
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "invested": r.invested_frac,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Regime breakdown by hand-defined economic periods.
# ---------------------------------------------------------------------------

# Defined in UTC; left edge inclusive, right edge inclusive at the close of
# day. Periods chosen for the FX dataset (2012-12 → 2022-03):
FX_REGIMES = [
    ("2013-2014 stable USD", "2013-01-01", "2014-06-30"),
    ("2014-2015 USD surge", "2014-07-01", "2015-12-31"),
    ("2016-2018 risk-on", "2016-01-01", "2018-12-31"),
    ("2019 trade war", "2019-01-01", "2019-12-31"),
    ("2020 COVID + ZIRP", "2020-01-01", "2020-12-31"),
    ("2021 reflation", "2021-01-01", "2021-12-31"),
    ("2022 Fed hike start", "2022-01-01", "2022-03-04"),
]

# Periods for the equity dataset (2006-01 → 2017-12):
EQUITY_REGIMES = [
    ("2007-2009 GFC", "2007-01-01", "2009-06-30"),
    ("2009-2012 recovery", "2009-07-01", "2012-12-31"),
    ("2013-2015 QE bull", "2013-01-01", "2015-06-30"),
    ("2015-2016 correction", "2015-07-01", "2016-06-30"),
    ("2017 Goldilocks", "2017-01-01", "2017-12-29"),
]


def regime_breakdown(
    panel: pd.DataFrame,
    strat: CointegrationPairs,
    regimes: list[tuple[str, str, str]],
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    """Run the strategy on each named regime and report metrics per regime.

    Note: each regime is run *independently* (no carrying state across the
    boundary). The β regression and z-window restart inside each regime,
    which makes early-period bars in each regime warm-up. For sub-1-year
    regimes this is a real artefact; we still report them but flag short
    regimes in the markdown commentary.
    """
    rows = []
    for label, start, end in regimes:
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        sub = panel[(panel.index >= s) & (panel.index <= e)]
        if len(sub) < strat.min_history + 10:
            rows.append(
                {
                    "regime": label,
                    "start": start,
                    "end": end,
                    "n": len(sub),
                    "sharpe": float("nan"),
                    "cagr": float("nan"),
                    "max_dd": float("nan"),
                    "invested": float("nan"),
                    "note": "too short for warmup",
                }
            )
            continue
        r = run(sub, strat, fees_bps, ppy)
        rows.append(
            {
                "regime": label,
                "start": start,
                "end": end,
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "invested": r.invested_frac,
                "note": "",
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Parameter sensitivity grid.
# ---------------------------------------------------------------------------


def param_grid(
    panel: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    base: dict[str, Any],
) -> pd.DataFrame:
    """Run a small grid around ``base`` to check Sharpe stability.

    We perturb each of beta_window, z_window, entry_z one-at-a-time. A
    full 4D cartesian grid risks p-hacking, so we report only the
    one-axis-perturbation matrix — the standard hedge-fund "is my best
    point on a cliff?" diagnostic.
    """
    rows = []
    # base point
    s = CointegrationPairs(**base)
    r = run(panel, s, fees_bps, ppy)
    rows.append({**base, "sharpe": r.sharpe, "cagr": r.cagr, "max_dd": r.max_dd, "perturb": "base"})

    # ±50% on each axis
    perturbs = {
        "beta_window": [max(5, int(base["beta_window"] * 0.5)), int(base["beta_window"] * 1.5)],
        "z_window": [max(5, int(base["z_window"] * 0.5)), int(base["z_window"] * 1.5)],
        "entry_z": [base["entry_z"] * 0.7, base["entry_z"] * 1.3],
    }
    for axis, vals in perturbs.items():
        for v in vals:
            params = dict(base)
            params[axis] = v
            # keep exit_z < entry_z if we perturb entry_z down
            if axis == "entry_z" and params["exit_z"] >= params["entry_z"]:
                params["exit_z"] = params["entry_z"] * 0.3
            s = CointegrationPairs(**params)
            r = run(panel, s, fees_bps, ppy)
            rows.append(
                {
                    **params,
                    "sharpe": r.sharpe,
                    "cagr": r.cagr,
                    "max_dd": r.max_dd,
                    "perturb": f"{axis}={v}",
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Correlation matrix vs existing strategies.
#
# We compute equity curves for a few existing repo strategies on the *single*
# leg used by the pair, then compute pairwise correlation of daily returns
# with our strategy's equity curve on the same period.
# ---------------------------------------------------------------------------


def equity_for_single_asset_strategy(
    bars: pd.DataFrame,
    sig_fn: Callable[[pd.DataFrame], tuple[pd.Series, pd.Series]],
    fees_bps: float,
) -> pd.Series:
    """Tiny single-asset close-to-close backtester for benchmark strategies.

    sig_fn returns (long_entries, long_exits) booleans aligned with bars.
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    entries, exits = sig_fn(bars)
    entries = entries.reset_index(drop=True).astype(bool).to_numpy()
    exits = exits.reset_index(drop=True).astype(bool).to_numpy()
    n = len(close)
    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if entries[t]:
            cur = 1.0
        elif exits[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * (fees_bps / 1e4)
    net = pnl - cost
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def correlation_with_benchmarks(
    panel: pd.DataFrame,
    pair_strat_equity: pd.Series,
    leg_a_bars: pd.DataFrame,
    leg_b_bars: pd.DataFrame,
    fees_bps: float,
) -> pd.DataFrame:
    """Daily-return correlation between our pair-strategy equity and:

    - buy-and-hold of leg A, buy-and-hold of leg B
    - SMA crossover on each leg
    - TrendFollowing applied to each leg (1-asset panel)
    """

    def sma_sig(bars: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        sig = SmaCrossover(fast=20, slow=50).signals(bars)
        return sig.long_entries, sig.long_exits

    bench: dict[str, pd.Series] = {}
    bench["pair_strat"] = pair_strat_equity
    bench["bh_A"] = buy_and_hold(panel.iloc[:, 0])
    bench["bh_B"] = buy_and_hold(panel.iloc[:, 1])
    # Align bars-of-A and bars-of-B to the panel's index where possible
    a_aligned = leg_a_bars.set_index("ts").reindex(panel.index).ffill().reset_index()
    b_aligned = leg_b_bars.set_index("ts").reindex(panel.index).ffill().reset_index()
    bench["sma_A"] = equity_for_single_asset_strategy(a_aligned, sma_sig, fees_bps)
    bench["sma_B"] = equity_for_single_asset_strategy(b_aligned, sma_sig, fees_bps)
    # Trend following on 2-asset panel via PortfolioStrategy contract
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True)
    tf_w = tf.target_weights(panel)
    bench["tf_panel"] = portfolio_equity(panel, tf_w, fees_bps)
    # CS momentum on 2-asset panel
    cs = CSMomentum(lookback=28, top_k=1, holding_period=7, min_valid_history=30)
    cs_w = cs.target_weights(panel)
    bench["cs_panel"] = portfolio_equity(panel, cs_w, fees_bps)
    rets = pd.DataFrame({k: v.pct_change().fillna(0.0) for k, v in bench.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# End-to-end orchestration.
# ---------------------------------------------------------------------------


def _fmt(x: float) -> str:
    if pd.isna(x):
        return "n/a"
    return f"{x:+.3f}" if abs(x) < 10 else f"{x:+.1f}"


def summarize_panel(
    label: str,
    panel: pd.DataFrame,
    leg_a_bars: pd.DataFrame,
    leg_b_bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    regimes: list[tuple[str, str, str]] | None,
    base_params: dict[str, Any],
) -> dict[str, Any]:
    """Run the full evaluation pipeline for one pair and return a dict
    suitable for serialising into the research note."""
    print("=" * 70)
    print(f"PAIR: {label}  ({panel.index[0].date()} → {panel.index[-1].date()}, n={len(panel)})")
    print("=" * 70)

    # 1. Full-sample run with base params
    full = run(panel, CointegrationPairs(**base_params), fees_bps, ppy)
    print(
        f"Full sample base : Sharpe={_fmt(full.sharpe)}  CAGR={_fmt(full.cagr)}"
        f"  MaxDD={_fmt(full.max_dd)}  Invested={full.invested_frac:.0%}"
        f"  Trades={full.n_trades}"
    )

    # 2. 70/30 train/test
    tr, te = walk_forward_oos(panel, lambda: CointegrationPairs(**base_params), 0.7, fees_bps, ppy)
    print(
        f"70/30 IS         : Sharpe={_fmt(tr.sharpe)}  CAGR={_fmt(tr.cagr)}  MaxDD={_fmt(tr.max_dd)}"
    )
    print(
        f"70/30 OOS        : Sharpe={_fmt(te.sharpe)}  CAGR={_fmt(te.cagr)}  MaxDD={_fmt(te.max_dd)}"
    )

    # 3. Expanding walk-forward
    wf = expanding_walk_forward(
        panel,
        lambda: CointegrationPairs(**base_params),
        fees_bps,
        ppy,
        n_folds=5,
        min_train=300,
    )
    print("Expanding folds:")
    print(wf.to_string())

    # 4. Param sensitivity
    grid = param_grid(panel, fees_bps, ppy, base_params)
    print("Param sensitivity (one-axis perturbation):")
    print(grid.to_string(index=False))
    sharpe_base = float(grid.loc[grid["perturb"] == "base", "sharpe"].iloc[0])
    # Stability: best vs adjacent (anything that's not "base") ratio
    nonbase = grid[grid["perturb"] != "base"]["sharpe"]
    worst_drop = (
        float((sharpe_base - nonbase.min()) / abs(sharpe_base))
        if sharpe_base != 0
        else float("nan")
    )
    print(
        f"Sharpe stability : base={_fmt(sharpe_base)}  worst_neighbour={_fmt(float(nonbase.min()))}"
        f"  pct_drop_to_worst={worst_drop:+.1%}"
    )

    # 5. Regime breakdown
    rb_df = pd.DataFrame()
    if regimes is not None:
        rb_df = regime_breakdown(panel, CointegrationPairs(**base_params), regimes, fees_bps, ppy)
        print("Regime breakdown:")
        print(rb_df.to_string())

    # 6. Correlation matrix
    corr_df = correlation_with_benchmarks(panel, full.equity, leg_a_bars, leg_b_bars, fees_bps)
    print("Correlation matrix (daily returns):")
    print(corr_df.round(3).to_string())
    # Single-number: correlation of pair_strat with the best-correlated benchmark.
    other = corr_df.loc["pair_strat"].drop("pair_strat")
    max_abs_corr = float(other.abs().max())
    print(f"max |corr| to any existing strategy on this pair: {max_abs_corr:.3f}")

    return {
        "label": label,
        "n_bars": len(panel),
        "start": str(panel.index[0].date()),
        "end": str(panel.index[-1].date()),
        "full_sharpe": full.sharpe,
        "full_cagr": full.cagr,
        "full_dd": full.max_dd,
        "full_invested": full.invested_frac,
        "full_trades": full.n_trades,
        "is_sharpe": tr.sharpe,
        "oos_sharpe": te.sharpe,
        "oos_cagr": te.cagr,
        "oos_dd": te.max_dd,
        "walk_forward": wf,
        "param_grid": grid,
        "regime_breakdown": rb_df,
        "correlation_matrix": corr_df,
        "max_abs_corr": max_abs_corr,
        "sharpe_base": sharpe_base,
        "sharpe_worst": float(nonbase.min()),
        "sharpe_stability_drop": worst_drop,
        "full_equity": full.equity,
    }


def main() -> None:
    # --- Traditional-market pairs (PRIMARY evaluation). Three pairs.
    base_fx = {
        "beta_window": 60,
        "z_window": 60,
        "entry_z": 1.5,
        "exit_z": 0.5,
    }
    base_eq = {
        "beta_window": 60,
        "z_window": 60,
        "entry_z": 2.0,
        "exit_z": 0.5,
    }
    fx_fees = 2.0  # forex 2 bps round-trip per side
    eq_fees = 5.0  # US equity 5 bps per side
    cx_fees = 10.0  # crypto 10 bps per side
    fx_ppy = 252
    eq_ppy = 252
    cx_ppy = 365

    results = []

    # PAIR 1: EUR/USD <-> GBP/USD (FX majors). Both are inverse-USD pairs.
    eu = fetch_fx_daily("EURUSD")
    gu = fetch_fx_daily("GBPUSD")
    panel1 = two_asset_close_panel(eu, gu, "EURUSD", "GBPUSD")
    res1 = summarize_panel(
        "EURUSD vs GBPUSD (FX)", panel1, eu, gu, fx_fees, fx_ppy, FX_REGIMES, base_fx
    )
    results.append(res1)

    # PAIR 2: USD/CHF <-> USD/JPY (FX). Both USD-quoted (so inverse-of-inverse
    # signal versus pair 1) and both safe-haven plays.
    uc = fetch_fx_daily("USDCHF")
    uj = fetch_fx_daily("USDJPY")
    panel2 = two_asset_close_panel(uc, uj, "USDCHF", "USDJPY")
    res2 = summarize_panel(
        "USDCHF vs USDJPY (FX)", panel2, uc, uj, fx_fees, fx_ppy, FX_REGIMES, base_fx
    )
    results.append(res2)

    # PAIR 3: JPM <-> GS (US equity financials). Both XLF-heavy; should cointegrate
    # via the bank-stock factor.
    jpm = fetch_equity("JPM")
    gs = fetch_equity("GS")
    panel3 = two_asset_close_panel(jpm, gs, "JPM", "GS")
    res3 = summarize_panel(
        "JPM vs GS (equity)", panel3, jpm, gs, eq_fees, eq_ppy, EQUITY_REGIMES, base_eq
    )
    results.append(res3)

    # PAIR 4 (robustness, traditional market): AAPL <-> MSFT (US equity tech).
    aapl = fetch_equity("AAPL")
    msft = fetch_equity("MSFT")
    panel4 = two_asset_close_panel(aapl, msft, "AAPL", "MSFT")
    res4 = summarize_panel(
        "AAPL vs MSFT (equity)", panel4, aapl, msft, eq_fees, eq_ppy, EQUITY_REGIMES, base_eq
    )
    results.append(res4)

    # PAIR 5 (cross-validation, NOT in main acceptance table): BTC vs ETH crypto.
    try:
        btc = fetch_coin("BTC")
        eth = fetch_coin("ETH")
        # crypto loader returns bars with `ts` column; restrict to overlap
        btc_s = slice_window(btc, "2018-01-01", None)
        eth_s = slice_window(eth, "2018-01-01", None)
        panel5 = two_asset_close_panel(btc_s, eth_s, "BTC", "ETH")
        res5 = summarize_panel(
            "BTC vs ETH (crypto, supplementary)",
            panel5,
            btc_s,
            eth_s,
            cx_fees,
            cx_ppy,
            None,
            base_fx,
        )
        results.append(res5)
    except Exception as exc:  # pragma: no cover — crypto cache may be missing
        print(f"crypto cross-check skipped: {exc}")

    # ----- Master summary table -----
    print("\n" + "=" * 70)
    print("MASTER SUMMARY (traditional-market pairs are the acceptance anchor)")
    print("=" * 70)
    summary = pd.DataFrame(
        [
            {
                "pair": r["label"],
                "n": r["n_bars"],
                "OOS_Sharpe": r["oos_sharpe"],
                "OOS_CAGR": r["oos_cagr"],
                "OOS_MaxDD": r["oos_dd"],
                "Full_Sharpe": r["full_sharpe"],
                "Param_Stab_Drop": r["sharpe_stability_drop"],
                "Max|corr|_existing": r["max_abs_corr"],
            }
            for r in results
        ]
    )
    print(summary.to_string(index=False))

    # ----- Save serialised tables for the research note -----
    out_dir = Path(__file__).resolve().parent
    summary.to_csv(out_dir / "coint_pairs_summary.csv", index=False)
    for r in results:
        slug = r["label"].split(" (")[0].replace(" ", "_").replace("/", "")
        r["walk_forward"].to_csv(out_dir / f"coint_pairs_{slug}_wf.csv")
        r["param_grid"].to_csv(out_dir / f"coint_pairs_{slug}_grid.csv")
        r["regime_breakdown"].to_csv(out_dir / f"coint_pairs_{slug}_regimes.csv")
        r["correlation_matrix"].to_csv(out_dir / f"coint_pairs_{slug}_corr.csv")
        r["full_equity"].to_csv(out_dir / f"coint_pairs_{slug}_equity.csv")
    print(f"\nSaved CSVs under {out_dir}")


if __name__ == "__main__":
    main()
