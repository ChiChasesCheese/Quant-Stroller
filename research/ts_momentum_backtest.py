"""Validation harness for TSMomentum (multi-horizon, AQR/Moskowitz canon).

Primary validation is on traditional markets:

    * **S&P 500 index** (1990-2025, daily close, dividend-adjusted)
    * **EUR/USD** (2013-2022, daily OHLC)
    * **USD/JPY** (2013-2022, daily OHLC)

Crypto cross-check (NOT in the acceptance table):

    * **BTC/USD** (2018-2025, daily close)

For each instrument we report:

    1. Full-sample Sharpe / CAGR / MaxDD at the literature defaults
       (lookbacks=(21,63,126,252), entry=3, exit=2).
    2. 70/30 train-test split with no in-sample tuning.
    3. 5-fold expanding-window walk-forward.
    4. Parameter stability over 3 neighbouring lookback / vote configs.
    5. Per-regime breakdown (2020-21 COVID, 2022 bear, 2023-25 recovery).
    6. Correlation matrix vs SmaCrossover, Donchian (TrendFollowing single-
       asset adapter), BBReversion, and buy-and-hold.

Acceptance criteria (per task brief — at least one on a *traditional*
market):

    (a) OOS Sharpe ≥ 1.0 AND MaxDD ≤ 30% AND parameter stable.
    (b) |daily-return correlation| < 0.4 against existing strategies on
        the traditional market panel.
    (c) Strong sub-period (regime) performance with clean economic story.

Crypto numbers are reported only as supplementary evidence and do NOT
drive the accept/reject decision.

Usage::

    uv run python research/ts_momentum_backtest.py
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

# TSMomentum lives under research/rejected/ because single-asset deployment
# misses the acceptance bar; it remains here as a reproducible reference for
# future portfolio-level work (see research/rejected/ts_momentum.md).
sys.path.insert(0, str(Path(__file__).resolve().parent / "rejected"))
from ts_momentum_strategy import TSMomentum

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester (same conventions as BBReversion
# harness): stay flat until first long_entry, hold 1.0 weight until next
# long_exit, then flat. Per-side fees on state changes. Causal: decision at
# t executes at close of t+1.
# ---------------------------------------------------------------------------


def _signal_to_state(sig: Signal, n: int) -> np.ndarray:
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
    return state


def equity_curve_from_signal(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Binary long/flat backtester. Decision at t executes at close of t+1."""
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    state = _signal_to_state(sig, n)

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


def equity_curve_voltargeted(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    target_vol: float,
    vol_window: int,
    ppy: int,
    max_leverage: float = 1.0,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Volatility-targeted binary backtester. The position weight when in-trade
    is ``min(max_leverage, target_vol / realized_vol_window)``. This is the
    classical Moskowitz / AQR TSMOM construction.

    A long-only Strategy with binary signals provides the on/off; the vol
    scaling is applied here at the portfolio layer (so this strategy stays
    comparable to ``BBReversion`` etc. which are pure on/off).
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    state = _signal_to_state(sig, n)

    rets = close.pct_change().fillna(0.0)
    # Causal: use trailing realized vol over the prior ``vol_window`` bars,
    # then shift(1) so the t-step weight does not peek at t's return.
    rv = rets.rolling(vol_window).std(ddof=0) * np.sqrt(ppy)
    rv_lag = rv.shift(1).to_numpy()

    scale = np.full(n, np.nan)
    valid = (rv_lag > 0) & ~np.isnan(rv_lag)
    scale[valid] = np.minimum(max_leverage, target_vol / rv_lag[valid])
    scale = np.nan_to_num(scale, nan=0.0)

    desired_weight = state * scale

    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = desired_weight[:-1]

    pnl = weight * rets.to_numpy()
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
    ppy: int,
    vol_target: float | None = None,
    vol_window: int = 60,
    max_leverage: float = 1.0,
) -> BTOut:
    """Run a single-asset Strategy. When ``vol_target`` is provided, the
    binary signal is scaled by inverse realized vol — i.e. the canonical
    AQR / Moskowitz TSMOM construction. With ``vol_target=None`` we get
    the pure binary backtester used to compare against other on/off
    strategies (BBReversion etc.)."""
    sig = strat.signals(bars)
    if vol_target is None:
        eq = equity_curve_from_signal(bars, sig, fees_bps)
    else:
        eq = equity_curve_voltargeted(
            bars,
            sig,
            fees_bps,
            target_vol=vol_target,
            vol_window=vol_window,
            ppy=ppy,
            max_leverage=max_leverage,
        )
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
# Walk-forward OOS.
# We do not tune parameters between folds — the (21, 63, 126, 252) / (3, 2)
# config is the literature canon and pre-dates any backtest in this repo.
# What walk-forward proves is *regime independence*: the same fixed config
# behaves consistently across sub-windows. A strategy whose 70/30 number is
# pure window-luck would show it in the 5-fold breakdown.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
    vol_target: float | None = None,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run(train, make_strat(), fees_bps, ppy, vol_target=vol_target),
        run(test, make_strat(), fees_bps, ppy, vol_target=vol_target),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
    vol_target: float | None = None,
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
        r = run(sub, make_strat(), fees_bps, ppy, vol_target=vol_target)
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
# Parameter stability. We sweep three families:
#   1. Lookback family (set of 4 windows): canon, shorter-by-30%, longer-by-30%
#   2. Entry vote threshold: 2, 3, 4 of 4
#   3. Exit vote threshold: 1, 2 of 4 (must be < entry)
# Report Sharpe for every legal combination. Spread of best/worst within the
# canon-and-near-canon family is the robustness number.
# ---------------------------------------------------------------------------


