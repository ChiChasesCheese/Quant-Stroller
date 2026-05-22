"""TSMOM walk-forward validation on real data.

Runs ``TimeSeriesMomentum`` (Moskowitz-Ooi-Pedersen 2012, long-only,
vol-scaled) on:

  - **USEQ**   — SPY-equivalent US-market total-return index (primary
                 traditional-market anchor).
  - **EURUSD** — Major-pair forex (secondary traditional-market anchor).
  - **BTC**    — Crypto cross-check (NOT part of acceptance criteria —
                 listed for robustness only, per round 4 rules).
  - **ETH**    — Crypto cross-check (same caveat).

For each asset and each parameter set we report:

  - Full-sample Sharpe / Sortino / CAGR / MaxDD / Calmar (in-sample, IS).
  - 70/30 train/test OOS Sharpe.
  - 5-fold expanding walk-forward OOS Sharpe (the median is the headline).
  - Regime breakdown: 2020-2021, 2022, 2023-2025.
  - Parameter-stability table over ``lookback ∈ {189, 252, 315}`` and
    ``target_vol ∈ {0.10, 0.15, 0.20}`` — the neighbourhood test.
  - Buy-and-hold benchmark for context.

For diversification (acceptance criterion #2) we also output the daily-
return correlation of the USEQ TSMOM equity curve against a buy-and-hold
USEQ position (proxy for the "everything is long-bias" benchmark).

Fees: 5 bps per trade for US equity, 2 bps for forex, 10 bps for crypto.
These are conservative round-trip approximations including slippage.

Run:
    uv run python research/tsmom_backtest.py [--quick]
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# Allow running as ``uv run python research/tsmom_backtest.py``
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quant.backtest.metrics import compute_metrics
from quant.strategy.tsmom import TimeSeriesMomentum
from research.data_loader import (
    fetch_coin,
    fetch_eurusd,
    fetch_useq,
    slice_window,
)

# Backtest universe: (symbol_label, loader, fees_bps, periods_per_year,
#                    start, end, is_traditional)
UNIVERSE: list[tuple[str, str, float, int, str, str | None, bool]] = [
    ("USEQ", "useq", 5.0, 252, "2010-01-01", "2025-12-19", True),
    ("EURUSD", "eurusd", 2.0, 252, "2013-01-01", "2022-03-04", True),
    ("BTC", "btc", 10.0, 365, "2015-01-01", "2026-05-20", False),
    ("ETH", "eth", 10.0, 365, "2016-01-01", "2026-05-20", False),
]


def load_close(loader: str) -> pd.DataFrame:
    if loader == "useq":
        return fetch_useq()
    if loader == "eurusd":
        return fetch_eurusd()
    return fetch_coin(loader)


# ---------------------------------------------------------------------------
# Single-asset backtest using PortfolioStrategy + manual P&L (avoids the
# vectorbt portfolio engine's crypto-cash-share quirk on single-asset panels)
# ---------------------------------------------------------------------------


@dataclass
class RunResult:
    label: str
    equity: pd.Series
    weight: pd.Series
    sharpe: float
    sortino: float
    cagr: float
    max_drawdown: float
    calmar: float
    total_return: float

    @property
    def summary(self) -> dict[str, float]:
        return {
            "sharpe": self.sharpe,
            "sortino": self.sortino,
            "cagr": self.cagr,
            "max_dd": self.max_drawdown,
            "calmar": self.calmar,
            "total_return": self.total_return,
        }


def run_tsmom(
    bars: pd.DataFrame,
    label: str,
    fees_bps: float,
    periods_per_year: int,
    **strat_kwargs: object,
) -> RunResult:
    """Single-asset TSMOM backtest with simple manual P&L.

    Strategy decides ``w[t]`` from close[:t+1]; engine shifts w[t] by 1 day
    so trade fills at t+1's close. Returns at t+1 are (close[t+1]/close[t]-1).
    Per-bar fees: ``|delta_w| * fees_bps / 10_000``.

    This is the same accounting the PortfolioEngine performs, but transparent
    and dependency-free (vectorbt's group_by=True caching gets weird with a
    single-column portfolio).
    """
    close = bars.set_index("ts")["close"].astype(float)
    panel = close.to_frame(label)

    strat = TimeSeriesMomentum(periods_per_year=periods_per_year, **strat_kwargs)
    w_raw = strat.target_weights(panel)[label]
    # Causal: trade w[t] at bar t+1 → shift forward 1.
    w = w_raw.shift(1).fillna(0.0)

    rets = close.pct_change().fillna(0.0)
    gross = w * rets
    turnover = (w.diff().abs()).fillna(w.abs())
    fees = turnover * fees_bps / 10_000.0
    net = gross - fees
    equity = (1.0 + net).cumprod()
    m = compute_metrics(equity, periods_per_year=periods_per_year)
    return RunResult(
        label=label,
        equity=equity,
        weight=w,
        sharpe=m.sharpe,
        sortino=m.sortino,
        cagr=m.cagr,
        max_drawdown=m.max_drawdown,
        calmar=m.calmar,
        total_return=m.total_return,
    )


def buy_and_hold(bars: pd.DataFrame, periods_per_year: int) -> RunResult:
    close = bars.set_index("ts")["close"].astype(float)
    rets = close.pct_change().fillna(0.0)
    equity = (1.0 + rets).cumprod()
    m = compute_metrics(equity, periods_per_year=periods_per_year)
    return RunResult(
        label="buy_and_hold",
        equity=equity,
        weight=pd.Series(1.0, index=close.index),
        sharpe=m.sharpe,
        sortino=m.sortino,
        cagr=m.cagr,
        max_drawdown=m.max_drawdown,
        calmar=m.calmar,
        total_return=m.total_return,
    )


# ---------------------------------------------------------------------------
# Walk-forward harness
# ---------------------------------------------------------------------------


def split_70_30(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chronological 70/30 train/test split."""
    n = len(bars)
    cut = int(n * 0.7)
    return bars.iloc[:cut].reset_index(drop=True), bars.iloc[cut:].reset_index(drop=True)


