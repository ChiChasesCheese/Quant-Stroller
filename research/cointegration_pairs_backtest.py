"""Market-neutral backtest harness for EngleGrangerPairs.

This script lives under ``research/`` rather than ``src/quant/backtest/``
because the existing engines (VBT, BT, PortfolioEngine) are all long-only,
and pairs trading is fundamentally a long-short construct. The math here is
deliberately conservative:

  - Spread PnL is computed leg-by-leg on **simple returns** of each leg,
    weighted by ``+1`` (or ``+b``) for the long leg and ``-1`` (or ``-b``)
    for the short leg. This is the canonical "dollar-neutral pairs trade":
    we put $1 long leg1 against $b short leg2.
  - Costs are charged on each rebalance of each leg independently
    (``cost_bps`` per leg per direction change).
  - Returns are gross of funding. FX cross-pairs do incur an interest-rate
    carry, which over a sample where one leg has structurally higher rates
    (e.g. AUD-NZD with persistently higher AUD cash rates in the 2010s)
    can absorb 1-3 % per year. We disclose this in the research note.

The harness is otherwise standard:
  - Train/test split at 70/30 of the in-sample window.
  - 5-fold expanding walk-forward over the entire history.
  - Default-parameter grid (5 x 4 = 20 cells) for stability scan.
  - Regime breakdown by calendar buckets.
  - Equity-return correlation matrix vs trend_following, sma_crossover and
    buy_and_hold benchmarks on the same pair.

Run:
    uv run python research/cointegration_pairs_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quant.backtest.metrics import compute_metrics
from quant.strategy.cointegration_pairs import EngleGrangerPairs
from research.data_loader import fetch_fx, slice_window

# --------------------------- pair construction ---------------------------

PAIRS: list[tuple[str, str]] = [
    ("EUR", "GBP"),
    ("AUD", "NZD"),
    ("CAD", "NOK"),  # both oil-linked -- robustness pair
]

START = "2010-01-01"  # 16 years -- EUR series begins 1999 so all pairs aligned
END = "2026-04-30"


def build_pair_bars(leg1: str, leg2: str) -> pd.DataFrame:
    """Inner-join two FX series on date, return the augmented bars frame."""
    a = fetch_fx(leg1).rename(columns={"close": "close_a"})[["ts", "close_a"]]
    b = fetch_fx(leg2).rename(columns={"close": "close_b"})[["ts", "close_b"]]
    df = a.merge(b, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    df = slice_window(df, START, END)
    # Standard bars layout for the strategy: 'close' = leg1, 'close_y' = leg2.
    df["open"] = df["close_a"]
    df["high"] = df["close_a"]
    df["low"] = df["close_a"]
    df["close"] = df["close_a"]
    df["close_y"] = df["close_b"]
    df["volume"] = 0.0
    return df[["ts", "open", "high", "low", "close", "volume", "close_y"]]


# --------------------------- pnl computation -----------------------------

FX_COST_BPS = 2.0  # per leg per trade (so a round-trip of one leg = 4 bps)


@dataclass
class PairBacktestResult:
    equity: pd.Series
    returns: pd.Series
    position: pd.Series  # +1 long-spread / -1 short-spread / 0 flat
    z: pd.Series
    beta: pd.Series
    trades: int


def run_pair_backtest(
    bars: pd.DataFrame,
    strat: EngleGrangerPairs,
    cost_bps: float = FX_COST_BPS,
    init_cash: float = 100_000.0,
) -> PairBacktestResult:
    """Dollar-neutral long-short backtest.

    Position semantics:
      state[t] = +1 -> at end of t we hold +$N leg1 / -b*$N leg2
      state[t] = -1 -> at end of t we hold -$N leg1 / +b*$N leg2
      state[t] =  0 -> all cash

    PnL of bar t = state[t-1] * (r1[t] - b[t-1] * r2[t]) where r* = close
    pct change. (state and b both shift(1) -- we trade at close of t-1.)
    Costs are charged on (i) the change in state and (ii) the change in b
    while the state stays the same (b-rebalance).
    """
    sig = strat.signals(bars)
    df = strat.compute_spread(bars)
    beta = df["beta"].fillna(0.0)
    z = df["z"]

    # Reconstruct state from entries/exits.
    state = (
        sig.long_entries.astype(int).cumsum()
        - sig.long_exits.astype(int).cumsum()
        - sig.short_entries.astype(int).cumsum()
        + sig.short_exits.astype(int).cumsum()
    )
    # Each entry adds +/-1, each exit cancels. Should always be in {-1,0,+1}.
    state = state.clip(-1, 1)

    close1 = bars["close"].astype(float).reset_index(drop=True)
    close2 = bars["close_y"].astype(float).reset_index(drop=True)
    r1 = close1.pct_change().fillna(0.0)
    r2 = close2.pct_change().fillna(0.0)

    # Lagged decision vars (decided at close of t-1, applied to t's return).
    state_lag = state.shift(1).fillna(0.0)
    beta_lag = beta.shift(1).fillna(0.0)

    spread_return = state_lag * (r1 - beta_lag * r2)

    # ---- transaction costs (per leg, per change in nominal position) ----
    # Position notionals at end of bar t (per $1 of equity):
    #   leg1_pos[t] = state[t]
    #   leg2_pos[t] = -state[t] * beta[t]
    leg1_pos = state.astype(float)
    leg2_pos = -state.astype(float) * beta
    leg1_turn = leg1_pos.diff().abs().fillna(leg1_pos.abs())
    leg2_turn = leg2_pos.diff().abs().fillna(leg2_pos.abs())
    bps = cost_bps / 1e4
    cost = (leg1_turn + leg2_turn) * bps

    # Net per-bar return on the dollar-neutral notional. The portfolio is
    # at most ($N + b*$N) ~ 2$N of gross exposure for $N of dedicated
    # equity, but the *capital at risk* is the equity, so we report
    # equity-curve returns net of cost.
    bar_return = spread_return - cost
    equity = init_cash * (1.0 + bar_return).cumprod()

    trades = int(((state != 0) & (state.shift(1, fill_value=0) == 0)).sum())

    return PairBacktestResult(
        equity=equity, returns=bar_return, position=state, z=z, beta=beta, trades=trades
    )


# --------------------------- benchmarks ----------------------------------


def buy_and_hold_leg1(bars: pd.DataFrame, init_cash: float = 100_000.0) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    return init_cash * (close / close.iloc[0])


def sma_crossover_leg1(
    bars: pd.DataFrame,
    fast: int = 20,
    slow: int = 50,
    cost_bps: float = FX_COST_BPS,
    init_cash: float = 100_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    fast_ma = close.rolling(fast).mean()
    slow_ma = close.rolling(slow).mean()
    state = (fast_ma > slow_ma).astype(int).shift(1).fillna(0)
    r = close.pct_change().fillna(0.0)
    turn = state.diff().abs().fillna(state.abs())
    bps = cost_bps / 1e4
    ret = state * r - turn * bps
    return init_cash * (1.0 + ret).cumprod()


def donchian_leg1(
    bars: pd.DataFrame,
    entry: int = 20,
    exit_: int = 10,
    cost_bps: float = FX_COST_BPS,
    init_cash: float = 100_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    hi = close.rolling(entry).max().shift(1)
    lo = close.rolling(exit_).min().shift(1)
    entries = close > hi
    exits = close < lo
    state = pd.Series(np.nan, index=close.index, dtype=float)
    state[exits.fillna(False)] = 0.0
    state[entries.fillna(False)] = 1.0
    state = state.ffill().fillna(0.0)
    state_lag = state.shift(1).fillna(0.0)
    r = close.pct_change().fillna(0.0)
    turn = state.diff().abs().fillna(state.abs())
    bps = cost_bps / 1e4
    ret = state_lag * r - turn * bps
    return init_cash * (1.0 + ret).cumprod()


# --------------------------- walk-forward --------------------------------


def expanding_walk_forward(
    bars: pd.DataFrame,
    strat: EngleGrangerPairs,
    n_folds: int = 5,
    min_train_frac: float = 0.4,
) -> pd.DataFrame:
    """Expanding-window OOS Sharpe by fold.

    No re-fitting of strategy parameters between folds -- we are walking
    the strategy through time, not tuning it. Sharpe is computed on the
    OOS *segment* of each fold only.
    """
    n = len(bars)
    train_n = int(n * min_train_frac)
    if train_n < strat.hedge_window + strat.z_window + 5:
        raise ValueError(f"min_train_frac too small for hedge_window={strat.hedge_window}")
    remainder = n - train_n
    fold_size = remainder // n_folds
    rows = []
    for k in range(n_folds):
        oos_start = train_n + k * fold_size
        oos_end = train_n + (k + 1) * fold_size if k < n_folds - 1 else n
        bars_fold = bars.iloc[:oos_end].reset_index(drop=True)
        result = run_pair_backtest(bars_fold, strat)
        oos_eq = result.equity.iloc[oos_start:oos_end]
        m = compute_metrics(oos_eq, periods_per_year=252)
        rows.append(
            {
                "fold": k + 1,
                "oos_start": str(bars["ts"].iloc[oos_start].date()),
                "oos_end": str(bars["ts"].iloc[oos_end - 1].date()),
                "sharpe": round(m.sharpe, 3),
                "cagr": round(m.cagr, 4),
                "max_dd": round(m.max_drawdown, 4),
                "trades": int(result.trades),
            }
        )
    return pd.DataFrame(rows)


# --------------------------- regime breakdown ----------------------------

REGIMES = {
    "2016-Brexit/Trump": ("2016-01-01", "2017-12-31"),
    "2018-tightening": ("2018-01-01", "2019-12-31"),
    "2020-COVID": ("2020-01-01", "2021-12-31"),
    "2022-bear/hike": ("2022-01-01", "2022-12-31"),
    "2023-disinflation": ("2023-01-01", "2024-12-31"),
    "2025-2026": ("2025-01-01", "2026-12-31"),
}


def regime_table(bars: pd.DataFrame, result: PairBacktestResult) -> pd.DataFrame:
    eq = result.equity.copy()
    eq.index = bars["ts"]
    rows = []
    for name, (start, end) in REGIMES.items():
        sub = eq.loc[
            (eq.index >= pd.Timestamp(start, tz="UTC")) & (eq.index <= pd.Timestamp(end, tz="UTC"))
        ]
        if len(sub) < 20:
            continue
        m = compute_metrics(sub, periods_per_year=252)
        rows.append(
            {
                "regime": name,
                "n_bars": len(sub),
                "sharpe": round(m.sharpe, 3),
                "total_return": round(m.total_return, 4),
                "max_dd": round(m.max_drawdown, 4),
            }
        )
    return pd.DataFrame(rows)


# --------------------------- param stability ----------------------------


def param_grid_sharpe(
    bars: pd.DataFrame,
    hedge_grid: list[int],
    z_grid: list[int],
    entry_z: float = 2.0,
    exit_z: float = 0.5,
) -> pd.DataFrame:
    rows = []
    for h in hedge_grid:
        for z in z_grid:
            strat = EngleGrangerPairs(
                hedge_window=h,
                z_window=z,
                entry_z=entry_z,
                exit_z=exit_z,
                stop_z=4.0,
                max_hold=30,
            )
            res = run_pair_backtest(bars, strat)
            m = compute_metrics(res.equity, periods_per_year=252)
            rows.append({"hedge": h, "z_win": z, "sharpe": round(m.sharpe, 3)})
    df = pd.DataFrame(rows).pivot(index="hedge", columns="z_win", values="sharpe")
    return df


# --------------------------- correlation matrix --------------------------


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({name: eq.pct_change().fillna(0.0) for name, eq in curves.items()})
    return rets.corr()


# ----------------------------- main routine ------------------------------


def evaluate_pair(leg1: str, leg2: str) -> dict[str, object]:
    print(f"\n========== {leg1} / {leg2} ==========")
    bars = build_pair_bars(leg1, leg2)
    print(f"  bars: {len(bars)}  range: {bars.ts.min().date()} -> {bars.ts.max().date()}")

    # Default-parameter full-sample backtest.
    strat = EngleGrangerPairs(
        hedge_window=252, z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=30
    )
    full = run_pair_backtest(bars, strat)
    m_full = compute_metrics(full.equity, periods_per_year=252)
    print(
        f"  FULL  : Sharpe={m_full.sharpe:.3f}  CAGR={m_full.cagr:.3%}  "
        f"MaxDD={m_full.max_drawdown:.3%}  trades={full.trades}"
    )

    # 70/30 train/test (no in-sample tuning; just OOS report).
    cut = int(len(bars) * 0.7)
    oos = run_pair_backtest(bars.iloc[:].reset_index(drop=True), strat)
    eq_oos = oos.equity.iloc[cut:]
    m_oos = compute_metrics(eq_oos, periods_per_year=252)
    print(
        f"  OOS70 : Sharpe={m_oos.sharpe:.3f}  CAGR={m_oos.cagr:.3%}  "
        f"MaxDD={m_oos.max_drawdown:.3%}"
    )

    print("  --- 5-fold expanding walk-forward ---")
    wf = expanding_walk_forward(bars, strat, n_folds=5)
    print(wf.to_string(index=False))

    print("  --- regime breakdown ---")
    rb = regime_table(bars, full)
    print(rb.to_string(index=False))

    print("  --- parameter stability (Sharpe) ---")
    grid = param_grid_sharpe(bars, hedge_grid=[126, 189, 252, 378, 504], z_grid=[30, 45, 60, 90])
    print(grid.round(3).to_string())

    print("  --- correlation vs benchmarks ---")
    bh = buy_and_hold_leg1(bars)
    smc = sma_crossover_leg1(bars)
    don = donchian_leg1(bars)
    cm = correlation_matrix(
        {"EGPairs": full.equity, "BuyHold": bh, "SmaCrossover": smc, "Donchian": don}
    )
    print(cm.round(3).to_string())

    return {
        "pair": f"{leg1}/{leg2}",
        "n_bars": len(bars),
        "full_sharpe": m_full.sharpe,
        "full_cagr": m_full.cagr,
        "full_max_dd": m_full.max_drawdown,
        "oos70_sharpe": m_oos.sharpe,
        "oos70_cagr": m_oos.cagr,
        "oos70_max_dd": m_oos.max_drawdown,
        "trades": full.trades,
        "wf": wf,
        "regimes": rb,
        "grid": grid,
        "corr": cm,
    }


def portfolio_of_pairs(results: list[dict[str, object]]) -> None:
    """Equal-weight portfolio of the per-pair equity curves.

    Pairs are constructed on independent currency pairs; their PnL streams
    are mechanically near-uncorrelated. Equal-weighting them is the cheapest
    portfolio construction and is what a fund would actually run if it
    deployed this signal across multiple currency baskets.
    """
    # Re-run each pair to get the aligned equity curve.
    eqs: dict[str, pd.Series] = {}
    rets: dict[str, pd.Series] = {}
    for r in results:
        pair = str(r["pair"])
        leg1, leg2 = pair.split("/")
        bars = build_pair_bars(leg1, leg2)
        strat = EngleGrangerPairs(
            hedge_window=252,
            z_window=60,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            max_hold=30,
        )
        res = run_pair_backtest(bars, strat)
        s = res.equity.copy()
        s.index = bars["ts"]
        eqs[pair] = s
        rets[pair] = s.pct_change().fillna(0.0)

    print("\n========== INTER-PAIR CORRELATION ==========")
    rdf = pd.DataFrame(rets)
    print(rdf.corr().round(3).to_string())

    # Build aligned daily-return panel -- outer-join on dates so each pair
    # contributes only when its bars exist.
    panel = pd.concat(rets.values(), axis=1, keys=rets.keys()).fillna(0.0)
    eqw_ret = panel.mean(axis=1)
    eqw_eq = (1.0 + eqw_ret).cumprod() * 100_000.0

    print("\n========== EQUAL-WEIGHT PORTFOLIO (3 pairs) ==========")
    m_full = compute_metrics(eqw_eq, periods_per_year=252)
    print(
        f"  FULL  : Sharpe={m_full.sharpe:.3f}  CAGR={m_full.cagr:.3%}  "
        f"MaxDD={m_full.max_drawdown:.3%}"
    )
    cut = int(len(eqw_eq) * 0.7)
    m_oos = compute_metrics(eqw_eq.iloc[cut:], periods_per_year=252)
    print(
        f"  OOS70 : Sharpe={m_oos.sharpe:.3f}  CAGR={m_oos.cagr:.3%}  "
        f"MaxDD={m_oos.max_drawdown:.3%}"
    )

    # Regime breakdown on the portfolio.
    print("\n  --- portfolio regime breakdown ---")
    rows = []
    for name, (start, end) in REGIMES.items():
        sub = eqw_eq.loc[
            (eqw_eq.index >= pd.Timestamp(start, tz="UTC"))
            & (eqw_eq.index <= pd.Timestamp(end, tz="UTC"))
        ]
        if len(sub) < 20:
            continue
        m = compute_metrics(sub, periods_per_year=252)
        rows.append(
            {
                "regime": name,
                "n_bars": len(sub),
                "sharpe": round(m.sharpe, 3),
                "total_return": round(m.total_return, 4),
                "max_dd": round(m.max_drawdown, 4),
            }
        )
    print(pd.DataFrame(rows).to_string(index=False))

    # Correlation vs benchmarks built on the EUR/GBP path (most liquid pair).
    bars_eg = build_pair_bars("EUR", "GBP")
    bh = buy_and_hold_leg1(bars_eg).copy()
    bh.index = bars_eg["ts"]
    smc = sma_crossover_leg1(bars_eg).copy()
    smc.index = bars_eg["ts"]
    don = donchian_leg1(bars_eg).copy()
    don.index = bars_eg["ts"]
    cm = correlation_matrix(
        {"EGPortfolio": eqw_eq, "BuyHold_EUR": bh, "Sma_EUR": smc, "Donchian_EUR": don}
    )
    print("\n  --- portfolio correlation vs EUR/USD benchmarks ---")
    print(cm.round(3).to_string())


def main() -> None:
    results = []
    for leg1, leg2 in PAIRS:
        try:
            results.append(evaluate_pair(leg1, leg2))
        except Exception as e:  # research script: surface and continue
            print(f"[error] {leg1}/{leg2}: {e}")

    print("\n========== PER-PAIR SUMMARY ==========")
    summary = pd.DataFrame(
        [
            {
                "pair": r["pair"],
                "trades": r["trades"],
                "full_sharpe": round(float(r["full_sharpe"]), 3),
                "oos_sharpe": round(float(r["oos70_sharpe"]), 3),
                "oos_cagr": round(float(r["oos70_cagr"]), 4),
                "oos_dd": round(float(r["oos70_max_dd"]), 4),
            }
            for r in results
        ]
    )
    print(summary.to_string(index=False))

    if len(results) >= 2:
        portfolio_of_pairs(results)


if __name__ == "__main__":
    main()
