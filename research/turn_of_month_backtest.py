"""Validation harness for TurnOfMonth seasonality (calendar-effect alpha).

Primary validation on traditional markets:

    * **S&P 500 index** (1990-2025, daily close, dividend-adjusted)
    * **EUR/USD** (2013-2022, daily OHLC)
    * **USD/JPY** (2013-2022, daily OHLC)
    * **GBP/USD** (2013-2022, daily OHLC)

Crypto cross-check (NOT in the acceptance table):

    * **BTC/USD** (2018-2025, daily close), with ``business_days=False``

For each instrument we report:

    1. Full-sample Sharpe / CAGR / MaxDD at the literature default
       ``(n_eom_days=1, n_bom_days=3)`` window.
    2. 70/30 train-test split with no in-sample tuning.
    3. 5-fold expanding-window walk-forward.
    4. Parameter stability over a 3x5 grid of ``(n_eom_days, n_bom_days)``.
    5. Per-regime breakdown.
    6. Daily-return correlation matrix vs SmaCrossover, Donchian
       (TrendFollowing single-asset adapter), BBReversion, and
       buy-and-hold.

Acceptance criteria (per task brief — at least one on a *traditional*
market):

    (1) OOS Sharpe >= 1.0 AND MaxDD <= 30% AND parameter stable.
    (2) |daily-return correlation| < 0.4 against existing strategies on
        the traditional market panel.
    (3) Strong sub-period (regime) performance with clean economic story.

Usage::

    uv run python research/turn_of_month_backtest.py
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

from data_loader import fetch_coin, fetch_fx, fetch_spx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester (same conventions as the other
# research harnesses): stay flat until first long_entry, hold 1.0 weight
# until next long_exit, then flat. Per-side fees on state changes. Causal:
# decision at t executes at close of t+1.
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

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur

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


def run(bars: pd.DataFrame, strat: Strategy, fees_bps: float, ppy: int) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward.
# We do not tune the (n_eom, n_bom) parameters between folds — the canonical
# (1, 3) is the most-cited Ariel / McConnell-Xu choice and predates this
# repo. The 5-fold breakdown is here to prove regime independence, not to
# pick the best fold's params.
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
    min_train: int = 252,
) -> pd.DataFrame:
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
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
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness: 3 (n_eom) x 5 (n_bom) grid around the literature
# centre. Spread of best / worst within the central neighbourhood is the
# robustness number.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame, fees_bps: float, ppy: int, business_days: bool = True
) -> pd.DataFrame:
    eom_grid = [0, 1, 2]
    bom_grid = [1, 2, 3, 4, 5]
    out = []
    for ne in eom_grid:
        row: dict[str, float] = {"n_eom_days": float(ne)}
        for nb in bom_grid:
            if ne + nb < 1:
                row[f"bom_{nb}"] = float("nan")
                continue
            strat = TurnOfMonth(n_eom_days=ne, n_bom_days=nb, business_days=business_days)
            r = run(bars, strat, fees_bps, ppy)
            row[f"bom_{nb}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("n_eom_days")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------


REGIMES = {
    "pre-2020 (build-up)": ("1990-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 hike-cycle bear": ("2022-01-01", "2022-12-31"),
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
# Single-asset trend adapter for correlation matrix (mirror of the one in
# bb_reversion_backtest, so we compare to the same baseline).
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    def __init__(self, entry_lookback: int = 20, exit_lookback: int = 10) -> None:
        self.entry_lookback = entry_lookback
        self.exit_lookback = exit_lookback
        self.name = f"donchian_{entry_lookback}_{exit_lookback}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        roll_hi = close.rolling(self.entry_lookback).max().shift(1)
        roll_lo = close.rolling(self.exit_lookback).min().shift(1)
        entry = (close > roll_hi).fillna(False)
        exit_ = (close < roll_lo).fillna(False)
        return Signal(
            long_entries=entry.reset_index(drop=True),
            long_exits=exit_.reset_index(drop=True),
        )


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
    business_days: bool = True,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}->{bars.ts.iloc[-1].date()}  "
        f"business_days={business_days}"
    )

    base = TurnOfMonth(n_eom_days=1, n_bom_days=3, business_days=business_days)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TOM (1, 3): "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(n_eom_days=1, n_bom_days=3, business_days=business_days),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+5.2f}  "
        f"OOS Sharpe={test.sharpe:+5.2f}  OOS CAGR={test.cagr:+6.2%}  "
        f"OOS MaxDD={test.max_dd:+6.2%}"
    )

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(n_eom_days=1, n_bom_days=3, business_days=business_days),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=252,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds - "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy, business_days=business_days)
    g_min, g_max = (
        grid.values[~np.isnan(grid.values)].min(),
        grid.values[~np.isnan(grid.values)].max(),
    )
    g_mean = grid.values[~np.isnan(grid.values)].mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (3x5): "
        f"min={g_min:+.2f}  mean={g_mean:+.2f}  max={g_max:+.2f}  "
        f"spread={spread_pct:.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(20, 10), fees_bps, ppy)
    bbr = run(bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps, ppy)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TurnOfMonth": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bbr.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:+5.2f}  Donchian Sharpe={don.sharpe:+5.2f}  "
        f"BB Sharpe={bbr.sharpe:+5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+5.2f}"
    )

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
    # --- Traditional market 1: SPX, 1990-2025 (252 ppy, 5 bps) ---
    spx = slice_window(fetch_spx(), "1990-01-01", "2025-12-31")
    # --- Traditional markets 2-4: FX majors, 2013-2022 (252 ppy, 2 bps) ---
    eurusd = fetch_fx("EURUSD")
    usdjpy = fetch_fx("USDJPY")
    gbpusd = fetch_fx("GBPUSD")

    header("SPX (S&P 500, total-return) / 1990-2025 / fees=5 bps / 252 ppy")
    spx_res = evaluate("SPX", spx, fees_bps=5.0, ppy=252)

    header("EUR/USD / 2013-2022 / fees=2 bps / 252 ppy")
    eur_res = evaluate("EURUSD", eurusd, fees_bps=2.0, ppy=252)

    header("USD/JPY / 2013-2022 / fees=2 bps / 252 ppy")
    jpy_res = evaluate("USDJPY", usdjpy, fees_bps=2.0, ppy=252)

    header("GBP/USD / 2013-2022 / fees=2 bps / 252 ppy")
    gbp_res = evaluate("GBPUSD", gbpusd, fees_bps=2.0, ppy=252)

    # --- Crypto cross-check (calendar-day mode for 24/7 markets) ---
    btc = slice_window(fetch_coin("btc"), "2018-01-01", "2025-12-31")
    header("BTC / 2018-2025 / fees=10 bps / 365 ppy (cross-check ONLY)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365, business_days=False)

    # ------------------------------------------------------------------
    # Acceptance summary -- TRADITIONAL MARKETS ONLY.
    # ------------------------------------------------------------------
    header("ACCEPTANCE -- TRADITIONAL MARKETS")
    print(
        f"{'asset':8s}  {'OOS Sharpe':>11s}  {'OOS MaxDD':>10s}  {'|corr|_avg':>10s}  {'verdict':s}"
    )
    for r in (spx_res, eur_res, jpy_res, gbp_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        crit_a = oos_sharpe >= 1.0 and oos_dd >= -0.30
        crit_b = avg_corr < 0.4
        verdict_parts = []
        if crit_a:
            verdict_parts.append("(1)Sharpe+DD")
        if crit_b:
            verdict_parts.append("(2)low-corr")
        if not verdict_parts:
            verdict_parts.append("--")
        print(
            f"{r['label']:8s}  {oos_sharpe:+11.2f}  {oos_dd:+10.2%}  "
            f"{avg_corr:>10.2f}  {' & '.join(verdict_parts)}"
        )

    header("CRYPTO CROSS-CHECK (not in accept/reject)")
    avg_corr = (
        btc_res["corr"].loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]].abs().mean()
    )
    print(
        f"BTC  OOS Sharpe={btc_res['test'].sharpe:+.2f}  "
        f"OOS MaxDD={btc_res['test'].max_dd:+.2%}  "
        f"|corr|_avg={avg_corr:.2f}"
    )


if __name__ == "__main__":
    main()
