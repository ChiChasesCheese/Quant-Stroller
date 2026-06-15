"""Validation harness for CointPairs: walk-forward OOS on traditional markets,
parameter stability, regime breakdown, correlation against existing trend /
mean-reversion strategies, and (as supplementary evidence only) a single
crypto cross-check.

The CLAUDE.md task spec demands that acceptance be decided on **traditional**
market results — US equity / FX / commodities — with crypto allowed only as
robustness evidence. The sandbox blocks yfinance / ccxt; the data we can pull
from GitHub-hosted public datasets, all daily through ~2026-06, is:

    Primary pair  : WTI vs Brent crude oil          (1990-01 → 2026-06)
    Secondary FX  : USD/GBP vs USD/EUR               (1999-01 → 2026-05)

Both are textbook cointegrated pairs (substitutable crude grades / closely-
linked European currencies, sharing the same trade-and-monetary-policy
factor). Neither has meaningful net beta to broad equity — a clean stat-arb
diversifier on top of the directional / mean-reversion strategies already
in the repo.

Usage::

    uv run python research/coint_pairs_backtest.py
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
    fetch_brent,
    fetch_coin,
    fetch_fx,
    fetch_wti,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.coint_pairs import CointPairs
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.trend_following import TrendFollowing

# ---------------------------------------------------------------------------
# Local long-short P&L engine.
#
# The repo's PortfolioEngine wraps vectorbt with cash_sharing+group_by, which
# is built for long-only target-weight rebalancing. A dollar-neutral stat-arb
# breaks several of those assumptions (negative weights, gross > 1 of net=0,
# leg-by-leg execution). For correctness, we run our own simple P&L: weights
# at bar t execute at close of t+1 (causal shift), arithmetic returns are
# accumulated, fees applied to the L1 change in weight per asset.
#
# This is the exact same construction as ``equity_curve_from_signal`` in
# bb_reversion_backtest.py, generalised to a (ts x asset) weight matrix.
# ---------------------------------------------------------------------------


def equity_curve_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Sum the per-asset (weight x forward-return) contributions, less fees."""
    if not close.index.equals(weights.index):
        raise ValueError("close / weights index mismatch")
    if list(close.columns) != list(weights.columns):
        raise ValueError("close / weights columns mismatch")
    # Causal exec: weight decided at t executes at t+1.
    w_exec = weights.shift(1).fillna(0.0)
    # ffill close to keep returns well-defined across NaN data gaps; this
    # produces zero return on the gap, which is correct (no trade fired).
    rets = close.ffill().pct_change().fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    # Fees on each leg's L1 turnover.
    fee = fees_bps / 1e4
    turnover = w_exec.diff().abs().sum(axis=1).fillna(w_exec.iloc[0].abs().sum())
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * (1.0 + net).cumprod()
    return eq


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run(
    panel: pd.DataFrame,
    strat: CointPairs,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(panel)
    eq = equity_curve_from_weights(panel, w, fees_bps)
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
#
# CointPairs has fixed literature-default parameters (entry_z=2.0 is from
# Gatev et al. 2006; formation_window=252 is the standard one-year lookback;
# z_window=60 ≈ 3 months is the canonical short window). We do NOT tune any
# of these in-sample. Walk-forward here proves stability across non-
# overlapping periods, not parameter robustness — which gets its own sweep
# section below.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    panel: pd.DataFrame,
    make_strat: Callable[[], CointPairs],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(panel)
    cut = int(n * train_frac)
    train = panel.iloc[:cut].copy()
    test = panel.iloc[cut:].copy()
    return run(train, make_strat(), fees_bps, ppy), run(test, make_strat(), fees_bps, ppy)


def expanding_walk_forward(
    panel: pd.DataFrame,
    make_strat: Callable[[], CointPairs],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 504,
) -> pd.DataFrame:
    n = len(panel)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        # Each fold trains on bars [0:a) and tests on bars [a:b).
        # Because CointPairs has no in-sample tuning, "train" here is
        # purely for the rolling stats warmup; only the [a:b) slice
        # contributes to the OOS report.
        sub = panel.iloc[:b].copy()
        r = run(sub, make_strat(), fees_bps, ppy)
        oos_eq = r.equity.iloc[a:]
        m = compute_metrics(oos_eq, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": panel.index[a].date(),
                "end": panel.index[b - 1].date(),
                "n": int(b - a),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter sweep — 3x3 around literature centre. Sharpe must be stable
# across neighbours (max - min within ~30% of mean of central neighbourhood)
# per the task spec.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    panel: pd.DataFrame,
    asset_y: str,
    asset_x: str,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    entry_grid = [1.5, 2.0, 2.5]
    z_window_grid = [40, 60, 90]
    out = []
    for ez in entry_grid:
        row: dict[str, float] = {"entry_z": ez}
        for zw in z_window_grid:
            strat = CointPairs(
                asset_y=asset_y,
                asset_x=asset_x,
                formation_window=252,
                z_window=zw,
                entry_z=ez,
                exit_z=0.5,
                stop_z=4.0,
                min_r2=0.6,
            )
            r = run(panel, strat, fees_bps, ppy)
            row[f"zw_{zw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("entry_z")


# ---------------------------------------------------------------------------
# Regime breakdown — 2020-2021 (COVID + bull), 2022 (hike bear), 2023-2025.
# Stat-arb is supposed to be regime-agnostic; we test that explicitly.
# ---------------------------------------------------------------------------

REGIMES = {
    "pre-2020 (long-run)": ("1990-01-01", "2019-12-31"),
    "2020-2021 (COVID + bull)": ("2020-01-01", "2021-12-31"),
    "2022 (Fed hikes / bear)": ("2022-01-01", "2022-12-31"),
    "2023-2025 (recovery + rally)": ("2023-01-01", "2025-12-31"),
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
# Correlation against existing strategies.
# We run BB reversion, SMA crossover and Donchian trend on each individual
# leg (Y and X) and average their returns, giving a "single-asset directional"
# benchmark return series per pair. Then correlate against the spread
# strategy's returns. Low correlation here is the entire diversification thesis.
# ---------------------------------------------------------------------------


def directional_baseline_returns(
    panel: pd.DataFrame,
    fees_bps: float,
) -> pd.DataFrame:
    """Run Donchian / SMA / BB reversion on each leg, return per-strategy
    daily returns (averaged across the two legs)."""
    from quant.strategy.base import Strategy as _Strat

    def single_asset_eq(strat: _Strat, bars: pd.DataFrame) -> pd.Series:
        sig = strat.signals(bars)
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)
        long_e = sig.long_entries.reset_index(drop=True).astype(bool)
        long_x = sig.long_exits.reset_index(drop=True).astype(bool)
        state = np.zeros(n, dtype=float)
        cur = 0.0
        for t in range(n):
            if long_e.iloc[t]:
                cur = 1.0
            elif long_x.iloc[t]:
                cur = 0.0
            state[t] = cur
        weight = np.empty(n, dtype=float)
        weight[0] = 0.0
        weight[1:] = state[:-1]
        rets = close.pct_change().fillna(0.0).to_numpy()
        pnl = weight * rets
        turnover = np.zeros(n)
        turnover[1:] = np.abs(np.diff(weight))
        cost = turnover * fees_bps / 1e4
        return pd.Series(pnl - cost, index=bars["ts"].reset_index(drop=True), name="ret")

    out = {}
    for label, make in {
        "BBReversion": lambda: BBReversion(
            bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10
        ),
        "SmaCrossover": lambda: SmaCrossover(fast=20, slow=50),
        "Donchian": lambda: _SingleAssetDonchian(20, 10),
    }.items():
        leg_rets = []
        for col in panel.columns:
            bars = pd.DataFrame(
                {
                    "ts": panel.index,
                    "open": panel[col],
                    "high": panel[col],
                    "low": panel[col],
                    "close": panel[col],
                    "volume": 0.0,
                }
            ).reset_index(drop=True)
            leg_rets.append(single_asset_eq(make(), bars).reset_index(drop=True))
        # average across legs (equal capital allocation)
        avg = pd.concat(leg_rets, axis=1).mean(axis=1)
        avg.index = panel.index
        out[label] = avg
    return pd.DataFrame(out)


class _SingleAssetDonchian:
    """Thin adapter wrapping TrendFollowing's logic for a 1-asset bar frame."""

    def __init__(self, entry_lookback: int = 20, exit_lookback: int = 10) -> None:
        self.entry_lookback = entry_lookback
        self.exit_lookback = exit_lookback
        self.name = f"donchian_{entry_lookback}_{exit_lookback}"
        # Take a no-op handle so the import isn't dead (sanity-check that
        # the TrendFollowing class we cite in the strategy docstring exists).
        _ = TrendFollowing

    def signals(self, bars: pd.DataFrame) -> object:
        from quant.strategy.base import Signal

        close = bars["close"].astype(float).reset_index(drop=True)
        roll_hi = close.rolling(self.entry_lookback).max().shift(1)
        roll_lo = close.rolling(self.exit_lookback).min().shift(1)
        entry = (close > roll_hi).fillna(False)
        exit_ = (close < roll_lo).fillna(False)
        return Signal(
            long_entries=entry.reset_index(drop=True),
            long_exits=exit_.reset_index(drop=True),
        )


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    panel: pd.DataFrame,
    asset_y: str,
    asset_x: str,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  pair=({asset_y}, {asset_x})  rows={len(panel)}  "
        f"range={panel.index[0].date()}->{panel.index[-1].date()}"
    )

    base = CointPairs(
        asset_y=asset_y,
        asset_x=asset_x,
        formation_window=252,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=4.0,
        min_r2=0.6,
    )
    full = run(panel, base, fees_bps, ppy)
    print(
        f"  full-sample CointPairs(f252/z60/e2.0/x0.5/s4.0):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        panel,
        lambda: CointPairs(
            asset_y=asset_y,
            asset_x=asset_x,
            formation_window=252,
            z_window=60,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            min_r2=0.6,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        panel,
        lambda: CointPairs(
            asset_y=asset_y,
            asset_x=asset_x,
            formation_window=252,
            z_window=60,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            min_r2=0.6,
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=504,
    )
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(panel, asset_y, asset_x, fees_bps, ppy)
    gmin, gmax = grid.values.min(), grid.values.max()
    gmean = grid.values.mean()
    spread = (gmax - gmin) / abs(gmean) * 100 if gmean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (3x3):  min={gmin:5.2f}  mean={gmean:5.2f}  "
        f"max={gmax:5.2f}  spread={spread:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # ---- correlation against directional strategies on the same data ----
    base_rets = directional_baseline_returns(panel, fees_bps)
    spread_rets = full.equity.pct_change().rename("CointPairs")
    rets = pd.concat([spread_rets, base_rets], axis=1).dropna()
    if len(rets) > 50:
        corr = rets.corr().loc["CointPairs"].drop("CointPairs")
        print("  daily-return correlation vs directional baselines:")
        for k, v in corr.items():
            print(f"    {k:14s}: {v:+.3f}")
        avg_abs_corr = corr.abs().mean()
        print(f"  |corr|_avg = {avg_abs_corr:.3f}")
    else:
        avg_abs_corr = float("nan")

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "avg_abs_corr": avg_abs_corr,
    }


def build_pair_panel(
    df_y: pd.DataFrame, df_x: pd.DataFrame, name_y: str, name_x: str
) -> pd.DataFrame:
    """Inner-join two (ts, close) frames into a wide close panel."""
    y = df_y.set_index("ts")["close"].rename(name_y)
    x = df_x.set_index("ts")["close"].rename(name_x)
    return pd.concat([y, x], axis=1, join="inner").sort_index().dropna()


def main() -> None:
    # ------------------------------------------------------------------
    # 1. Primary traditional-market pair: WTI vs Brent crude oil.
    # ------------------------------------------------------------------
    wti = fetch_wti()
    brent = fetch_brent()
    oil_panel = build_pair_panel(wti, brent, "WTI", "BRENT")
    oil_panel = oil_panel[oil_panel.index >= pd.Timestamp("1990-01-01", tz="UTC")]
    header("WTI vs BRENT (crude oil) / fees=5 bps / 252 ppy")
    oil_res = evaluate("WTI/BRENT", oil_panel, "WTI", "BRENT", fees_bps=5.0, ppy=252)

    # ------------------------------------------------------------------
    # 2. Secondary traditional-market pair: GBPUSD vs EURUSD.
    #    Both quoted as foreign-currency-per-USD by the source. The two
    #    are highly cointegrated: the UK and the Eurozone share most of
    #    the same trade, monetary-policy, and risk-sentiment shocks (the
    #    UK economy is, despite Brexit, deeply linked to its largest
    #    trading bloc). Trade fees on a retail FX broker round-trip are
    #    ~2-3 bps. Sample starts 1999-01 — the Euro's birth — and runs
    #    through 2026-05.
    # ------------------------------------------------------------------
    gbp = fetch_fx("United Kingdom")
    eur = fetch_fx("Euro")
    fx_panel = build_pair_panel(gbp, eur, "GBP", "EUR")
    fx_panel = fx_panel[fx_panel.index >= pd.Timestamp("1999-01-01", tz="UTC")]
    header("USD/GBP vs USD/EUR (FX) / fees=2 bps / 252 ppy")
    fx_res = evaluate("GBP/EUR", fx_panel, "GBP", "EUR", fees_bps=2.0, ppy=252)

    # ------------------------------------------------------------------
    # 3. Supplementary CRYPTO cross-check. NOT part of acceptance — the
    #    task spec specifies that only traditional-market results count
    #    toward accept/reject. Crypto is reported here only as evidence
    #    that the strategy works on a third, structurally different,
    #    cointegrated pair (BTC and ETH share most of the crypto-macro
    #    factor and trade on the same 24/7 calendar).
    # ------------------------------------------------------------------
    try:
        btc = slice_window(fetch_coin("btc"), "2017-01-01", "2026-04-30")
        eth = slice_window(fetch_coin("eth"), "2017-01-01", "2026-04-30")
        crypto_panel = build_pair_panel(btc, eth, "BTC", "ETH")
        header("BTC vs ETH (crypto, robustness only) / fees=10 bps / 365 ppy")
        crypto_res = evaluate("BTC/ETH", crypto_panel, "BTC", "ETH", fees_bps=10.0, ppy=365)
    except Exception as ex:
        print(f"crypto check skipped: {ex}")
        crypto_res = None

    # ------------------------------------------------------------------
    # Acceptance summary — TRADITIONAL pairs only.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only)")
    for r in (oil_res, fx_res):
        full = r["full"]  # type: ignore[index]
        test = r["test"]  # type: ignore[index]
        avg_corr = r["avg_abs_corr"]  # type: ignore[index]
        print(
            f"  {r['label']:10s}: "
            f"OOS Sharpe={test.sharpe:+.2f}  "  # type: ignore[attr-defined]
            f"OOS MaxDD={test.max_dd:+.2%}  "  # type: ignore[attr-defined]
            f"full Sharpe={full.sharpe:+.2f}  "  # type: ignore[attr-defined]
            f"|corr|_avg={avg_corr:.3f}"
        )
    if crypto_res is not None:
        print("\n  --- supplementary, not part of acceptance ---")
        r = crypto_res
        full = r["full"]  # type: ignore[index]
        test = r["test"]  # type: ignore[index]
        avg_corr = r["avg_abs_corr"]  # type: ignore[index]
        print(
            f"  {r['label']:10s}: "
            f"OOS Sharpe={test.sharpe:+.2f}  "  # type: ignore[attr-defined]
            f"OOS MaxDD={test.max_dd:+.2%}  "  # type: ignore[attr-defined]
            f"full Sharpe={full.sharpe:+.2f}  "  # type: ignore[attr-defined]
            f"|corr|_avg={avg_corr:.3f}"
        )


if __name__ == "__main__":
    main()
