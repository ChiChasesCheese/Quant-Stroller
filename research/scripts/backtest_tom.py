"""Walk-forward backtest of the Turn-of-Month strategy on traditional markets.

Outputs three tables and a correlation matrix:

  1. Full-sample summary (per symbol, with cost)
  2. Walk-forward OOS summary (5-fold expanding window + 70/30 hold-out)
  3. Parameter robustness — nearby (last_days, first_days) pairs
  4. Regime breakdown by sub-period
  5. Daily-return correlation matrix with SmaCrossover baseline

All numbers are decision-grade; we *do not* refit per fold (the strategy
has no fit method — the (1,3) defaults are anchored on 30-year literature).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.vbt_engine import VBTEngine
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
OUT_DIR = Path(__file__).resolve().parents[1] / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Per-asset round-trip cost (bps). Stocks 5bp, FX 2bp per side.
COSTS_BPS = {"AAPL": 5.0, "EURUSD": 2.0, "USDJPY": 2.0, "GBPUSD": 2.0}

# Sub-period regime breakdown anchors
REGIMES = {
    "2013-2017 (low-vol expansion)": ("2013-01-01", "2017-12-31"),
    "2018-2019 (vol/trade-war)": ("2018-01-01", "2019-12-31"),
    "2020-2021 (COVID bull)": ("2020-01-01", "2021-12-31"),
    "2022+ (rate-hike bear / high-vol)": ("2022-01-01", "2024-12-31"),
}


def load_bars(symbol: str) -> pd.DataFrame:
    return pd.read_parquet(DATA_DIR / f"{symbol}.parquet")


def slice_bars(bars: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    df = bars
    if start is not None:
        df = df[df["ts"] >= pd.Timestamp(start, tz="UTC")]
    if end is not None:
        df = df[df["ts"] <= pd.Timestamp(end, tz="UTC")]
    return df.reset_index(drop=True)


@dataclass
class Row:
    symbol: str
    label: str
    n_bars: int
    cagr: float
    sharpe: float
    sortino: float
    max_dd: float
    calmar: float
    total_return: float


def run_strat(bars: pd.DataFrame, strat, fees_bps: float, ppy: int = 252) -> Row | None:
    if len(bars) < 60:
        return None
    eng = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps)
    r = eng.run(bars, strat, periods_per_year=ppy)
    return Row(
        symbol="",
        label="",
        n_bars=len(bars),
        cagr=r.cagr,
        sharpe=r.sharpe,
        sortino=r.sortino,
        max_dd=r.max_drawdown,
        calmar=r.calmar,
        total_return=r.total_return,
    )


def fmt(r: Row) -> str:
    return (
        f"{r.symbol:<8} {r.label:<32} "
        f"bars={r.n_bars:>5}  "
        f"CAGR={r.cagr:>+7.2%}  "
        f"Sharpe={r.sharpe:>+5.2f}  "
        f"MaxDD={r.max_dd:>+7.2%}  "
        f"Calmar={r.calmar:>+5.2f}"
    )


# --------------------------------------------------------------------
# Table 1 — full sample
# --------------------------------------------------------------------
def table_full_sample(symbols: list[str]) -> list[Row]:
    print("\n=== Table 1: Full-sample TOM(1,3) with realistic costs ===")
    rows: list[Row] = []
    for sym in symbols:
        bars = load_bars(sym)
        # Restrict to a common modern window with enough trading bars.
        bars = slice_bars(bars, "2013-01-01", None)
        r = run_strat(bars, TurnOfMonth(1, 3), COSTS_BPS[sym])
        if r is None:
            continue
        r.symbol, r.label = sym, "TOM(1,3)"
        rows.append(r)
        print(fmt(r))
        # baseline buy-and-hold for context
        bh = compute_metrics(bars.set_index("ts")["close"].astype(float))
        print(
            f"{'':<8} {'  buy-and-hold (no cost)':<32} bars={len(bars):>5}  "
            f"CAGR={bh.cagr:>+7.2%}  Sharpe={bh.sharpe:>+5.2f}  "
            f"MaxDD={bh.max_drawdown:>+7.2%}  Calmar={bh.calmar:>+5.2f}"
        )
    return rows


# --------------------------------------------------------------------
# Table 2 — walk-forward OOS (5-fold expanding + 70/30 hold-out)
# --------------------------------------------------------------------
def expanding_folds(bars: pd.DataFrame, n_folds: int = 5) -> list[pd.DataFrame]:
    """Yield expanding-window OOS slices. Each slice is the *next* 1/n_folds
    chunk; the strategy is parameter-free so no training is required and
    we report metrics on each chunk."""
    n = len(bars)
    fold_size = n // (n_folds + 1)  # first fold size = training-only burn-in
    out = []
    for k in range(n_folds):
        oos_lo = fold_size * (k + 1)
        oos_hi = fold_size * (k + 2) if k < n_folds - 1 else n
        out.append(bars.iloc[oos_lo:oos_hi].reset_index(drop=True))
    return out


def table_walkforward(symbols: list[str]) -> dict[str, list[Row]]:
    print("\n=== Table 2: Walk-forward 5-fold OOS + 70/30 hold-out ===")
    by_sym: dict[str, list[Row]] = {}
    for sym in symbols:
        bars = load_bars(sym)
        bars = slice_bars(bars, "2013-01-01", None)
        oos_rows: list[Row] = []

        # 70/30 hold-out
        split = int(len(bars) * 0.7)
        is_bars = bars.iloc[:split].reset_index(drop=True)
        oos_bars = bars.iloc[split:].reset_index(drop=True)
        r_is = run_strat(is_bars, TurnOfMonth(1, 3), COSTS_BPS[sym])
        r_oos = run_strat(oos_bars, TurnOfMonth(1, 3), COSTS_BPS[sym])
        if r_is:
            r_is.symbol, r_is.label = sym, "TOM(1,3) IS (70%)"
            print(fmt(r_is))
        if r_oos:
            r_oos.symbol, r_oos.label = sym, "TOM(1,3) OOS (30%)"
            print(fmt(r_oos))
            oos_rows.append(r_oos)

        for k, fold in enumerate(expanding_folds(bars, n_folds=5)):
            r = run_strat(fold, TurnOfMonth(1, 3), COSTS_BPS[sym])
            if r is None:
                continue
            r.symbol, r.label = sym, f"  fold {k + 1}/5"
            print(fmt(r))
            oos_rows.append(r)
        by_sym[sym] = oos_rows
    return by_sym


# --------------------------------------------------------------------
# Table 3 — parameter robustness
# --------------------------------------------------------------------
def table_param_robust(symbols: list[str]) -> dict[str, dict[str, Row]]:
    print("\n=== Table 3: Parameter robustness (nearby (last, first) settings) ===")
    params = [(0, 3), (1, 2), (1, 3), (1, 4), (2, 3), (2, 4)]
    out: dict[str, dict[str, Row]] = {}
    for sym in symbols:
        bars = load_bars(sym)
        bars = slice_bars(bars, "2013-01-01", None)
        per_sym: dict[str, Row] = {}
        for last_d, first_d in params:
            r = run_strat(bars, TurnOfMonth(last_d, first_d), COSTS_BPS[sym])
            if r is None:
                continue
            r.symbol, r.label = sym, f"TOM({last_d},{first_d})"
            per_sym[f"({last_d},{first_d})"] = r
            print(fmt(r))
        out[sym] = per_sym
    return out


# --------------------------------------------------------------------
# Table 4 — regime breakdown
# --------------------------------------------------------------------
def table_regimes(symbols: list[str]) -> dict[str, dict[str, Row | None]]:
    print("\n=== Table 4: Regime breakdown — TOM(1,3) per period ===")
    out: dict[str, dict[str, Row | None]] = {}
    for sym in symbols:
        bars_all = load_bars(sym)
        per_sym: dict[str, Row | None] = {}
        for label, (s, e) in REGIMES.items():
            b = slice_bars(bars_all, s, e)
            r = run_strat(b, TurnOfMonth(1, 3), COSTS_BPS[sym])
            if r is None:
                per_sym[label] = None
                continue
            r.symbol, r.label = sym, label
            print(fmt(r))
            per_sym[label] = r
        out[sym] = per_sym
    return out


# --------------------------------------------------------------------
# Table 5 — correlation with SmaCrossover baseline
# --------------------------------------------------------------------
def daily_returns(bars: pd.DataFrame, strat) -> pd.Series:
    eng = VBTEngine(init_cash=100_000.0, fees_bps=0.0)
    r = eng.run(bars, strat)
    return r.returns.rename(strat.name)


def table_correlation(symbols: list[str]) -> dict[str, pd.DataFrame]:
    print("\n=== Table 5: Daily-return correlation TOM(1,3) vs baselines ===")
    out: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        bars = load_bars(sym)
        bars = slice_bars(bars, "2013-01-01", None)
        tom = daily_returns(bars, TurnOfMonth(1, 3))
        sma_fast = daily_returns(bars, SmaCrossover(fast=10, slow=30))
        sma_med = daily_returns(bars, SmaCrossover(fast=20, slow=50))
        sma_slow = daily_returns(bars, SmaCrossover(fast=50, slow=200))
        bh_full = bars.set_index("ts")["close"].astype(float).pct_change()
        bh = bh_full.reindex(sma_med.index).rename("buy_and_hold")
        df = pd.concat([tom, sma_fast, sma_med, sma_slow, bh], axis=1).dropna()
        corr = df.corr()
        out[sym] = corr
        print(f"\n  {sym}")
        print(corr.round(3).to_string())
    return out


def main() -> None:
    symbols = ["AAPL", "EURUSD", "USDJPY", "GBPUSD"]

    full = table_full_sample(symbols)
    wf = table_walkforward(symbols)
    params = table_param_robust(symbols)
    regimes = table_regimes(symbols)
    corrs = table_correlation(symbols)

    # Dump JSON snapshot for the research note to embed.
    def row_to_dict(r: Row) -> dict[str, float | int | str]:
        return {
            "symbol": r.symbol,
            "label": r.label,
            "n_bars": r.n_bars,
            "cagr": r.cagr,
            "sharpe": r.sharpe,
            "sortino": r.sortino,
            "max_dd": r.max_dd,
            "calmar": r.calmar,
            "total_return": r.total_return,
        }

    snapshot = {
        "full_sample": [row_to_dict(r) for r in full],
        "walkforward": {s: [row_to_dict(r) for r in rs] for s, rs in wf.items()},
        "param_robustness": {
            s: {k: row_to_dict(v) for k, v in d.items()} for s, d in params.items()
        },
        "regimes": {
            s: {k: (row_to_dict(v) if v else None) for k, v in d.items()}
            for s, d in regimes.items()
        },
        "correlations": {s: c.round(4).to_dict() for s, c in corrs.items()},
    }
    out_path = OUT_DIR / "tom_backtest.json"
    out_path.write_text(json.dumps(snapshot, indent=2, default=str))
    print(f"\nSnapshot written to {out_path}")


if __name__ == "__main__":
    main()