def expanding_walk_forward(
    bars: pd.DataFrame,
    label: str,
    fees_bps: float,
    periods_per_year: int,
    n_folds: int = 5,
    min_train_frac: float = 0.4,
    **strat_kwargs: object,
) -> pd.DataFrame:
    """5-fold expanding walk-forward Sharpe.

    Splits the post-warmup region of the series into ``n_folds`` equal slices.
    Fold k uses ``[start, start + (min_train + k*step)]`` for training context
    (the strategy itself is parameter-free at runtime, but training the
    rolling stats requires this many bars), and ``[end_k, end_{k+1}]`` for
    OOS evaluation. Returns one row per fold with OOS Sharpe / CAGR.
    """
    n = len(bars)
    out: list[dict[str, float | str]] = []
    fold_len = int(n * (1 - min_train_frac) / n_folds)
    for k in range(n_folds):
        train_end = int(n * min_train_frac) + k * fold_len
        test_end = train_end + fold_len if k < n_folds - 1 else n
        if test_end - train_end < 30:
            continue
        # Use all prior bars as context (the strategy is stateless in its
        # parameters; the rolling windows naturally use the prior data).
        full_seg = bars.iloc[:test_end].reset_index(drop=True)
        res_full = run_tsmom(full_seg, label, fees_bps, periods_per_year, **strat_kwargs)
        oos_equity = res_full.equity.iloc[train_end:test_end]
        oos_returns = oos_equity.pct_change().dropna()
        if oos_returns.empty:
            continue
        sharpe = (
            oos_returns.mean() / oos_returns.std() * np.sqrt(periods_per_year)
            if oos_returns.std() > 0
            else 0.0
        )
        cum = (1 + oos_returns).prod()
        years = len(oos_equity) / periods_per_year
        cagr = (cum ** (1 / max(years, 1e-9))) - 1.0
        peak = oos_equity.cummax()
        dd = (oos_equity / peak - 1.0).min()
        out.append(
            {
                "fold": k,
                "oos_start": str(bars["ts"].iloc[train_end].date()),
                "oos_end": str(bars["ts"].iloc[test_end - 1].date()),
                "oos_sharpe": float(sharpe),
                "oos_cagr": float(cagr),
                "oos_max_dd": float(dd),
            }
        )
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------


