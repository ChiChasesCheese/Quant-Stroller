"""Validation harness for PairsTrading.

Acceptance criteria reminder (at least one must hold on a *traditional*
market pair — crypto is appendix-only this round):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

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

from data_loader import fetch_coin, fetch_us_stock, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import (
    PairsTrading,
    build_spread_bars,
    pair_equity_curve,
)
from quant.strategy.sma_crossover import SmaCrossover


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_pair(
    a: pd.DataFrame,
    b: pd.DataFrame,
    strat_factory: Callable[[], PairsTrading],
    beta_window: int,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    """Build spread bars, generate signals, compute pair equity, summarize."""
    spread, beta = build_spread_bars(a, b, beta_window=beta_window, use_log=True)
    strat = strat_factory()
    sig = strat.signals(spread)
    eq = pair_equity_curve(a, b, sig, beta, fees_bps=fees_bps, init_cash=10_000.0)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


def walk_forward_oos(
    a: pd.DataFrame,
    b: pd.DataFrame,
    strat_factory: Callable[[], PairsTrading],
    beta_window: int,
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    """Single 70/30 train/test split.

    No parameter tuning between halves — PairsTrading default knobs are
    literature-anchored (Gatev-Goetzmann-Rouwenhorst 2-sigma in / 0-sigma out, beta
    window ~ 60 trading days). The split exists to confirm the strategy is
    not regime-luck on one half.
    """
    a = a.reset_index(drop=True)
    b = b.reset_index(drop=True)
    merged_ts = pd.merge(a[["ts"]], b[["ts"]], on="ts", how="inner")["ts"]
    cut = int(len(merged_ts) * train_frac)
    if cut < 60 or cut > len(merged_ts) - 60:
        raise ValueError("not enough overlapping data for a 70/30 split")
    train_end = merged_ts.iloc[cut - 1]
    a_train = a[a["ts"] <= train_end].reset_index(drop=True)
    b_train = b[b["ts"] <= train_end].reset_index(drop=True)
    a_test = a[a["ts"] > train_end].reset_index(drop=True)
    b_test = b[b["ts"] > train_end].reset_index(drop=True)
    return (
        run_pair(a_train, b_train, strat_factory, beta_window, fees_bps, ppy),
        run_pair(a_test, b_test, strat_factory, beta_window, fees_bps, ppy),
    )


def expanding_walk_forward(
    a: pd.DataFrame,
    b: pd.DataFrame,
    strat_factory: Callable[[], PairsTrading],
    beta_window: int,
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward. Reports per-fold metrics on the
    *test* portion of each fold. Same fixed parameters across folds — a
    structurally robust strategy clears 0 in most folds without per-fold
    re-tuning."""
    merged_ts = pd.merge(a[["ts"]], b[["ts"]], on="ts", how="inner")["ts"]
    n = len(merged_ts)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} overlapping bars")
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        ai = int(edges[i])
        bi = int(edges[i + 1])
        ts_lo = merged_ts.iloc[ai]
        ts_hi = merged_ts.iloc[bi - 1]
        a_sub = a[(a["ts"] >= ts_lo) & (a["ts"] <= ts_hi)].reset_index(drop=True)
        b_sub = b[(b["ts"] >= ts_lo) & (b["ts"] <= ts_hi)].reset_index(drop=True)
        if len(a_sub) < 60 or len(b_sub) < 60:
            continue
        r = run_pair(a_sub, b_sub, strat_factory, beta_window, fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": ts_lo.date(),
                "end": ts_hi.date(),
                "n": int(min(len(a_sub), len(b_sub))),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


def param_grid_sharpe(
    a: pd.DataFrame,
    b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    beta_window: int = 60,
) -> pd.DataFrame:
    """Sweep (z_window x entry_z) around the literature centre."""
    z_grid = [30, 45, 60, 90]
    e_grid = [1.5, 2.0, 2.5, 3.0]
    rows = []
    for zw in z_grid:
        row: dict[str, float] = {"z_window": float(zw)}
        for ez in e_grid:
            strat = PairsTrading(z_window=zw, entry_z=ez, exit_z=0.5, stop_z=4.0, max_hold=30)
            r = run_pair(a, b, lambda s=strat: s, beta_window, fees_bps, ppy)
            row[f"entry_{ez:g}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("z_window")


REGIMES = {
    "2019 calm": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear / hiking": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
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
# Correlation against existing single-asset strategies. We run SmaCrossover
# and BBReversion on each leg of the pair, take their equity curves, and
# compute the correlation matrix of *daily returns*.
# ---------------------------------------------------------------------------


def equity_curve_single_asset(bars: pd.DataFrame, strat: object, fees_bps: float) -> pd.Series:
    """Long-only single-asset equity curve. Mirrors the helper used in the
    BBReversion research script so the two strategies' outputs are
    apples-to-apples comparable."""
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    sig = strat.signals(bars)  # type: ignore[attr-defined]
    le = sig.long_entries.reset_index(drop=True).astype(bool)
    lx = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turn = np.zeros(n)
    turn[0] = abs(weight[0])
    turn[1:] = np.abs(np.diff(weight))
    net = weight * rets - turn * fee
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    a: pd.DataFrame,
    b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    beta_window: int = 60,
) -> dict[str, object]:
    print(
        f"\n[{label}]  bars_A={len(a)}  bars_B={len(b)}  "
        f"range={a.ts.iloc[0].date()}->{a.ts.iloc[-1].date()}"
    )

    def make_strat() -> PairsTrading:
        return PairsTrading(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=30)

    full = run_pair(a, b, make_strat, beta_window, fees_bps, ppy)
    print(
        f"  full-sample  Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}  "
        f"Sortino={full.sortino:+5.2f}"
    )

    train, test = walk_forward_oos(
        a, b, make_strat, beta_window, train_frac=0.7, fees_bps=fees_bps, ppy=ppy
    )
    print(
        f"  walk-fwd 70/30  IS  Sharpe={train.sharpe:+5.2f}, CAGR={train.cagr:+6.2%}, "
        f"MaxDD={train.max_dd:+6.2%}"
    )
    print(
        f"                  OOS Sharpe={test.sharpe:+5.2f}, CAGR={test.cagr:+6.2%}, "
        f"MaxDD={test.max_dd:+6.2%}"
    )

    folds = expanding_walk_forward(
        a, b, make_strat, beta_window, fees_bps=fees_bps, ppy=ppy, n_folds=5, min_train=365
    )
    if len(folds):
        pos = int((folds["sharpe"] > 0).sum())
        print(
            f"  expanding walk-forward {len(folds)} folds — "
            f"{pos}/{len(folds)} positive Sharpe, "
            f"mean={folds['sharpe'].mean():+.2f}, median={folds['sharpe'].median():+.2f}"
        )
        print(folds.round(3).to_string())

    grid = param_grid_sharpe(a, b, fees_bps=fees_bps, ppy=ppy, beta_window=beta_window)
    g_min, g_max, g_mean = grid.values.min(), grid.values.max(), grid.values.mean()
    spread_pct = (g_max - g_min) / max(abs(g_mean), 1e-9) * 100
    print(
        f"  param-grid Sharpe (4x4 z_window x entry_z)  "
        f"min={g_min:+5.2f}  mean={g_mean:+5.2f}  max={g_max:+5.2f}  "
        f"range={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # ---- Correlation matrix: PairsTrading vs single-asset baselines on
    # ---- the same date index, returns space.
    sma_a = equity_curve_single_asset(a, SmaCrossover(fast=20, slow=50), fees_bps)
    bb_a = equity_curve_single_asset(
        a, BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10), fees_bps
    )
    bh_a = a.set_index("ts")["close"].astype(float)
    bh_a = bh_a / bh_a.iloc[0] * 10_000.0

    # Re-align everything onto a common ts index so .pct_change() is comparable.
    eq_pair = full.equity.copy()
    common_idx = eq_pair.index.intersection(sma_a.index)
    curves = {
        "PairsTrading": eq_pair.reindex(common_idx).ffill(),
        f"SmaCrossover[{label.split()[0]}_A]": sma_a.reindex(common_idx).ffill(),
        f"BBReversion[{label.split()[0]}_A]": bb_a.reindex(common_idx).ffill(),
        f"BuyHold[{label.split()[0]}_A]": bh_a.reindex(common_idx).ffill(),
    }
    corr = returns_corr_matrix(curves)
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
    # -------------------------------------------------------------------
    # Traditional markets (primary): three pairs of US mega-cap equities
    # spanning 2019-01-01 to early-2025. Fees 5 bps/leg, 252 trading days.
    # -------------------------------------------------------------------
    start, end = "2019-01-01", "2025-04-30"
    aapl = slice_window(fetch_us_stock("AAPL"), start, end)
    msft = slice_window(fetch_us_stock("MSFT"), start, end)
    goog = slice_window(fetch_us_stock("GOOG"), start, end)
    spy = slice_window(fetch_us_stock("SPY"), start, end)

    pairs_us: list[tuple[str, pd.DataFrame, pd.DataFrame]] = [
        ("AAPL ~ MSFT", aapl, msft),
        ("AAPL ~ GOOG", aapl, goog),
        ("MSFT ~ GOOG", msft, goog),
    ]
    results_us = []
    for label, a, b in pairs_us:
        header(f"{label} / {start}->{end} / fees=5bps/leg / 252 ppy")
        results_us.append(evaluate(label, a, b, fees_bps=5.0, ppy=252))

    # SPY-vs-each tech: tests "single stock vs market" as a sanity check
    # (these will NOT be cointegrated — SPY is a value-weighted basket and
    # mostly drifts on macro, not on relative fair-value vs AAPL). Reported
    # so the reader can see what *failure* looks like.
    header(f"SPY ~ AAPL / {start}->{end} / fees=5bps/leg / 252 ppy  (sanity / fail case)")
    spy_aapl = evaluate("SPY ~ AAPL", spy, aapl, fees_bps=5.0, ppy=252)

    # -------------------------------------------------------------------
    # Crypto cross-validation (APPENDIX, NOT primary).
    # Per the task spec, crypto results may only supplement traditional-
    # market evidence; they cannot anchor the accept/reject decision.
    # -------------------------------------------------------------------
    header("APPENDIX: BTC ~ ETH cross-check (crypto, secondary)")
    btc = slice_window(fetch_coin("btc"), start, end)
    eth = slice_window(fetch_coin("eth"), start, end)
    crypto = evaluate("BTC ~ ETH", btc, eth, fees_bps=10.0, ppy=365)

    # -------------------------------------------------------------------
    # Acceptance scoring.
    # -------------------------------------------------------------------
    header("ACCEPTANCE SCORING (traditional markets only)")
    for r in [*results_us, spy_aapl]:
        corr_pair = r["corr"]  # type: ignore[index]
        # Average |correlation| between PairsTrading and the existing baselines.
        baseline_names = [c for c in corr_pair.columns if c != "PairsTrading"]
        avg_abs_corr = float(
            corr_pair.loc["PairsTrading", baseline_names].abs().mean()  # type: ignore[index]
        )
        oos = r["test"]  # type: ignore[index]
        print(
            f"  {r['label']:14s}  OOS Sharpe={oos.sharpe:+5.2f}  "  # type: ignore[attr-defined]
            f"OOS MaxDD={oos.max_dd:+6.2%}  "  # type: ignore[attr-defined]
            f"|corr| vs existing strats avg={avg_abs_corr:.2f}"
        )

    print("\n  Crypto (appendix only, not used for accept/reject):")
    cr_oos = crypto["test"]  # type: ignore[index]
    print(f"  BTC ~ ETH      OOS Sharpe={cr_oos.sharpe:+5.2f}  OOS MaxDD={cr_oos.max_dd:+6.2%}")  # type: ignore[attr-defined]


if __name__ == "__main__":
    main()
