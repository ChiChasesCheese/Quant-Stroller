"""Validation harness for PairsRotation: walk-forward OOS, parameter
stability, regime breakdown, correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold on
the *traditional-market* leg of the evaluation; crypto figures appear
below as a robustness check, never as the basis for accept/reject):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-return correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Universe (traditional market):
    AUD/NZD pair (commodity-bloc cointegration)
    NOK/SEK pair (Nordic-bloc cointegration)
    CAD/AUD pair (commodity-bloc, secondary)

Universe (crypto cross-check, non-deciding):
    BTC/ETH pair (crypto majors)

Usage::

    uv run python research/pairs_rotation_backtest.py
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

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_rotation import PairsRotation
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Lightweight 2-asset target-weight backtester. Avoiding vectorbt for tight
# inner loops over (param x pair x window). Causal: weights at t are based
# on close history through t, executed at close of t+1.
# ---------------------------------------------------------------------------


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    avg_n_pos: float  # average bars in a position (1 - cash %)


def equity_curve_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Discrete-time portfolio P&L on a 2+-asset target-weight panel.

    Conventions:
      - weights[t] is decided at close of t-1 and executed at close of t
        (single-bar lag, applied here as ``shift(1)``).
      - Per-trade fee in bps applied to the absolute change in each
        column. Buying or selling each pays the fee.
      - close[t] is forward-filled across NaNs (e.g. holidays where one
        currency printed but the other didn't); no trade fires on a NaN
        return so missing-bar exposure is handled cleanly.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not close.columns.equals(weights.columns):
        raise ValueError("close and weights must have matching columns")

    close_f = close.ffill()
    rets = close_f.pct_change().fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    fee = fees_bps / 1e4
    turnover = (w_exec.diff().abs()).fillna(0.0).sum(axis=1)
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * (1.0 + net).cumprod()
    eq.index.name = None
    return eq


def run(
    close: pd.DataFrame,
    strat: PairsRotation,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = equity_curve_from_weights(close, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    avg_pos = float((w.sum(axis=1) > 0).mean())
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        avg_n_pos=avg_pos,
    )


# ---------------------------------------------------------------------------
# Walk-forward / OOS evaluation. The PairsRotation default parameter set
# (252-day OLS, 60-day z-window, entry 2.0, exit 0.5, max_hold 60) is
# fixed at standard pairs-trading literature values. We do not tune any
# parameter on the train cut. Walk-forward exists to demonstrate
# regime-stability of an *un-tuned* strategy, not to chase a peak.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsRotation],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        run(train, make_strat(), fees_bps, ppy),
        run(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsRotation],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "tot_ret": r.total_return,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep across the literature-default neighbourhood.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    close: pd.DataFrame, fees_bps: float, ppy: int, leg_a: str, leg_b: str
) -> pd.DataFrame:
    z_grid = [30, 45, 60, 90, 120]
    entry_grid = [1.5, 2.0, 2.5]
    rows = []
    for zw in z_grid:
        row: dict[str, float] = {"z_window": float(zw)}
        for ez in entry_grid:
            strat = PairsRotation(
                beta_window=252,
                z_window=zw,
                entry_z=ez,
                exit_z=0.5,
                max_hold=60,
                leg_a_col=leg_a,
                leg_b_col=leg_b,
            )
            r = run(close, strat, fees_bps, ppy)
            row[f"entry_{ez:g}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("z_window")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reopening": ("2021-01-01", "2021-12-31"),
    "2022 hike cycle / bear": ("2022-01-01", "2022-12-31"),
    "2023 disinflation": ("2023-01-01", "2023-12-31"),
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
# Correlation against existing strategies. To make apples-to-apples
# comparisons, we run single-asset baselines (SmaCrossover and BBReversion)
# on the same individual currency *and* compute the buy-and-hold return
# of leg A. The pairs strategy's daily return series is what we ultimately
# correlate.
# ---------------------------------------------------------------------------


def _single_asset_bars(close_series: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": close_series.index,
            "open": close_series.to_numpy(),
            "high": close_series.to_numpy(),
            "low": close_series.to_numpy(),
            "close": close_series.to_numpy(),
            "volume": 0.0,
        }
    ).reset_index(drop=True)


def _equity_from_signal(bars: pd.DataFrame, sig, fees_bps: float) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    le = sig.long_entries.reset_index(drop=True).astype(bool)
    lx = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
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
    eq = 10_000.0 * np.cumprod(1.0 + (pnl - cost))
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def make_pair_close(a: pd.DataFrame, b: pd.DataFrame, leg_a: str, leg_b: str) -> pd.DataFrame:
    """Inner-join two single-asset bar frames into a 2-column close panel.

    A pair backtest only fires on bars where *both* legs have a print —
    in FX, US holidays cause one currency to publish without the other.
    Inner-join is conservative: never invent prices.
    """
    a2 = a.set_index("ts")["close"].rename(leg_a)
    b2 = b.set_index("ts")["close"].rename(leg_b)
    df = pd.concat([a2, b2], axis=1, join="inner").dropna()
    df.columns = [leg_a, leg_b]
    return df


def evaluate_pair(
    label: str,
    leg_a: str,
    leg_b: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(close)}  range={close.index[0].date()}->{close.index[-1].date()}"
    )

    base = PairsRotation(
        beta_window=252,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        max_hold=60,
        leg_a_col=leg_a,
        leg_b_col=leg_b,
    )
    full = run(close, base, fees_bps, ppy)
    print(
        f"  full-sample PairsRotation(beta252/z60/2.0-0.5/h60):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"InMarket={full.avg_n_pos:.1%}"
    )

    train, test = walk_forward_oos(
        close,
        lambda: PairsRotation(
            beta_window=252,
            z_window=60,
            entry_z=2.0,
            exit_z=0.5,
            max_hold=60,
            leg_a_col=leg_a,
            leg_b_col=leg_b,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        close,
        lambda: PairsRotation(
            beta_window=252,
            z_window=60,
            entry_z=2.0,
            exit_z=0.5,
            max_hold=60,
            leg_a_col=leg_a,
            leg_b_col=leg_b,
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():+.2f}, median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy, leg_a, leg_b)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (5x3):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # Correlation against alternative strategies on leg-A as a single asset.
    leg_a_bars = _single_asset_bars(close[leg_a])
    sma = _equity_from_signal(
        leg_a_bars, SmaCrossover(fast=20, slow=50).signals(leg_a_bars), fees_bps
    )
    bbr = _equity_from_signal(
        leg_a_bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10).signals(
            leg_a_bars
        ),
        fees_bps,
    )
    bh_a = (close[leg_a] / close[leg_a].iloc[0]) * 10_000.0
    bh_b = (close[leg_b] / close[leg_b].iloc[0]) * 10_000.0

    corr = returns_corr_matrix(
        {
            "PairsRotation": full.equity,
            "SmaCrossover": sma,
            "BBReversion": bbr,
            f"BuyHold_{leg_a}": bh_a,
            f"BuyHold_{leg_b}": bh_b,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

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
    aud = slice_window(fetch_fx("AUD"), "2010-01-01", "2026-04-30")
    nzd = slice_window(fetch_fx("NZD"), "2010-01-01", "2026-04-30")
    nok = slice_window(fetch_fx("NOK"), "2010-01-01", "2026-04-30")
    sek = slice_window(fetch_fx("SEK"), "2010-01-01", "2026-04-30")
    cad = slice_window(fetch_fx("CAD"), "2010-01-01", "2026-04-30")

    aud_nzd = make_pair_close(aud, nzd, "AUD", "NZD")
    nok_sek = make_pair_close(nok, sek, "NOK", "SEK")
    cad_aud = make_pair_close(cad, aud, "CAD", "AUD")

    header("AUD/NZD (FX commodity-bloc) / 2010-2026 / fees=2 bps / 252 ppy")
    aud_nzd_res = evaluate_pair("AUD/NZD", "AUD", "NZD", aud_nzd, fees_bps=2.0, ppy=252)

    header("NOK/SEK (FX Nordic-bloc) / 2010-2026 / fees=2 bps / 252 ppy")
    nok_sek_res = evaluate_pair("NOK/SEK", "NOK", "SEK", nok_sek, fees_bps=2.0, ppy=252)

    header("CAD/AUD (FX commodity-bloc, secondary) / 2010-2026 / fees=2 bps / 252 ppy")
    cad_aud_res = evaluate_pair("CAD/AUD", "CAD", "AUD", cad_aud, fees_bps=2.0, ppy=252)

    # Crypto cross-check (NOT used for accept/reject; appears in research note as
    # robustness evidence only).
    btc = slice_window(fetch_coin("btc"), "2018-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2018-01-01", "2026-04-30")
    btc_eth = make_pair_close(btc, eth, "BTC", "ETH")
    header("BTC/ETH (CRYPTO CROSS-CHECK ONLY) / 2018-2026 / fees=10 bps / 365 ppy")
    btc_eth_res = evaluate_pair("BTC/ETH", "BTC", "ETH", btc_eth, fees_bps=10.0, ppy=365)

    # ----------------------------------------------------------------
    # Aggregate scoring (traditional-market criteria only)
    # ----------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional market)")
    for r in (aud_nzd_res, nok_sek_res, cad_aud_res):
        avg_corr = (
            r["corr"]
            .loc[
                "PairsRotation",  # type: ignore[index]
                ["SmaCrossover", "BBReversion"],
            ]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        full_dd = r["full"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:8s}: full Sharpe={full_sharpe:+.2f} "
            f"OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  full MaxDD={full_dd:+.2%}  "
            f"|corr w/ baselines|_avg={avg_corr:.2f}"
        )
    print("\n  CRYPTO (robustness only — not part of accept/reject):")
    r = btc_eth_res
    avg_corr = (
        r["corr"]
        .loc[
            "PairsRotation",  # type: ignore[index]
            ["SmaCrossover", "BBReversion"],
        ]
        .abs()
        .mean()
    )
    print(
        f"  {r['label']:8s}: full Sharpe={r['full'].sharpe:+.2f}  "  # type: ignore[attr-defined]
        f"OOS Sharpe={r['test'].sharpe:+.2f}  "  # type: ignore[attr-defined]
        f"OOS MaxDD={r['test'].max_dd:+.2%}  "  # type: ignore[attr-defined]
        f"|corr w/ baselines|_avg={avg_corr:.2f}"
    )


if __name__ == "__main__":
    main()
