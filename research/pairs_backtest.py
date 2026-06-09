"""Validation harness for PairsCointegration.

Acceptance criteria (per task spec -- at least one must hold *on traditional
markets*; crypto results are robustness checks only):

  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Traditional-market validation:
  - SPY (SPDR S&P 500 ETF)  vs QQQ (Invesco NASDAQ-100 ETF)
  - Overlap window: 2010-01-04 -> 2019-10-04 (~9.75 years)
  - This window contains 2010 post-GFC recovery, 2011 EU debt crisis,
    2013 taper-tantrum, 2014 oil crash, 2015-16 China/oil scare,
    2017 melt-up, 2018 Feb & Q4 vol spikes, 2019 rate-cut rally.

Robustness market (crypto):
  - BTC vs ETH ratio pair, 2018-2026 (8 years)
  - Same strategy, different universe -- tests that the edge isn't a
    survivorship-bias artefact specific to US ETFs.

Usage::

    uv run python research/pairs_backtest.py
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

from data_loader import fetch_coin, fetch_qqq, fetch_spy, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs import PairsCointegration
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Lightweight long+short backtester for target-weight panels.
# vectorbt and BTEngine both support shorts in principle, but pairs needs an
# explicit, transparent harness so we can audit the signed P&L and apply
# the standardized fees / regime / OOS slicing the same way bb_reversion did.
# ---------------------------------------------------------------------------


def equity_curve_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Close-to-close P&L from a signed target-weight panel.

    Weights at bar t are interpreted as "decided at close of t, fills at
    close of t+1". We shift by 1 to enforce this. Per-bar return is
    sum(w_lag * pct_change) - fee * |delta w|.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share index")
    if not close.columns.equals(weights.columns):
        raise ValueError("close and weights must share columns")
    fee = fees_bps / 1e4
    w_exec = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * fee
    net = (pnl - cost).to_numpy()
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=close.index)


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_pairs(
    close: pd.DataFrame,
    strat: PairsCointegration,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = equity_curve_from_weights(close, w, fees_bps=fees_bps)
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
# Walk-forward OOS evaluation.
# Parameters are NOT tuned in-sample. The defaults (window=126, entry_z=2.0,
# exit_z=0.5, stop_z=4.0) come from Vidyamurthy 2004 / Avellaneda-Lee 2010,
# so the walk-forward is a regime-robustness check, not a hyperparameter
# search.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsCointegration],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut].copy()
    test = close.iloc[cut:].copy()
    return (
        run_pairs(train, make_strat(), fees_bps, ppy),
        run_pairs(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsCointegration],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b].copy()
        if len(sub) < 30:
            continue
        r = run_pairs(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep.
# Three axes:
#   - window (90 / 126 / 180 / 252)
#   - entry_z (1.5 / 2.0 / 2.5)
#   - keeping exit_z = 0.5, stop_z = 4.0 fixed at the literature centre
# We want OOS Sharpe to be relatively flat across this grid; per the task
# spec, the optimum vs neighbouring cells should be within 30 %.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    close: pd.DataFrame,
    asset_a: str,
    asset_b: str,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    rows = []
    for window in (90, 126, 180, 252):
        row: dict[str, float] = {"window": float(window)}
        for entry_z in (1.5, 2.0, 2.5):
            strat = PairsCointegration(
                asset_a=asset_a,
                asset_b=asset_b,
                window=window,
                entry_z=entry_z,
                exit_z=0.5,
                stop_z=4.0,
                coint_pvalue=0.10,
            )
            r = run_pairs(close, strat, fees_bps=fees_bps, ppy=ppy)
            row[f"entry_z={entry_z:g}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("window")


# ---------------------------------------------------------------------------
# Regime breakdown -- yearly slices over the SPY/QQQ window.
# ---------------------------------------------------------------------------

EQUITY_REGIMES = {
    "2010 post-GFC recovery": ("2010-01-01", "2010-12-31"),
    "2011 EU debt crisis": ("2011-01-01", "2011-12-31"),
    "2012-13 melt-up + taper": ("2012-01-01", "2013-12-31"),
    "2014-15 oil + China scare": ("2014-01-01", "2015-12-31"),
    "2016 election rally": ("2016-01-01", "2016-12-31"),
    "2017 low-vol melt-up": ("2017-01-01", "2017-12-31"),
    "2018 vol spikes (Feb & Q4)": ("2018-01-01", "2018-12-31"),
    "2019 rate-cut rally": ("2019-01-01", "2019-12-31"),
}

CRYPTO_REGIMES = {
    "2018 bear": ("2018-01-01", "2018-12-31"),
    "2019 recovery": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int, regimes: dict[str, tuple[str, str]]) -> pd.DataFrame:
    rows = []
    for name, (s, e) in regimes.items():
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
# Correlation vs existing strategies.
# Pairs is *market-neutral by construction*, so it should correlate near
# zero with the existing long-only momentum / trend strategies. We run
# SmaCrossover and a Donchian breakout on each leg of the pair separately
# and average their equity-curve returns to get a "trend baseline" on the
# same universe. The pairs equity curve must be near-uncorrelated to this
# baseline; if it isn't, our market-neutral claim is broken.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout on a single-asset bar frame."""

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