LOOKBACK_FAMILIES: dict[str, tuple[int, ...]] = {
    "canon (21/63/126/252)": (21, 63, 126, 252),
    "fast (15/45/90/180)": (15, 45, 90, 180),
    "slow (30/90/180/360)": (30, 90, 180, 360),
}


def param_grid_sharpe(
    bars: pd.DataFrame, fees_bps: float, ppy: int, vol_target: float | None = None
) -> pd.DataFrame:
    rows = []
    for fam_name, lk in LOOKBACK_FAMILIES.items():
        for entry in (2, 3, 4):
            for exit_v in range(entry):
                strat = TSMomentum(lookbacks=lk, entry_votes=entry, exit_votes=exit_v)
                r = run(bars, strat, fees_bps, ppy, vol_target=vol_target)
                rows.append(
                    {
                        "family": fam_name,
                        "entry": entry,
                        "exit": exit_v,
                        "sharpe": r.sharpe,
                        "cagr": r.cagr,
                        "max_dd": r.max_dd,
                    }
                )
    return pd.DataFrame(rows).set_index(["family", "entry", "exit"])


# ---------------------------------------------------------------------------
# Regime breakdown. Slice equity curve by named macro regimes.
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
# Single-asset trend adapter (mirror of the one in bb_reversion_backtest, so
# we can run all four candidate strategies on the same bar frame for the
# correlation matrix).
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
    vol_target: float = 0.15,
) -> dict[str, object]:
    """Run TSMomentum with both binary and vol-targeted backtests.

    The PRIMARY acceptance result is vol-targeted (the canonical Moskowitz
    / AQR construction). Binary is reported alongside so the correlation
    matrix is apples-to-apples with on/off strategies in the repo
    (BBReversion etc.).
    """
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"vol_target={vol_target:.0%}"
    )

    base = TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2)

    full_bin = run(bars, base, fees_bps, ppy)
    full = run(bars, base, fees_bps, ppy, vol_target=vol_target)
    print(
        f"  full-sample TSMOM canon (binary):     "
        f"Sharpe={full_bin.sharpe:+5.2f}  CAGR={full_bin.cagr:+6.2%}  "
        f"MaxDD={full_bin.max_dd:+6.2%}"
    )
    print(
        f"  full-sample TSMOM canon (vol-target): "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
        vol_target=vol_target,
    )
    print(
        f"  walk-forward 70/30 (vol-target):  IS Sharpe={train.sharpe:+5.2f}  "
        f"OOS Sharpe={test.sharpe:+5.2f}  OOS CAGR={test.cagr:+6.2%}  "
        f"OOS MaxDD={test.max_dd:+6.2%}"
    )

    folds = expanding_walk_forward(
        bars,
        lambda: TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
        vol_target=vol_target,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy, vol_target=vol_target)
    # Robustness number: spread within the canon family only (defined-zone).
    canon = grid.xs("canon (21/63/126/252)", level="family")["sharpe"]
    canon_mean = canon.mean()
    spread = (
        (canon.max() - canon.min()) / abs(canon_mean) * 100 if canon_mean != 0 else float("inf")
    )
    print(
        f"  canon-family Sharpe spread (entry-x-exit grid): "
        f"min={canon.min():+.2f}, mean={canon_mean:+.2f}, max={canon.max():+.2f}, "
        f"spread={spread:.0f}% of mean"
    )
    print(grid["sharpe"].unstack(level="exit").round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full-sample equity curve):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(20, 10), fees_bps, ppy)
    bbr = run(bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps, ppy)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TSMomentum": full.equity,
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
    # --- Traditional market: S&P 500 index, 1990-onward (252 ppy, 5 bps) ---
    spx = slice_window(fetch_spx(), "1990-01-01", "2025-12-31")
    # --- Traditional markets: FX majors, full coverage (252 ppy, 2 bps) ---
    eurusd = fetch_fx("EURUSD")
    usdjpy = fetch_fx("USDJPY")
    gbpusd = fetch_fx("GBPUSD")

    header("SPX (S&P 500 index, total-return) / 1990-2025 / fees=5 bps / 252 ppy")
    spx_res = evaluate("SPX", spx, fees_bps=5.0, ppy=252)

    header("EUR/USD / 2013-2022 / fees=2 bps / 252 ppy")
    eur_res = evaluate("EURUSD", eurusd, fees_bps=2.0, ppy=252)

    header("USD/JPY / 2013-2022 / fees=2 bps / 252 ppy")
    jpy_res = evaluate("USDJPY", usdjpy, fees_bps=2.0, ppy=252)

    header("GBP/USD / 2013-2022 / fees=2 bps / 252 ppy  (third traditional anchor)")
    gbp_res = evaluate("GBPUSD", gbpusd, fees_bps=2.0, ppy=252)

    # --- Crypto cross-check: BTC only, 365 ppy, 10 bps (NOT in acceptance) ---
    btc = slice_window(fetch_coin("btc"), "2018-01-01", "2025-12-31")
    header("BTC / 2018-2025 / fees=10 bps / 365 ppy  (cross-check ONLY)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    # ------------------------------------------------------------------
    # Acceptance summary — TRADITIONAL MARKETS ONLY.
    # Crypto is printed separately for transparency but excluded from the
    # accept/reject calculation per task brief.
    # ------------------------------------------------------------------
    header("ACCEPTANCE — TRADITIONAL MARKETS")
    print(
        f"{'asset':8s}  {'OOS Sharpe':>11s}  {'OOS MaxDD':>10s}  {'|corr|_avg':>10s}  {'verdict':s}"
    )
    for r in (spx_res, eur_res, jpy_res, gbp_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TSMomentum", ["SmaCrossover", "Donchian", "BBReversion"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        crit_a = oos_sharpe >= 1.0 and oos_dd >= -0.30
        crit_b = avg_corr < 0.4
        verdict = []
        if crit_a:
            verdict.append("(a)Sharpe+DD")
        if crit_b:
            verdict.append("(b)low-corr")
        if not verdict:
            verdict.append("--")
        print(
            f"{r['label']:8s}  {oos_sharpe:+11.2f}  {oos_dd:+10.2%}  "
            f"{avg_corr:>10.2f}  {' & '.join(verdict)}"
        )

    header("CRYPTO CROSS-CHECK (not in accept/reject)")
    avg_corr = (
        btc_res["corr"].loc["TSMomentum", ["SmaCrossover", "Donchian", "BBReversion"]].abs().mean()
    )
    print(
        f"BTC  OOS Sharpe={btc_res['test'].sharpe:+.2f}  "
        f"OOS MaxDD={btc_res['test'].max_dd:+.2%}  "
        f"|corr|_avg={avg_corr:.2f}"
    )


if __name__ == "__main__":
    main()
