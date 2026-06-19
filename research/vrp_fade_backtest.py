"""Validation harness for VRPFade.

Acceptance criteria reminder (at least one must hold on a *traditional*
market — equity or FX — per the round's discipline):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve daily-return correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance (especially 2022 bear) with a
     clean economic story.

Universe:

  - Traditional (primary, decides accept/reject): SPY, AAPL, META.
  - Crypto (cross-check only, must NOT decide acceptance): BTC, ETH.

Usage::

    uv run python research/vrp_fade_backtest.py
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
    fetch_us_etf_spy,
    fetch_us_stock,
    fetch_vix,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vrp_fade import VRPFade

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester (shared with bb_reversion_backtest).
# Identical semantics: long-only, weights in {0, 1}, fee per trade leg,
# strictly causal (signals at t execute at close of t+1).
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


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS.
# Same protocol as bb_reversion_backtest: literature-default params, NOT tuned
# in-sample. The whole point of VRPFade is that its knobs (vix_window=20,
# entry_z=1.5, trend_window=200, max_hold=10) are picked from variance-premium
# literature, never from this dataset's IS performance.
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
# Parameter robustness — sweep (vix_window x entry_z) around the
# literature centre (20, 1.5). Sharpe must be stable across neighbours.
# trend_window and max_hold are kept at canonical 200 / 10.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame, vix: pd.Series, fees_bps: float, ppy: int
) -> pd.DataFrame:
    win_grid = [10, 15, 20, 25, 30]
    z_grid = [1.0, 1.25, 1.5, 1.75, 2.0]
    out = []
    for w in win_grid:
        row: dict[str, float] = {"vix_window": float(w)}
        for z in z_grid:
            strat = VRPFade(
                vix=vix,
                vix_window=w,
                entry_z=z,
                exit_z=0.0,
                trend_window=200,
                max_hold=10,
            )
            r = run(bars, strat, fees_bps, ppy)
            row[f"z_{z:g}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("vix_window")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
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
# Correlation diagnostics: VRPFade vs the other reusable single-asset
# strategies on the same underlying — BBReversion (mean reversion, regime-
# conditioned), SmaCrossover (momentum baseline), Donchian (trend follow),
# BuyHold.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Single-asset Donchian wrapper (same shape as in bb_reversion_backtest)."""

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
    vix: pd.Series,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}->{bars.ts.iloc[-1].date()}"
    )

    base = VRPFade(
        vix=vix,
        vix_window=20,
        entry_z=1.5,
        exit_z=0.0,
        trend_window=200,
        max_hold=10,
    )
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample VRPFade(w=20, z=1.5, t=200, h=10):  "
        f"Sharpe={full.sharpe:+.2f}  CAGR={full.cagr:+.2%}  "
        f"MaxDD={full.max_dd:+.2%}  TotRet={full.total_return:+.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: VRPFade(
            vix=vix,
            vix_window=20,
            entry_z=1.5,
            exit_z=0.0,
            trend_window=200,
            max_hold=10,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+.2f}, OOS Sharpe={test.sharpe:+.2f}")
    print(f"                       OOS CAGR={test.cagr:+.2%}, OOS MaxDD={test.max_dd:+.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: VRPFade(
            vix=vix,
            vix_window=20,
            entry_z=1.5,
            exit_z=0.0,
            trend_window=200,
            max_hold=10,
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds -- "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, vix, fees_bps, ppy)
    g_vals = grid.values
    g_min, g_max = g_vals.min(), g_vals.max()
    g_mean = g_vals.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (vix_window x entry_z, 5x5):  "
        f"min={g_min:+.2f}  mean={g_mean:+.2f}  max={g_max:+.2f}  "
        f"spread={spread_pct:.0f}% of mean"
    )
    print(grid.round(2).to_string())

    # Stability of central 3x3 (the literature-default neighbourhood).
    inner = grid.loc[[15, 20, 25], ["z_1.25", "z_1.5", "z_1.75"]]
    inner_vals = inner.values
    inner_mean = inner_vals.mean()
    inner_spread_pct = (
        (inner_vals.max() - inner_vals.min()) / abs(inner_mean) * 100
        if inner_mean != 0
        else float("inf")
    )
    print(
        f"  central 3x3 stability (w in [15,20,25], z in [1.25,1.5,1.75]):  "
        f"mean Sharpe={inner_mean:+.2f}  spread={inner_spread_pct:.0f}% of mean"
    )

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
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
            "VRPFade": full.equity,
            "BBReversion": bb.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:+.2f}  Donchian Sharpe={don.sharpe:+.2f}  "
        f"BBRev Sharpe={bb.sharpe:+.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+.2f}"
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
        "baselines": {
            "sma": sma,
            "don": don,
            "bb": bb,
            "buy_hold_sharpe": float(compute_metrics(bh_eq, periods_per_year=ppy).sharpe),
        },
    }


