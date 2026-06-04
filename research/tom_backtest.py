"""Validation harness for TurnOfMonth.

Acceptance criteria reminder (at least one in the *traditional-market* table
must hold):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stability.
  2. Equity-curve daily-return correlation with existing repo strategies < 0.4.
  3. Strong regime-conditional performance with a clean economic story.

Universe choice (per task brief — at least 2 traditional markets, crypto
only as cross-validation):

  - SPY    (US large-cap ETF, 1999-11 → 2025-06, MarcusJMyrick)
  - AAPL   (US single-name, 2014-01 → 2024-11, STAT682 adjusted)
  - MSFT   (US single-name, 2014-01 → 2024-11, STAT682 adjusted)
  - JPM    (US single-name, 2014-01 → 2024-11, STAT682 adjusted)
  - EURUSD (FX major, 1999-01 → 2026-05)
  - USDJPY (FX major, 1971-01 → 2026-05)

Crypto cross-check (NOT in the acceptance table):
  - BTC (2019-01 → 2026-05, coinmetrics)
  - ETH (2019-01 → 2026-05, coinmetrics)

Run::

    uv run python research/tom_backtest.py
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
    fetch_fx,
    fetch_spy,
    fetch_stat682_stock,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.tom import TurnOfMonth

# ---------------------------------------------------------------------------
# Close-to-close backtester (same shape as research/bb_reversion_backtest.py
# — kept inline rather than imported to avoid coupling research scripts to
# each other; both should be portable to other strategies in isolation).
# ---------------------------------------------------------------------------


def equity_curve_from_signal(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)

    # Convert events → state (1 = long, 0 = flat). Entry priority on ties.
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    # Causal exec shift: decision at t executes at t+1.
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    long_frac: float


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    # Reproduce the state series for diagnostics — same code path as
    # equity_curve_from_signal.
    state = np.zeros(len(bars), dtype=float)
    cur = 0.0
    le = sig.long_entries.reset_index(drop=True)
    lx = sig.long_exits.reset_index(drop=True)
    for t in range(len(bars)):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur
    long_frac = float(state.mean())
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        long_frac=long_frac,
    )


# ---------------------------------------------------------------------------
# Walk-forward.
# Defaults: train/test 70/30 + 5-fold expanding window. Parameters are
# literature defaults (pre=3, post=3, trend=200) — no per-fold tuning.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run(train, make_strat(), fees_bps, ppy),
        run(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "long_frac": r.long_frac,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter sweep (5 pre x 5 post x 4 trend x on/off filter -- subset to keep
# this cheap). We report a 5x5 grid at the default trend = 200.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    pre_grid = [1, 2, 3, 4, 5]
    post_grid = [1, 2, 3, 4, 5]
    out = []
    for pr in pre_grid:
        row: dict[str, float] = {"pre": float(pr)}
        for po in post_grid:
            strat = TurnOfMonth(pre_days=pr, post_days=po, trend_window=200)
            r = run(bars, strat, fees_bps, ppy)
            row[f"post_{po}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("pre")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES_FULL = {
    # Equity history (longer)
    "2008 GFC": ("2008-01-01", "2009-06-30"),
    "2009-15 reflation": ("2009-07-01", "2015-12-31"),
    "2016-19 grind": ("2016-01-01", "2019-12-31"),
    # Newer regimes shared across all assets
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 hike bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES_FULL.items():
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
# Correlation against baseline strategies. We compare the strategy's daily
# returns against SmaCrossover (existing momentum), BBReversion (existing
# mean reversion, just merged), and buy-and-hold. All three on the same bar
# panel for fair comparison.
# ---------------------------------------------------------------------------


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
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    *,
    include_corr_baselines: bool = True,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"fees={fees_bps}bps  ppy={ppy}"
    )

    base = TurnOfMonth(pre_days=3, post_days=3, trend_window=200)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TOM(pre3/post3/t200):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"long_frac={full.long_frac:4.1%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(3, 3, trend_window=200),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, "
        f"OOS Sharpe={test.sharpe:5.2f}, OOS CAGR={test.cagr:6.2%}, "
        f"OOS MaxDD={test.max_dd:6.2%}"
    )

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(3, 3, trend_window=200),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param grid 5x5 (pre x post @ trend=200):  "
        f"min={g_min:+5.2f}  mean={g_mean:+5.2f}  max={g_max:+5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    res: dict[str, object] = {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "folds": folds,
    }

    if include_corr_baselines:
        # Existing strategies for the diversification check. SmaCrossover
        # (procyclical trend), BBReversion (counter-trend, the most recently
        # merged), and buy-and-hold (always-on).
        sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
        bb = run(
            bars,
            BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
            fees_bps,
            ppy,
        )
        bh = bars.set_index("ts")["close"]
        bh_eq = bh / bh.iloc[0] * 10_000.0

        corr = returns_corr_matrix(
            {
                "TurnOfMonth": full.equity,
                "SmaCrossover": sma.equity,
                "BBReversion": bb.equity,
                "BuyHold": bh_eq,
            }
        )
        print("  daily-return correlation:")
        print(corr.round(3).to_string())
        print(
            f"  baseline strats on this market:  "
            f"SMA Sharpe={sma.sharpe:5.2f}  "
            f"BBR Sharpe={bb.sharpe:5.2f}  "
            f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
        )
        res["corr"] = corr
    return res


def main() -> None:
    # ---- Traditional markets -------------------------------------------
    # SPY — longest history. Start in 2000 to align with the literature
    # extension and to include 2008 GFC + 2020 COVID regimes.
    spy = slice_window(fetch_spy(), "2000-01-01", "2025-06-16")
    aapl = slice_window(fetch_stat682_stock("AAPL"), "2014-01-02", "2024-11-11")
    msft = slice_window(fetch_stat682_stock("MSFT"), "2014-01-02", "2024-11-11")
    jpm = slice_window(fetch_stat682_stock("JPM"), "2014-01-02", "2024-11-11")
    eur = slice_window(fetch_fx("EURUSD"), "2000-01-01", "2026-05-29")
    jpy = slice_window(fetch_fx("USDJPY"), "2000-01-01", "2026-05-29")

    # ---- Crypto (cross-check only) -------------------------------------
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")

    header("TRADITIONAL MARKETS — ACCEPTANCE TABLE")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252)
    aapl_res = evaluate("AAPL", aapl, fees_bps=5.0, ppy=252)
    msft_res = evaluate("MSFT", msft, fees_bps=5.0, ppy=252)
    jpm_res = evaluate("JPM", jpm, fees_bps=5.0, ppy=252)
    eur_res = evaluate("EURUSD", eur, fees_bps=2.0, ppy=252)
    jpy_res = evaluate("USDJPY", jpy, fees_bps=2.0, ppy=252)

    header("CRYPTO — CROSS-VALIDATION (not in acceptance table)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365, include_corr_baselines=False)
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365, include_corr_baselines=False)

    # --------------------------------------------------------------------
    # Aggregate scoring versus the task's acceptance criteria.
    # --------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only)")
    for r in (spy_res, aapl_res, msft_res, jpm_res, eur_res, jpy_res):
        corr = r.get("corr")
        if isinstance(corr, pd.DataFrame):
            avg_corr = (
                corr.loc[  # type: ignore[index]
                    "TurnOfMonth", ["SmaCrossover", "BBReversion"]
                ]
                .abs()
                .mean()
            )
        else:
            avg_corr = float("nan")
        test = r["test"]  # type: ignore[assignment]
        print(
            f"  {r['label']:7s}: OOS Sharpe={test.sharpe:+5.2f}  "  # type: ignore[attr-defined]
            f"OOS MaxDD={test.max_dd:+6.2%}  "  # type: ignore[attr-defined]
            f"|corr vs existing|_avg={avg_corr:.2f}"
        )

    header("CRYPTO CROSS-CHECK (informational, not acceptance)")
    for r in (btc_res, eth_res):
        test = r["test"]  # type: ignore[assignment]
        print(
            f"  {r['label']:7s}: OOS Sharpe={test.sharpe:+5.2f}  "  # type: ignore[attr-defined]
            f"OOS MaxDD={test.max_dd:+6.2%}"  # type: ignore[attr-defined]
        )


if __name__ == "__main__":
    main()