def single_asset_equity(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Run a single-asset Strategy and return its equity curve."""
    sig = strat.signals(bars)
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
    turnover = np.empty(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver helpers.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def build_close_panel(
    bars_a: pd.DataFrame, name_a: str, bars_b: pd.DataFrame, name_b: str
) -> pd.DataFrame:
    a = bars_a.set_index("ts")["close"].astype(float).rename(name_a)
    b = bars_b.set_index("ts")["close"].astype(float).rename(name_b)
    panel = pd.concat([a, b], axis=1, join="inner").sort_index()
    return panel


def baseline_curves_on_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
) -> dict[str, pd.Series]:
    """Run baseline trend strategies on each leg and return their equity curves.

    We want to check that pairs' returns don't correlate with simple
    trend / momentum baselines run on the SAME UNIVERSE.
    """
    sma_a = single_asset_equity(bars_a, SmaCrossover(fast=20, slow=50), fees_bps)
    sma_b = single_asset_equity(bars_b, SmaCrossover(fast=20, slow=50), fees_bps)
    don_a = single_asset_equity(
        bars_a, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps
    )
    don_b = single_asset_equity(
        bars_b, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps
    )
    bbr_a = single_asset_equity(
        bars_a, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps
    )
    bbr_b = single_asset_equity(
        bars_b, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps
    )
    # Equal-weight composite of both legs for each baseline.
    sma_combo = (sma_a / sma_a.iloc[0] + sma_b / sma_b.iloc[0]) / 2
    don_combo = (don_a / don_a.iloc[0] + don_b / don_b.iloc[0]) / 2
    bbr_combo = (bbr_a / bbr_a.iloc[0] + bbr_b / bbr_b.iloc[0]) / 2
    # Buy-and-hold composite of the pair.
    bh = (
        bars_a.set_index("ts")["close"] / bars_a["close"].iloc[0]
        + bars_b.set_index("ts")["close"] / bars_b["close"].iloc[0]
    ) / 2
    return {
        "SmaCombo": sma_combo,
        "DonchianCombo": don_combo,
        "BBRevCombo": bbr_combo,
        "BuyHold": bh,
    }


# ---------------------------------------------------------------------------


def evaluate_pair(
    label: str,
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    name_a: str,
    name_b: str,
    fees_bps: float,
    ppy: int,
    regimes: dict[str, tuple[str, str]],
) -> dict[str, object]:
    """Run the full validation suite on one pair."""
    print(
        f"\n[{label}]  n_a={len(bars_a)}  n_b={len(bars_b)}  "
        f"a_range={bars_a.ts.iloc[0].date()}->{bars_a.ts.iloc[-1].date()}  "
        f"b_range={bars_b.ts.iloc[0].date()}->{bars_b.ts.iloc[-1].date()}"
    )
    close = build_close_panel(bars_a, name_a, bars_b, name_b)
    print(
        f"  intersected close panel:  {len(close)} bars  "
        f"({close.index[0].date()}->{close.index[-1].date()})"
    )

    # Defaults (literature, not tuned).
    base = PairsCointegration(
        asset_a=name_a,
        asset_b=name_b,
        window=126,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=4.0,
        gross=1.0,
        coint_pvalue=0.10,
    )
    full = run_pairs(close, base, fees_bps=fees_bps, ppy=ppy)
    print(
        f"  full-sample Pairs(126/2.0/0.5/4.0):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        close,
        lambda: PairsCointegration(
            asset_a=name_a,
            asset_b=name_b,
            window=126,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            gross=1.0,
            coint_pvalue=0.10,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(
        f"                       OOS CAGR={test.cagr:6.2%}, "
        f"OOS MaxDD={test.max_dd:6.2%}, OOS Sortino={test.sortino:5.2f}"
    )

    folds = expanding_walk_forward(
        close,
        lambda: PairsCointegration(
            asset_a=name_a,
            asset_b=name_b,
            window=126,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            gross=1.0,
            coint_pvalue=0.10,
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

    grid = param_grid_sharpe(close, name_a, name_b, fees_bps=fees_bps, ppy=ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    centre = float(grid.loc[126, "entry_z=2"]) if 126 in grid.index else g_mean
    neighbours = [float(v) for v in grid.values.flatten() if np.isfinite(v)]
    span_pct = (
        (max(neighbours) - min(neighbours)) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    )
    print(
        f"  param-grid Sharpe (4x3):  "
        f"min={g_min:5.2f}  centre(w=126,e=2.0)={centre:5.2f}  "
        f"max={g_max:5.2f}  span={span_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes_df = regime_breakdown(full.equity, ppy, regimes)
    print("  regime breakdown (full sample, default params):")
    print(regimes_df.round(3).to_string())

    # Correlation vs trend baselines on the same universe.
    baselines = baseline_curves_on_pair(bars_a, bars_b, fees_bps=fees_bps)
    curves = {"Pairs": full.equity, **baselines}
    corr = returns_corr_matrix(curves)
    print("  daily-return correlation:")
    print(corr.round(3).to_string())
    avg_corr = corr.loc["Pairs", ["SmaCombo", "DonchianCombo", "BBRevCombo"]].abs().mean()
    print(f"  |corr|_avg(Pairs, SmaCombo, DonchianCombo, BBRevCombo) = {avg_corr:.3f}")

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes_df,
        "corr": corr,
        "avg_corr": float(avg_corr),
    }


def main() -> None:
    # -----------------------  Primary validation: SPY vs QQQ  -----------------------
    header(
        "PRIMARY: SPY (SPDR S&P 500 ETF) vs QQQ (Invesco NASDAQ-100 ETF)\n"
        "Window 2010-01-04 -> 2019-10-04  |  fees=5 bps  |  ppy=252"
    )
    spy = slice_window(fetch_spy(), "2010-01-04", "2019-10-04")
    qqq = slice_window(fetch_qqq(), "2010-01-04", "2019-10-04")
    res_spyqqq = evaluate_pair(
        "SPY-QQQ",
        spy,
        qqq,
        name_a="SPY",
        name_b="QQQ",
        fees_bps=5.0,
        ppy=252,
        regimes=EQUITY_REGIMES,
    )

    # -----------------------  Robustness: BTC vs ETH  -----------------------
    header(
        "ROBUSTNESS: BTC vs ETH (crypto cross-validation -- not for acceptance)\n"
        "Window 2018-01-01 -> 2026-04-30  |  fees=10 bps  |  ppy=365"
    )
    btc = slice_window(fetch_coin("btc"), "2018-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2018-01-01", "2026-04-30")
    res_btceth = evaluate_pair(
        "BTC-ETH",
        btc,
        eth,
        name_a="BTC",
        name_b="ETH",
        fees_bps=10.0,
        ppy=365,
        regimes=CRYPTO_REGIMES,
    )

    # -----------------------  Acceptance summary  -----------------------
    header("ACCEPTANCE CRITERIA SUMMARY")
    print(
        "Per task: at least one criterion must be met *on traditional markets* "
        "(SPY-QQQ).\nCrypto results (BTC-ETH) are supplementary robustness "
        "evidence only.\n"
    )
    for r in (res_spyqqq, res_btceth):
        oos = r["test"]
        avg_c = r["avg_corr"]
        folds = r["folds"]
        print(
            f"  {r['label']:8s}: "
            f"OOS Sharpe={oos.sharpe:+.2f}  "
            f"OOS MaxDD={oos.max_dd:+.2%}  "
            f"|corr|_avg={avg_c:.3f}  "
            f"folds pos={(folds['sharpe'] > 0).sum()}/{len(folds)}  "
            f"mean fold Sharpe={folds['sharpe'].mean():+.2f}"
        )


if __name__ == "__main__":
    main()
