"""Validation harness for VRPHarvester: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold on a
traditional-market symbol):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4 (diversification).
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/vrp_harvester_backtest.py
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
    fetch_vix,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vrp_harvester import VRPHarvester

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same harness shape as
# research/bb_reversion_backtest.py so the two strategies are scored under
# identical mechanics (no engine bias).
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
# Walk-forward OOS evaluation.
#
# VRPHarvester has 4 numeric knobs (rv_window, smooth_window, entry_threshold,
# trend_window) but the published academic values are well-pinned:
#   - rv_window = 21 (one trading month, matches the VIX 30-day horizon)
#   - smooth_window = 5 (one trading week)
#   - entry_threshold = 0.0 (any positive premium is a long)
#   - trend_window = 200 (Connors-style 200-day SMA filter)
# Walk-forward OOS exists to confirm regime-robustness at these defaults,
# not to search for a best-of-grid number.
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
# Parameter robustness sweep. 5 x 4 grid around the literature defaults; a
# stable strategy stays within ~30% of the central neighbourhood mean.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame, ref_vol: pd.Series, fees_bps: float, ppy: int
) -> pd.DataFrame:
    rv_grid = [10, 21, 30, 42, 63]
    smooth_grid = [1, 5, 10, 20]
    out = []
    for rvw in rv_grid:
        row: dict[str, float] = {"rv_window": float(rvw)}
        for sw in smooth_grid:
            strat = VRPHarvester(
                ref_vol=ref_vol,
                rv_window=rvw,
                smooth_window=sw,
                trend_window=200,
                max_hold=0,
                periods_per_year=ppy,
            )
            r = run(bars, strat, fees_bps, ppy)
            row[f"smooth_{sw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("rv_window")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 calm bull": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 rate-hike bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025-26 cycle high": ("2025-01-01", "2026-12-31"),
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
# Correlation against existing strategies. Single-asset versions of the
# repo's trend / mean-reversion baselines so we score on like-for-like bars.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout (entry 20 high / exit 10 low) on one-asset bars."""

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
# Helpers to build a "ref_vol" series per asset.
#
# For SPY: ref_vol = VIX/100 (annualized implied vol, native VRP signal).
# For FX & crypto (no implied-vol surface in our data): ref_vol = the
# asset's own long-horizon (252-day) rolling realized vol — the signal
# then becomes "short-term vol below its own long-term anchor," which
# is the natural VRP generalization to assets without a tradeable
# option market visible here.
# ---------------------------------------------------------------------------


def vix_ref_vol(vix_bars: pd.DataFrame) -> pd.Series:
    """VIX → annualized fractional vol series, indexed by ts."""
    return pd.Series(
        vix_bars["close"].to_numpy() / 100.0,
        index=pd.DatetimeIndex(vix_bars["ts"]),
        name="ref_vol",
    )


def own_long_rv(bars: pd.DataFrame, window: int = 252, ppy: int = 252) -> pd.Series:
    """Annualized rolling RV of the asset itself, lagged once for causality
    (so today's reference value uses only data through bar t-1)."""
    close = bars["close"].astype(float).reset_index(drop=True)
    logret = np.log(close / close.shift(1))
    rv = logret.rolling(window).std(ddof=0) * np.sqrt(ppy)
    out = pd.Series(rv.to_numpy(), index=pd.DatetimeIndex(bars["ts"]), name="ref_vol")
    return out.shift(1)


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    bars: pd.DataFrame,
    ref_vol: pd.Series,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}"
    )

    def make() -> VRPHarvester:
        return VRPHarvester(
            ref_vol=ref_vol,
            rv_window=21,
            smooth_window=5,
            entry_threshold=0.0,
            exit_threshold=-0.02,
            trend_window=200,
            max_hold=0,
            periods_per_year=ppy,
        )

    full = run(bars, make(), fees_bps, ppy)
    print(
        f"  full-sample VRPHarvester(21/5/0/-0.02/t200):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(bars, make, train_frac=0.7, fees_bps=fees_bps, ppy=ppy)
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(bars, make, fees_bps=fees_bps, ppy=ppy, n_folds=5, min_train=365)
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, ref_vol, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (5x4):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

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
            "VRPHarvester": full.equity,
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
        f"BB Sharpe={bb.sharpe:5.2f}  SMA Sharpe={sma.sharpe:5.2f}  Donchian Sharpe={don.sharpe:5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # ----- Traditional markets (primary acceptance anchor) -----
    spy = slice_window(fetch_spy(), "2018-01-01", "2026-04-30")
    vix = slice_window(fetch_vix(), "2017-01-01", "2026-04-30")
    spy_ref = vix_ref_vol(vix)

    eur = slice_window(fetch_fx("EURUSD"), "2014-01-01", "2022-03-04")
    eur_ref = own_long_rv(eur, window=252, ppy=252)

    header("SPY / 2018-2026 / fees=5 bps / 252 ppy  (PRIMARY — equity, VIX as IV reference)")
    spy_res = evaluate("SPY", spy, spy_ref, fees_bps=5.0, ppy=252)

    header("EURUSD / 2014-2022 / fees=2 bps / 252 ppy  (FX, own 252-day RV as reference)")
    eur_res = evaluate("EURUSD", eur, eur_ref, fees_bps=2.0, ppy=252)

    # ----- Crypto cross-check (SUPPLEMENTARY ONLY per task brief) -----
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    btc_ref = own_long_rv(btc, window=252, ppy=365)
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy  (crypto cross-check — SUPPLEMENTARY)")
    btc_res = evaluate("BTC", btc, btc_ref, fees_bps=10.0, ppy=365)

    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    eth_ref = own_long_rv(eth, window=252, ppy=365)
    header("ETH / 2019-2026 / fees=10 bps / 365 ppy  (crypto cross-check — SUPPLEMENTARY)")
    eth_res = evaluate("ETH", eth, eth_ref, fees_bps=10.0, ppy=365)

    # ----- Acceptance summary -----
    header("ACCEPTANCE CRITERIA SUMMARY — anchored on traditional symbols (SPY, EURUSD)")
    for r in (spy_res, eur_res, btc_res, eth_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["VRPHarvester", ["BBReversion", "SmaCrossover", "Donchian"]]  # type: ignore[index]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        marker = "PRIMARY" if r["label"] in ("SPY", "EURUSD") else "supplementary"
        print(
            f"  [{marker:13s}] {r['label']:7s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ baselines|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
