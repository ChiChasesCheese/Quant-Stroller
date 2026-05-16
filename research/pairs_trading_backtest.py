"""Validation harness for PairsTrading: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies on the *same*
underlying.

The repo's portfolio engine is long-only, so this script implements a
dollar-neutral close-to-close PnL harness directly. The strategy class is
the source of truth for the *signal*; this script is the source of truth
for *PnL accounting*.

Acceptance criteria reminder (per task spec — at least one must hold on a
traditional-market pair):

  1. OOS Sharpe >= 1.0 and MaxDD <= 30 %, with parameter stability.
  2. Daily-return correlation with existing strategies on the same underlying
     < 0.4 — a hedge-fund diversification justification.
  3. Strong regime sub-period performance with a clean economic story.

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

from data_loader import (
    fetch_coin,
    fetch_equity_lean,
    fetch_fx,
    join_pair,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Dollar-neutral pair backtester.
#
# Convention:
#   close: wide (ts x 2) close panel. Index is DatetimeIndex (UTC).
#   weights: same shape, signed; row sum should be 0 (dollar-neutral).
#   fees_bps: per-leg, applied on |turnover| of each leg separately.
#
# Causal execution: weight at t actually fills at t+1, so we shift weights
# by 1 before applying. PnL[t+1] = w[t] . r[t+1] where r is pct_change.
# ---------------------------------------------------------------------------


def pair_equity_curve(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Equity curve for a dollar-neutral two-leg pair given signed weights."""
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not close.columns.equals(weights.columns):
        raise ValueError("close and weights must have matching columns")

    weights_exec = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    pair_ret = (weights_exec * rets).sum(axis=1)
    # Per-leg turnover. A new bar's fee is the absolute weight change on each
    # leg separately, scaled by per-trade fee.
    turnover = weights_exec.diff().abs().sum(axis=1).fillna(0.0)
    fee = fees_bps / 1e4
    cost = turnover * fee
    net = pair_ret - cost
    eq = init_cash * (1.0 + net).cumprod()
    return eq


# ---------------------------------------------------------------------------
# Single-asset baselines, so we can compute correlations on the *same* market.
# We reuse the BBReversion harness from research/bb_reversion_backtest.py
# style: convert signals to an equity curve via causal weight shifting.
# ---------------------------------------------------------------------------


