"""Validation harness for MultiHorizonTrend.

Primary anchor markets (per the round's market-discipline rule):
  - MSFT (mega-cap tech, 1986-2026)
  - KO   (consumer staple, 1962-2026 — slow, low-vol benchmark)

Additional traditional-market robustness checks:
  - NVDA, NFLX, CRM, SBUX, MA — diverse sectors / vol regimes.

Crypto cross-validation appendix only (BTC, ETH) — does NOT enter the
accept/reject decision.

Acceptance criteria (at least one must hold on a traditional name):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4 — diversifier.
  3. Strong regime sub-period performance with a clean economic story.

Usage::
    uv run python research/multi_horizon_trend_backtest.py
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

from data_loader import fetch_coin, fetch_equity, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.multi_horizon_trend import MultiHorizonTrend
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Lightweight backtester. We deliberately don't lean on vectorbt here so the
# many (param x symbol x fold) cells run fast and the causal-shift discipline
# is auditable. Signal events → state (entry-priority on tie) → next-bar fill.
# Per-trade fee applied on every long-state transition.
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
# Walk-forward OOS. Parameters are NEVER tuned in-sample: the three
# horizons (21/63/126) and ATR settings (14, x3) come from the literature
# (Moskowitz et al. 2012 / LeBeau 1990s). The walk-forward exists to test
# whether a single fixed configuration generalises across periods, not to
# search for a better one.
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
    min_train: int = 504,
) -> pd.DataFrame:
    """Expanding window — each fold tests on the bars between two
    successive cut-points spaced from ``min_train`` to ``len(bars)``."""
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
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep. 3x3 grid centred on the literature default.
# A robust strategy's Sharpe varies smoothly with parameters; an overfit
# one has a sharp peak we must report.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    horizon_grid = [
        (15, 45, 90),
        (21, 63, 126),  # literature default
        (30, 90, 180),
    ]
    atr_grid = [2.0, 3.0, 4.0]
    out = []
    for s_, m_, l_ in horizon_grid:
        row: dict[str, float] = {"horizons": f"{s_}/{m_}/{l_}"}
        for am in atr_grid:
            strat = MultiHorizonTrend(s_, m_, l_, atr_window=14, atr_mult=am)
            r = run(bars, strat, fees_bps, ppy)
            row[f"atr_x{am:g}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("horizons")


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
# Adapter: run the portfolio-style TrendFollowing as a single-asset bar
# strategy so we can compute return correlations under the same harness.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout — single-asset version of trend_following.py."""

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

    base = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample MHT(21/63/126/atr14x3):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: MultiHorizonTrend(21, 63, 126),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: MultiHorizonTrend(21, 63, 126),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=504,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    g_min, g_max = float(grid.values.min()), float(grid.values.max())
    g_mean = float(grid.values.mean())
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (3x3):  "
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

    corr = returns_corr_matrix(
        {
            "MHT": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bb.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:5.2f}  "
        f"Donchian Sharpe={don.sharpe:5.2f}  "
        f"BBRev Sharpe={bb.sharpe:5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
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
        "sma": sma,
        "donchian": don,
        "bb": bb,
        "buyhold": bh_eq,
    }


def main() -> None:
    # ----- Traditional market anchors (decide accept/reject) -----
    msft = slice_window(fetch_equity("MSFT"), "2019-01-01", "2026-04-30")
    ko = slice_window(fetch_equity("KO"), "2019-01-01", "2026-04-30")
    nvda = slice_window(fetch_equity("NVDA"), "2019-01-01", "2026-04-30")
    sbux = slice_window(fetch_equity("SBUX"), "2019-01-01", "2026-04-30")
    nflx = slice_window(fetch_equity("NFLX"), "2019-01-01", "2026-04-30")
    crm = slice_window(fetch_equity("CRM"), "2019-01-01", "2026-04-30")

    header("MSFT / 2019-2026 / fees=5 bps / 252 ppy   [PRIMARY ANCHOR]")
    msft_res = evaluate("MSFT", msft, fees_bps=5.0, ppy=252)

    header("KO / 2019-2026 / fees=5 bps / 252 ppy   [PRIMARY ANCHOR — low-vol staple]")
    ko_res = evaluate("KO", ko, fees_bps=5.0, ppy=252)

    header("NVDA / 2019-2026 / fees=5 bps / 252 ppy")
    nvda_res = evaluate("NVDA", nvda, fees_bps=5.0, ppy=252)

    header("SBUX / 2019-2026 / fees=5 bps / 252 ppy")
    sbux_res = evaluate("SBUX", sbux, fees_bps=5.0, ppy=252)

    header("NFLX / 2019-2026 / fees=5 bps / 252 ppy")
    nflx_res = evaluate("NFLX", nflx, fees_bps=5.0, ppy=252)

    header("CRM / 2019-2026 / fees=5 bps / 252 ppy")
    crm_res = evaluate("CRM", crm, fees_bps=5.0, ppy=252)

    # ----- Crypto appendix (does NOT enter accept/reject) -----
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy   [appendix, cross-check only]")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    header("ETH / 2019-2026 / fees=10 bps / 365 ppy   [appendix, cross-check only]")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # -------- Acceptance summary --------
    header("ACCEPTANCE CRITERIA — TRADITIONAL MARKETS")
    rows: list[dict[str, object]] = []
    for r in (msft_res, ko_res, nvda_res, sbux_res, nflx_res, crm_res):
        # correlation with the three existing trend / mean-reversion strategies
        avg_corr = float(
            r["corr"]
            .loc["MHT", ["SmaCrossover", "Donchian", "BBReversion"]]  # type: ignore[index]
            .abs()
            .mean()
        )
        rows.append(
            {
                "ticker": r["label"],
                "OOS_Sharpe": r["test"].sharpe,  # type: ignore[attr-defined]
                "OOS_CAGR": r["test"].cagr,  # type: ignore[attr-defined]
                "OOS_MaxDD": r["test"].max_dd,  # type: ignore[attr-defined]
                "full_Sharpe": r["full"].sharpe,  # type: ignore[attr-defined]
                "full_CAGR": r["full"].cagr,  # type: ignore[attr-defined]
                "full_MaxDD": r["full"].max_dd,  # type: ignore[attr-defined]
                "avg_|corr|_w_existing": avg_corr,
            }
        )
    summary = pd.DataFrame(rows).set_index("ticker")
    print(summary.round(3).to_string())

    header("CRYPTO APPENDIX (cross-check, NOT decisive)")
    rows = []
    for r in (btc_res, eth_res):
        rows.append(
            {
                "ticker": r["label"],
                "OOS_Sharpe": r["test"].sharpe,  # type: ignore[attr-defined]
                "OOS_CAGR": r["test"].cagr,  # type: ignore[attr-defined]
                "OOS_MaxDD": r["test"].max_dd,  # type: ignore[attr-defined]
                "full_Sharpe": r["full"].sharpe,  # type: ignore[attr-defined]
            }
        )
    print(pd.DataFrame(rows).set_index("ticker").round(3).to_string())


if __name__ == "__main__":
    main()