def main() -> None:
    start, end = "2019-01-01", "2026-04-30"

    spy = slice_window(fetch_us_etf_spy(), start, end)
    aapl = slice_window(fetch_us_stock("AAPL"), start, end)
    meta = slice_window(fetch_us_stock("META"), start, end)
    vix_df = slice_window(fetch_vix(), start, end)
    vix = vix_df.set_index("ts")["close"]
    btc = slice_window(fetch_coin("btc"), start, end)
    eth = slice_window(fetch_coin("eth"), start, end)

    # 5 bps each side on US equity (Reg-NMS, IB Tiered);  10 bps crypto OKX.
    # 252-day calendar on US;  365 on crypto (24/7).
    header("PRIMARY MARKET 1: SPY  |  2019-01..2026-03  |  fees=5 bps  |  252 ppy")
    spy_res = evaluate("SPY", spy, vix, fees_bps=5.0, ppy=252)

    header("PRIMARY MARKET 2: AAPL |  2019-01..2026-03  |  fees=5 bps  |  252 ppy")
    aapl_res = evaluate("AAPL", aapl, vix, fees_bps=5.0, ppy=252)

    header("PRIMARY MARKET 3: META |  2019-01..2026-03  |  fees=5 bps  |  252 ppy")
    meta_res = evaluate("META", meta, vix, fees_bps=5.0, ppy=252)

    header("CROSS-CHECK ONLY: BTC  |  2019-01..2026-04  |  fees=10 bps |  365 ppy")
    btc_res = evaluate("BTC", btc, vix, fees_bps=10.0, ppy=365)
    header("CROSS-CHECK ONLY: ETH  |  2019-01..2026-04  |  fees=10 bps |  365 ppy")
    eth_res = evaluate("ETH", eth, vix, fees_bps=10.0, ppy=365)

    # ------------------------------------------------------------------
    # Acceptance criteria summary -- decision based on TRADITIONAL markets.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only)")
    for r in (spy_res, aapl_res, meta_res):
        c = r["corr"]  # type: ignore[index]
        assert isinstance(c, pd.DataFrame)
        avg_abs_corr = c.loc["VRPFade", ["BBReversion", "SmaCrossover", "Donchian"]].abs().mean()
        test = r["test"]  # type: ignore[index]
        full = r["full"]  # type: ignore[index]
        assert isinstance(test, BTOut)
        assert isinstance(full, BTOut)
        print(
            f"  {r['label']:5s}:  "
            f"OOS Sharpe={test.sharpe:+.2f}  OOS MaxDD={test.max_dd:+.2%}  "
            f"  Full Sharpe={full.sharpe:+.2f}  Full MaxDD={full.max_dd:+.2%}  "
            f"  avg |corr| vs existing={avg_abs_corr:.3f}"
        )

    print("\nCROSS-CHECK (crypto, NOT part of acceptance):")
    for r in (btc_res, eth_res):
        c = r["corr"]  # type: ignore[index]
        assert isinstance(c, pd.DataFrame)
        avg_abs_corr = c.loc["VRPFade", ["BBReversion", "SmaCrossover", "Donchian"]].abs().mean()
        test = r["test"]  # type: ignore[index]
        full = r["full"]  # type: ignore[index]
        assert isinstance(test, BTOut)
        assert isinstance(full, BTOut)
        print(
            f"  {r['label']:5s}:  "
            f"OOS Sharpe={test.sharpe:+.2f}  OOS MaxDD={test.max_dd:+.2%}  "
            f"  Full Sharpe={full.sharpe:+.2f}  avg |corr|={avg_abs_corr:.3f}"
        )


if __name__ == "__main__":
    main()