def single_asset_equity_from_strategy(
    bars: pd.DataFrame,
    strat_factory: Callable[[], object],
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Run a long-or-flat Strategy on a single-asset bars frame.

    Returns an equity-curve Series indexed by the bars' ts.
    """
    strat = strat_factory()
    sig = strat.signals(bars)  # type: ignore[attr-defined]
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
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
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


# ---------------------------------------------------------------------------
# Containers and runner.
# ---------------------------------------------------------------------------


@dataclass
class PairOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    calmar: float
    turnover: float  # mean daily L1 turnover, in [0, 2]


def run_pair(
    close: pd.DataFrame,
    strat: PairsTrading,
    fees_bps: float,
    ppy: int,
) -> PairOut:
    w = strat.target_weights(close)
    eq = pair_equity_curve(close, w, fees_bps=fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    turn = float(w.shift(1).fillna(0.0).diff().abs().sum(axis=1).mean())
    return PairOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        calmar=m.calmar,
        turnover=turn,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
#
# Parameters are LOCKED to literature defaults (window=60, entry_z=2.0,
# exit_z=0.5, stop_z=4.0, max_hold=30). No in-sample tuning. The 70/30 cut
# and the expanding-window folds exist to stress-test regime stability,
# not to select hyper-parameters.
# ---------------------------------------------------------------------------


def make_default_strat() -> PairsTrading:
    return PairsTrading(window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=30)


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[PairOut, PairOut]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        run_pair(train, make_strat(), fees_bps, ppy),
        run_pair(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 30:
            continue
        r = run_pair(sub, make_strat(), fees_bps, ppy)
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
# Parameter robustness sweep.
# 4 windows x 3 entry_z levels = 12 cells. Stable if max-min within ~30 % of
# the default-centred value.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    win_grid = [30, 60, 90, 120]
    z_grid = [1.5, 2.0, 2.5]
    out = []
    for w_ in win_grid:
        row: dict[str, float] = {"window": float(w_)}
        for z in z_grid:
            strat = PairsTrading(window=w_, entry_z=z, exit_z=0.5, stop_z=4.0, max_hold=30)
            r = run_pair(close, strat, fees_bps, ppy)
            row[f"entry_{z}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("window")


# ---------------------------------------------------------------------------
# Regime breakdown. The chosen periods cover the QuantConnect equity sample
# (1998-01 -> 2021-03): dot-com (2000-2002), recovery (2003-07), GFC (2008-09),
# QE bull (2010-15), Trump rally (2016-19), COVID (2020-21).
# For FX and crypto, the same periods are reused -- VIX-style "macro tape"
# regimes are universal enough for a first cut.
# ---------------------------------------------------------------------------

REGIMES = {
    "2000-02 dot-com bust": ("2000-01-01", "2002-12-31"),
    "2003-07 recovery": ("2003-01-01", "2007-12-31"),
    "2008-09 GFC": ("2008-01-01", "2009-12-31"),
    "2010-15 QE bull": ("2010-01-01", "2015-12-31"),
    "2016-19 Trump rally": ("2016-01-01", "2019-12-31"),
    "2020-21 COVID & rebound": ("2020-01-01", "2021-12-31"),
    # For datasets that extend past 2021 (FX, crypto), keep the next windows
    # so the same table is reusable across markets.
    "2022 inflation bear": ("2022-01-01", "2022-12-31"),
    "2023-26 recovery": ("2023-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        idx = eq.index
        if idx.tz is None:
            idx = idx.tz_localize("UTC")
        sub = eq[(idx >= ss) & (idx <= ee)]
        if len(sub) < 20:
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "n": len(sub),
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation vs baseline strategies on the same market.
# A pair (A, B) doesn't have a single "underlying" return — we benchmark
# against single-asset strategies on leg A, since A is by convention the
# "primary" asset (e.g. SPY in SPY/QQQ).
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets_df = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets_df.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def _bars_from_series(s: pd.Series, ts_col: pd.DatetimeIndex) -> pd.DataFrame:
    """Wrap a single-asset close series as a OHLC bars frame (for single-asset
    strategies that need bars with [ts, open, high, low, close, volume])."""
    return pd.DataFrame(
        {
            "ts": ts_col,
            "open": s.values,
            "high": s.values,
            "low": s.values,
            "close": s.values,
            "volume": 0.0,
        }
    ).reset_index(drop=True)


def evaluate_pair(
    label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    a_col = close.columns[0]
    print(
        f"\n[{label}]  n={len(close)}  "
        f"range={close.index[0].date()}->{close.index[-1].date()}  "
        f"fees={fees_bps:.0f} bps/leg  ppy={ppy}"
    )

    full = run_pair(close, make_default_strat(), fees_bps, ppy)
    print(
        f"  full-sample default(60/2.0/0.5/4.0/h30):  "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}  "
        f"turn/day={full.turnover:.3f}"
    )

    train, test = walk_forward_oos(
        close, make_default_strat, train_frac=0.7, fees_bps=fees_bps, ppy=ppy
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+5.2f}, "
        f"OOS Sharpe={test.sharpe:+5.2f}, OOS CAGR={test.cagr:+6.2%}, "
        f"OOS MaxDD={test.max_dd:+6.2%}"
    )

    folds = expanding_walk_forward(close, make_default_strat, fees_bps=fees_bps, ppy=ppy, n_folds=5)
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x3):  min={g_min:+5.2f}  mean={g_mean:+5.2f}  "
        f"max={g_max:+5.2f}  spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # Correlation vs single-asset baselines on leg A.
    ts = full.equity.index
    a_bars = _bars_from_series(close[a_col].astype(float), ts)
    sma = single_asset_equity_from_strategy(
        a_bars, lambda: SmaCrossover(fast=20, slow=50), fees_bps=fees_bps
    )
    bb = single_asset_equity_from_strategy(
        a_bars,
        lambda: BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps=fees_bps,
    )
    bh = close[a_col]
    bh_eq = bh / bh.iloc[0] * 10_000.0
    # Re-index everything to the same axis as full.equity.
    a_idx = full.equity.index
    sma.index = a_idx
    bb.index = a_idx
    bh_eq.index = a_idx

    corr = returns_corr_matrix(
        {
            "Pairs": full.equity,
            f"SmaCrossover[{a_col}]": sma,
            f"BBReversion[{a_col}]": bb,
            f"BuyHold[{a_col}]": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # ----------------------------- Equity pairs ----------------------------
    # QuantConnect Lean covers 1998-2021. Choose three economically-motivated
    # ETF pairs.
    spy = fetch_equity_lean("SPY")
    qqq = fetch_equity_lean("QQQ")
    iwm = fetch_equity_lean("IWM")
    aapl = fetch_equity_lean("AAPL")

    spy_qqq = slice_window(spy, "1999-03-15", "2021-03-31")
    spy_qqq = join_pair(spy_qqq, slice_window(qqq, "1999-03-15", "2021-03-31"), "SPY", "QQQ")
    spy_iwm = join_pair(
        slice_window(spy, "2000-06-01", "2021-03-31"),
        slice_window(iwm, "2000-06-01", "2021-03-31"),
        "SPY",
        "IWM",
    )
    qqq_iwm = join_pair(
        slice_window(qqq, "2000-06-01", "2021-03-31"),
        slice_window(iwm, "2000-06-01", "2021-03-31"),
        "QQQ",
        "IWM",
    )
    aapl_qqq = join_pair(
        slice_window(aapl, "1999-03-15", "2021-03-31"),
        slice_window(qqq, "1999-03-15", "2021-03-31"),
        "AAPL",
        "QQQ",
    )

    header("EQUITY  SPY vs QQQ  (large-cap broad vs tech)  1999-2021")
    spy_qqq_res = evaluate_pair("SPY_QQQ", spy_qqq, fees_bps=5.0, ppy=252)

    header("EQUITY  SPY vs IWM  (large vs small)  2000-2021")
    spy_iwm_res = evaluate_pair("SPY_IWM", spy_iwm, fees_bps=5.0, ppy=252)

    header("EQUITY  QQQ vs IWM  (tech vs small)  2000-2021")
    qqq_iwm_res = evaluate_pair("QQQ_IWM", qqq_iwm, fees_bps=5.0, ppy=252)

    header("EQUITY  AAPL vs QQQ  (single name vs its sector)  1999-2021")
    aapl_qqq_res = evaluate_pair("AAPL_QQQ", aapl_qqq, fees_bps=5.0, ppy=252)

    # --------------------------------- FX ---------------------------------
    eur = fetch_fx("EURUSD")
    gbp = fetch_fx("GBPUSD")
    eur_gbp = join_pair(
        slice_window(eur, "2000-01-01", "2026-04-30"),
        slice_window(gbp, "2000-01-01", "2026-04-30"),
        "EURUSD",
        "GBPUSD",
    )
    header("FX  EURUSD vs GBPUSD  (two USD-anchored majors)  2000-2026")
    fx_res = evaluate_pair("EUR_GBP", eur_gbp, fees_bps=2.0, ppy=252)

    # -------------------------- Crypto (cross-check only) ------------------
    btc = fetch_coin("btc")
    eth = fetch_coin("eth")
    btc_eth = join_pair(
        slice_window(btc, "2018-01-01", "2026-04-30"),
        slice_window(eth, "2018-01-01", "2026-04-30"),
        "BTC",
        "ETH",
    )
    header("CRYPTO  BTC vs ETH  (cross-validation only — acceptance not driven by this)")
    btc_eth_res = evaluate_pair("BTC_ETH", btc_eth, fees_bps=10.0, ppy=365)

    # -----------------------------------------------------------------------
    # Aggregate scoring vs the task's acceptance criteria. Traditional-market
    # results are the anchor; crypto is reported but does not gate accept.
    # -----------------------------------------------------------------------
    header("ACCEPTANCE SCORING (TRADITIONAL MARKETS ARE THE ANCHOR)")
    for r in (spy_qqq_res, spy_iwm_res, qqq_iwm_res, aapl_qqq_res, fx_res):
        corr_df = r["corr"]  # type: ignore[index]
        # Avg |corr| of Pairs against non-buy-hold baselines on leg A.
        baseline_cols = [c for c in corr_df.columns if c.startswith(("Sma", "BB"))]
        avg_corr = corr_df.loc["Pairs", baseline_cols].abs().mean()  # type: ignore[index]
        bh_col = next(c for c in corr_df.columns if c.startswith("BuyHold"))
        bh_corr = corr_df.loc["Pairs", bh_col]  # type: ignore[index]
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:8s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ Sma+BB|_avg={avg_corr:.2f}  "
            f"|corr w/ BuyHold|={abs(bh_corr):.2f}"
        )

    header("CRYPTO CROSS-CHECK")
    r = btc_eth_res
    corr_df = r["corr"]  # type: ignore[index]
    baseline_cols = [c for c in corr_df.columns if c.startswith(("Sma", "BB"))]
    avg_corr = corr_df.loc["Pairs", baseline_cols].abs().mean()  # type: ignore[index]
    print(
        f"  {r['label']:8s}: OOS Sharpe={r['test'].sharpe:+.2f}  "  # type: ignore[attr-defined]
        f"OOS MaxDD={r['test'].max_dd:+.2%}  "  # type: ignore[attr-defined]
        f"|corr w/ Sma+BB|_avg={avg_corr:.2f}"
    )


if __name__ == "__main__":
    main()
