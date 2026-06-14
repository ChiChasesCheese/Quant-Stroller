"""Validation harness for the TurnOfMonth strategy.

Acceptance criteria (per task spec — at least one must hold on a traditional
market ticker):
    1. OOS Sharpe >= 1.0 and Max DD <= 30% with stable params.
    2. Equity-curve correlation < 0.4 with existing strategies.
    3. Strong regime sub-period performance with a clean economic story.

Approach
--------
We rerun the same evaluation grid used for BBReversion on two traditional
markets: SPY (2000-2026, index ETF) and AAPL (2000-2024, mega-cap single
name). Crypto is intentionally excluded from the main table — TOM's
calendar mechanism (pension flows, month-end rebalancing) is a US-equity
artefact, and the project mandate from this round forward is to anchor
acceptance on traditional markets. A crypto sanity table is appended at
the end purely as a robustness probe.

Run::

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

from data_loader import fetch_aapl, fetch_coin, fetch_spy, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester, copied from bb_reversion_backtest
# to keep the validation deck consistent across research notes. We avoid
# importing it to keep each note self-contained and reviewable in isolation.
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
# Walk-forward OOS evaluation. The literature parameter (4, 3) is fixed.
# The walk-forward is here to *verify* that the OOS slice doesn't depend
# on the IS slice, not to tune.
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
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars; have {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 60:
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
# Parameter robustness sweep. We probe the neighbourhood of the
# Lakonishok-Smidt/McConnell-Xu literature settings.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    eom_grid = [2, 3, 4, 5]
    bom_grid = [1, 2, 3, 4]
    out = []
    for be in eom_grid:
        row: dict[str, float] = {"days_before_eom": float(be)}
        for ba in bom_grid:
            strat = TurnOfMonth(days_before_eom=be, days_after_bom=ba)
            r = run(bars, strat, fees_bps, ppy)
            row[f"bom_{ba}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("days_before_eom")


# ---------------------------------------------------------------------------
# Regime decomposition. Slice the equity curve into named macro periods.
# These are the same regimes used in the BBReversion note; consistency lets
# us read one note against the other.
# ---------------------------------------------------------------------------


REGIMES = {
    "2000-2002 dotcom bust": ("2000-01-01", "2002-12-31"),
    "2003-2007 bull": ("2003-01-01", "2007-12-31"),
    "2008-2009 GFC": ("2008-01-01", "2009-12-31"),
    "2010-2019 bull": ("2010-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear / rate hikes": ("2022-01-01", "2022-12-31"),
    "2023-2025 AI-led bull": ("2023-01-01", "2025-12-31"),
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
# Correlation against existing single-asset strategies. We compare daily
# returns. Strategies under test:
#   - SmaCrossover(20, 50): trend baseline
#   - SingleAssetTrendFollow (Donchian 20/10): trend-following baseline
#   - BBReversion(20, 2, 200, 10): the existing mean-reversion strategy
#   - BuyHold: the underlying market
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
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}"
    )

    base = TurnOfMonth(days_before_eom=4, days_after_bom=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TurnOfMonth(4/3):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:7.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(4, 3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(4, 3),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=252,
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
        f"  param-grid Sharpe (4x4):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bb = run(bars, BBReversion(20, 2.0, 200, max_hold=10), fees_bps, ppy)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0
    bh_m = compute_metrics(bh_eq, periods_per_year=ppy)

    corr = returns_corr_matrix(
        {
            "TurnOfMonth": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bb.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        "  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:5.2f}  Donchian Sharpe={don.sharpe:5.2f}  "
        f"BBRev Sharpe={bb.sharpe:5.2f}  BuyHold Sharpe={bh_m.sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
        "bh": bh_m,
    }


def main() -> None:
    # ------ Primary traditional-market evaluation ------
    spy = slice_window(fetch_spy(), "2000-01-01", "2026-03-20")
    aapl = slice_window(fetch_aapl(), "2000-01-01", "2024-11-30")

    header("SPY / 2000-2026 / fees=5 bps / 252 ppy  (US index ETF, primary anchor)")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252)

    header("AAPL / 2000-2024 / fees=5 bps / 252 ppy  (US mega-cap single name)")
    aapl_res = evaluate("AAPL", aapl, fees_bps=5.0, ppy=252)

    # ------ Crypto robustness probe (NOT part of acceptance) ------
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    header(
        "BTC / 2019-2026 / fees=10 bps / 365 ppy  (CRYPTO — robustness only, "
        "not part of acceptance criteria)"
    )
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)
    header(
        "ETH / 2019-2026 / fees=10 bps / 365 ppy  (CRYPTO — robustness only, "
        "not part of acceptance criteria)"
    )
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # ------ Aggregate scoring ------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only)")
    for r in (spy_res, aapl_res):
        avg_corr = (
            r["corr"]
            .loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]]  # type: ignore[index]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_calmar = r["full"].cagr / abs(r["full"].max_dd) if r["full"].max_dd < 0 else 0  # type: ignore[attr-defined]
        bh_calmar = r["bh"].calmar  # type: ignore[index]
        print(
            f"  {r['label']:5s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"Full Calmar={full_calmar:+.2f} vs BuyHold {bh_calmar:+.2f}  "
            f"|corr w/ price-based|_avg={avg_corr:.2f}"
        )

    header("CRYPTO ROBUSTNESS (informational only)")
    for r in (btc_res, eth_res):
        print(
            f"  {r['label']:5s}: full Sharpe={r['full'].sharpe:+.2f}  "  # type: ignore[attr-defined]
            f"full CAGR={r['full'].cagr:+.2%}  "  # type: ignore[attr-defined]
            f"full MaxDD={r['full'].max_dd:+.2%}"  # type: ignore[attr-defined]
        )


if __name__ == "__main__":
    main()