def regime_breakdown(equity: pd.Series, periods_per_year: int) -> pd.DataFrame:
    """Per-regime Sharpe / CAGR / MaxDD for our standard regime list."""
    regimes = {
        "2018-2019 pre-COVID": ("2018-01-01", "2019-12-31"),
        "2020-2021 COVID bull": ("2020-01-01", "2021-12-31"),
        "2022 bear": ("2022-01-01", "2022-12-31"),
        "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
    }
    rows: list[dict[str, float | str]] = []
    for name, (s, e) in regimes.items():
        seg = equity[
            (equity.index >= pd.Timestamp(s, tz="UTC"))
            & (equity.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(seg) < 30:
            continue
        rets = seg.pct_change().dropna()
        sharpe = rets.mean() / rets.std() * np.sqrt(periods_per_year) if rets.std() > 0 else 0.0
        years = len(seg) / periods_per_year
        cum = (1 + rets).prod()
        cagr = cum ** (1 / max(years, 1e-9)) - 1.0
        peak = seg.cummax()
        dd = (seg / peak - 1.0).min()
        rows.append(
            {
                "regime": name,
                "sharpe": float(sharpe),
                "cagr": float(cagr),
                "max_dd": float(dd),
                "n_bars": len(seg),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Parameter stability — neighbour-of-default sweep
# ---------------------------------------------------------------------------


def param_neighbourhood(
    bars: pd.DataFrame,
    label: str,
    fees_bps: float,
    periods_per_year: int,
) -> pd.DataFrame:
    """Sharpe across a small neighbourhood of the literature defaults."""
    rows: list[dict[str, float]] = []
    for lookback in (189, 252, 315):
        for target_vol in (0.10, 0.15, 0.20):
            r = run_tsmom(
                bars,
                label,
                fees_bps,
                periods_per_year,
                lookback=lookback,
                skip=21,
                vol_window=60,
                target_vol=target_vol,
                rebalance_days=21,
            )
            rows.append(
                {
                    "lookback": float(lookback),
                    "target_vol": target_vol,
                    "sharpe": r.sharpe,
                    "cagr": r.cagr,
                    "max_dd": r.max_drawdown,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Correlation vs buy-and-hold (diversification proxy)
# ---------------------------------------------------------------------------


def correlation_to_bh(tsmom_equity: pd.Series, bars: pd.DataFrame) -> float:
    bh = bars.set_index("ts")["close"].pct_change()
    ts = tsmom_equity.pct_change()
    aligned = pd.concat([ts, bh], axis=1, join="inner").dropna()
    if len(aligned) < 30:
        return float("nan")
    return float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1]))


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------


def main(quick: bool = False) -> None:
    print("=" * 78)
    print("TSMOM (Moskowitz-Ooi-Pedersen 2012) — long-only, vol-scaled")
    print("Default parameters (no tuning): lookback=252, skip=21, vol_window=60,")
    print("                                target_vol=0.15, rebalance_days=21.")
    print("=" * 78)

    universe = UNIVERSE if not quick else UNIVERSE[:2]

    for label, loader, fees, ppy, start, end, is_trad in universe:
        print(
            f"\n{'#' * 70}\n# {label}  ({'TRADITIONAL' if is_trad else 'CRYPTO CROSS-CHECK'})\n{'#' * 70}"
        )
        bars_full = load_close(loader)
        bars = slice_window(bars_full, start, end)
        print(f"  bars: {len(bars)}  {bars['ts'].iloc[0].date()} → {bars['ts'].iloc[-1].date()}")

        # ----- 1. Full-sample headline -----
        full = run_tsmom(
            bars,
            label,
            fees,
            ppy,
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.15,
            rebalance_days=21,
        )
        bh = buy_and_hold(bars, ppy)
        print(f"\n  Full sample TSMOM:  {full.summary}")
        print(f"  Full sample B&H:    {bh.summary}")
        print(
            f"  Correlation TSMOM-vs-B&H daily returns: {correlation_to_bh(full.equity, bars):.3f}"
        )

        # ----- 2. 70/30 OOS -----
        train, test = split_70_30(bars)
        train_res = run_tsmom(
            train,
            label,
            fees,
            ppy,
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.15,
            rebalance_days=21,
        )
        test_res = run_tsmom(
            test,
            label,
            fees,
            ppy,
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.15,
            rebalance_days=21,
        )
        print(f"\n  70/30 split (train end = {train['ts'].iloc[-1].date()}):")
        print(
            f"    train sharpe = {train_res.sharpe:.2f}  cagr = {train_res.cagr:.2%}  dd = {train_res.max_drawdown:.2%}"
        )
        print(
            f"    test  sharpe = {test_res.sharpe:.2f}  cagr = {test_res.cagr:.2%}  dd = {test_res.max_drawdown:.2%}"
        )

        # ----- 3. 5-fold expanding walk-forward -----
        wf = expanding_walk_forward(
            bars,
            label,
            fees,
            ppy,
            n_folds=5,
            min_train_frac=0.4,
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.15,
            rebalance_days=21,
        )
        print("\n  5-fold expanding walk-forward:")
        print(wf.to_string(index=False))
        if not wf.empty:
            print(f"  median OOS Sharpe: {wf['oos_sharpe'].median():.2f}")
            print(f"  mean   OOS Sharpe: {wf['oos_sharpe'].mean():.2f}")

        # ----- 4. Regime breakdown -----
        rb = regime_breakdown(full.equity, ppy)
        print("\n  Regime breakdown:")
        print(rb.to_string(index=False))

        # ----- 5. Parameter stability -----
        ps = param_neighbourhood(bars, label, fees, ppy)
        print("\n  Parameter neighbourhood (Sharpe across lookback x target_vol):")
        pivot = ps.pivot(index="lookback", columns="target_vol", values="sharpe")
        print(pivot.to_string())
        best = ps["sharpe"].max()
        median = ps["sharpe"].median()
        # parameter-stability check: best vs median should be within 30%
        diff = (best - median) / abs(best) if best != 0 else 0.0
        print(
            f"  stability: best={best:.2f}, median={median:.2f}, "
            f"|best-median|/|best| = {diff:.1%}  "
            f"({'STABLE' if diff <= 0.30 else 'unstable'})"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--quick", action="store_true", help="skip crypto cross-check for fast iteration"
    )
    args = parser.parse_args()
    main(quick=args.quick)
