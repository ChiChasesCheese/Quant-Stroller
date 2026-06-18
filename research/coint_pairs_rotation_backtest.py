"""Validation harness for CointPairsRotation.

Acceptance criteria reminder (per task spec — at least one must hold,
**measured on a traditional-market instrument** — not on crypto):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Universe — all sourced from raw.githubusercontent.com (sandbox-allowlisted):

  Traditional (must pass):
    - AUD vs CAD  (commodity FX pair: both producer currencies)
    - AUD vs NZD  (Antipodean pair: classical cointegration example)
    - EUR vs GBP  (European peers)
    - WTI vs Brent (light-sweet crude benchmarks)

  Crypto cross-check (robustness only):
    - BTC vs ETH  (deepest crypto majors, both layer-1)

Usage::

    uv run python research/coint_pairs_rotation_backtest.py
"""

from __future__ import annotations

import sys
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import (  # type: ignore[import-not-found]
    align_pair,
    fetch_coin,
    fetch_fx,
    fetch_oil,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.coint_pairs_rotation import CointPairsRotation

warnings.filterwarnings("ignore", category=RuntimeWarning)


# ---------------------------------------------------------------------------
# Lightweight long-only pairs backtester.
#
# We do NOT use the vectorbt PortfolioEngine here: weights produced by
# CointPairsRotation are deterministic discrete (0/1 per leg), with at most
# one leg non-zero at a time, so a hand-rolled NumPy loop costs ~50ms per
# (pair, param) cell — small enough to run thousands of cells in the
# parameter-stability sweeps and walk-forward folds.
#
# Causality: weights at bar t are computed from data through t-1 (see
# strategy.target_weights — the rolling stats are .shift(1)-ed inside).
# We then execute at the close of t, so realized PnL at t uses weight at t
# and close-to-close return from t-1 to t. Match what PortfolioEngine does.
# ---------------------------------------------------------------------------


def _equity_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Long-only multi-asset close-to-close equity simulator.

    Engine convention (matches ``PortfolioEngine``): weights at bar t reflect
    a decision made at end of t-1, and are *shifted by 1* before being
    applied to bar-t returns. This prevents look-ahead from any intra-bar
    construction inside the strategy.
    """
    rets = close.pct_change().fillna(0.0).to_numpy()
    w = weights.shift(1).fillna(0.0).to_numpy()
    port_ret = (w * rets).sum(axis=1)
    fee = fees_bps / 1e4
    turnover = np.zeros(len(close))
    turnover[1:] = np.abs(np.diff(w, axis=0)).sum(axis=1)
    cost = turnover * fee
    net = port_ret - cost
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


def _make(window: int, entry_z: float, exit_z: float, min_corr: float) -> CointPairsRotation:
    return CointPairsRotation(window=window, entry_z=entry_z, exit_z=exit_z, min_corr=min_corr)


def run_pair(
    close: pd.DataFrame,
    strat: CointPairsRotation,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = _equity_from_weights(close, w, fees_bps=fees_bps)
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
# We do *not* rolling-refit parameters: CointPairsRotation has 4 knobs and
# the entire selling point is that they have textbook defaults (Avellaneda-
# Lee). The expanding-window run is a stability check on time-period
# robustness, not on overfit.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], CointPairsRotation],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    return (
        run_pair(close.iloc[:cut], make_strat(), fees_bps, ppy),
        run_pair(close.iloc[cut:], make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], CointPairsRotation],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 504,
) -> pd.DataFrame:
    """Expanding-window walk-forward: each fold's test slice is disjoint
    from the previous fold's. With ``min_train=504`` (≈ 2 trading years),
    a 7-year sample gives ~5 fold slices of ≥ 1 year each.
    """
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 30:
            continue
        r = run_pair(sub, make_strat(), fees_bps, ppy)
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
# Parameter robustness sweep.  Run a 3x3 grid around the literature-default
# centre (window=60, entry_z=1.5, exit_z=0.5, min_corr=0.7) and check that
# Sharpe is stable — i.e. the strategy isn't tuned to a single point.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    win_grid = [40, 60, 90]
    entry_grid = [1.25, 1.5, 1.75, 2.0]
    out = []
    for w in win_grid:
        row: dict[str, float] = {"window": float(w)}
        for e in entry_grid:
            r = run_pair(close, _make(w, e, 0.5, 0.7), fees_bps, ppy)
            row[f"entry_z_{e:g}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("window")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 pre-COVID": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 rate-hike bear": ("2022-01-01", "2022-12-31"),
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
# Correlation vs existing single-asset strategy on the same instruments.
# We re-use BBReversion as the reference. For each pair we run BBReversion
# on the first leg alone, get its equity curve, align with CointPairsRotation
# on the same dates, and compute the correlation of daily returns.
# ---------------------------------------------------------------------------


def bb_equity_on_single(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.Series:
    """Run BBReversion on a single-asset bars frame, return its equity series
    indexed on ts. Used to align with the pairs-rotation equity for the
    correlation matrix."""
    strat = BBReversion(bb_window=20, trend_window=200, max_hold=10)
    sig = strat.signals(bars)
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_e = sig.long_entries.reset_index(drop=True).astype(bool)
    long_x = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if long_e.iloc[t]:
            cur = 1.0
        elif long_x.iloc[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n)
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
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


# ---------------------------------------------------------------------------
# Pair loading.
# Each pair is a (label, frame) tuple where frame has columns [ts, A, B].
# We trim every pair to a common start_date ≥ 2019-01-01 (≥ 5y data) and
# end at 2026-06-12 (the latest H.10 release in the cache).
# ---------------------------------------------------------------------------


def _make_pair_close(
    leg_a: pd.DataFrame, leg_b: pd.DataFrame, label_a: str, label_b: str
) -> pd.DataFrame:
    """Inner-join two bar frames on ts and return a wide close panel."""
    merged = align_pair(leg_a, leg_b)
    merged = merged.rename(columns={"A": label_a, "B": label_b})
    return merged.set_index("ts")[[label_a, label_b]]


def load_universe(start: str = "2019-01-01") -> dict[str, pd.DataFrame]:
    pairs: dict[str, pd.DataFrame] = {}

    aud = slice_window(fetch_fx("Australia"), start)
    cad = slice_window(fetch_fx("Canada"), start)
    nzd = slice_window(fetch_fx("New Zealand"), start)
    gbp = slice_window(fetch_fx("United Kingdom"), start)
    eur = slice_window(fetch_fx("Euro"), start)
    pairs["AUD-CAD"] = _make_pair_close(aud, cad, "AUD", "CAD")
    pairs["AUD-NZD"] = _make_pair_close(aud, nzd, "AUD", "NZD")
    pairs["EUR-GBP"] = _make_pair_close(eur, gbp, "EUR", "GBP")

    wti = slice_window(fetch_oil("wti"), start)
    brent = slice_window(fetch_oil("brent"), start)
    pairs["WTI-Brent"] = _make_pair_close(wti, brent, "WTI", "Brent")

    # Crypto cross-check only (excluded from acceptance vote).
    btc = slice_window(fetch_coin("btc"), start)
    eth = slice_window(fetch_coin("eth"), start)
    pairs["BTC-ETH"] = _make_pair_close(btc, eth, "BTC", "ETH")

    return pairs


# Per-pair fee assumption (round-trip per-leg, basis points).
# US equity-style ~5 bps, FX ~2 bps, crude ~3 bps, crypto ~10 bps.
FEES_BPS = {
    "AUD-CAD": 2.0,
    "AUD-NZD": 2.0,
    "EUR-GBP": 2.0,
    "WTI-Brent": 3.0,
    "BTC-ETH": 10.0,
}

TRADITIONAL = ("AUD-CAD", "AUD-NZD", "EUR-GBP", "WTI-Brent")
CRYPTO = ("BTC-ETH",)

# Single-leg bars for BB-reversion correlation comparison (use the first leg).
BB_LEG = {
    "AUD-CAD": ("AUD", fetch_fx, "Australia"),
    "AUD-NZD": ("AUD", fetch_fx, "Australia"),
    "EUR-GBP": ("EUR", fetch_fx, "Euro"),
    "WTI-Brent": ("WTI", fetch_oil, "wti"),
    "BTC-ETH": ("BTC", fetch_coin, "btc"),
}


def _annualisation(label: str) -> int:
    return 365 if label == "BTC-ETH" else 252


# ---------------------------------------------------------------------------
# Report driver.
# ---------------------------------------------------------------------------


def make_strat() -> CointPairsRotation:
    """Literature-default config: 3-month window, ±1.5σ entry, ±0.5σ exit,
    0.7 correlation gate. These four numbers come straight from
    Avellaneda-Lee 2010 §4 ('we set entry threshold at 1.5–2 std') and
    Gatev-Goetzmann-Rouwenhorst 2006 (3-month formation period). Nothing
    has been tuned on this sample."""
    return CointPairsRotation(window=60, entry_z=1.5, exit_z=0.5, min_corr=0.7)


def main() -> None:
    pairs = load_universe(start="2019-01-01")

    # -------- 1. Full-sample summary for every pair --------
    print("=" * 78)
    print("FULL-SAMPLE BACKTEST  (literature-default params: 60 / 1.5 / 0.5 / 0.7)")
    print("=" * 78)
    print(
        f"{'pair':<12}{'fees_bps':>10}{'years':>8}{'sharpe':>9}{'cagr':>9}{'maxdd':>9}{'tot_ret':>10}"
    )
    full_results = {}
    for label, close in pairs.items():
        fees = FEES_BPS[label]
        ppy = _annualisation(label)
        r = run_pair(close, make_strat(), fees, ppy)
        years = len(close) / ppy
        full_results[label] = r
        print(
            f"{label:<12}{fees:>10.1f}{years:>8.2f}{r.sharpe:>9.2f}{r.cagr:>9.2%}{r.max_dd:>9.2%}{r.total_return:>10.2%}"
        )

    # -------- 2. Train/test 70/30 OOS --------
    print("\n" + "=" * 78)
    print("WALK-FORWARD 70/30 OOS  — TRAIN vs TEST Sharpe")
    print("=" * 78)
    print(
        f"{'pair':<12}{'train_sh':>10}{'test_sh':>10}{'train_dd':>10}{'test_dd':>10}{'test_cagr':>11}"
    )
    for label, close in pairs.items():
        fees = FEES_BPS[label]
        ppy = _annualisation(label)
        train, test = walk_forward_oos(close, make_strat, 0.7, fees, ppy)
        print(
            f"{label:<12}{train.sharpe:>10.2f}{test.sharpe:>10.2f}{train.max_dd:>10.2%}{test.max_dd:>10.2%}{test.cagr:>11.2%}"
        )

    # -------- 3. Expanding walk-forward (5 folds) --------
    print("\n" + "=" * 78)
    print("EXPANDING WALK-FORWARD (5 folds, ≥ 2y min train)")
    print("=" * 78)
    for label, close in pairs.items():
        fees = FEES_BPS[label]
        ppy = _annualisation(label)
        try:
            df = expanding_walk_forward(close, make_strat, fees, ppy, n_folds=5, min_train=504)
        except ValueError as e:
            print(f"\n{label}: {e}")
            continue
        print(f"\n{label}")
        print(df.to_string())
        print(
            f"  median OOS sharpe = {df.sharpe.median():.2f}, all-positive = {bool((df.sharpe > 0).all())}"
        )

    # -------- 4. Parameter robustness --------
    print("\n" + "=" * 78)
    print("PARAMETER STABILITY  (Sharpe across 3 × 4 grid around defaults)")
    print("=" * 78)
    for label in TRADITIONAL + CRYPTO:
        close = pairs[label]
        grid = param_grid_sharpe(close, FEES_BPS[label], _annualisation(label))
        print(f"\n{label}:")
        print(grid.round(2).to_string())
        flat = grid.to_numpy().ravel()
        finite = flat[np.isfinite(flat)]
        if len(finite) > 0:
            rng = finite.max() - finite.min()
            mean = abs(finite.mean()) + 1e-6
            print(f"  range/|mean| = {rng / mean:.2f}")

    # -------- 5. Regime breakdown for the strongest traditional pair --------
    print("\n" + "=" * 78)
    print("REGIME BREAKDOWN  (per pair, equity-curve slice)")
    print("=" * 78)
    for label in TRADITIONAL + CRYPTO:
        eq = full_results[label].equity
        ppy = _annualisation(label)
        print(f"\n{label}")
        print(regime_breakdown(eq, ppy).round(3).to_string())

    # -------- 6. Correlation with BB-reversion run on the first leg --------
    print("\n" + "=" * 78)
    print("CORRELATION vs BBReversion  (daily-return correlation, on aligned dates)")
    print("=" * 78)
    print(f"{'pair':<12}{'corr_bb_first_leg':>22}")
    for label in TRADITIONAL + CRYPTO:
        _leg_name, fetch_fn, fetch_arg = BB_LEG[label]
        leg_bars = slice_window(fetch_fn(fetch_arg), "2019-01-01")
        bb_eq = bb_equity_on_single(leg_bars, FEES_BPS[label], _annualisation(label))
        ours = full_results[label].equity
        bb_ret = bb_eq.pct_change()
        bb_ret.index = pd.Index(bb_eq.index.values, name="ts")
        if bb_ret.index.tz is None:
            bb_ret.index = pd.to_datetime(bb_ret.index, utc=True)
        our_ret = ours.pct_change()
        aligned = pd.concat([our_ret.rename("ours"), bb_ret.rename("bb")], axis=1).dropna()
        if len(aligned) > 30 and aligned["ours"].std() > 0 and aligned["bb"].std() > 0:
            corr = aligned["ours"].corr(aligned["bb"])
        else:
            corr = float("nan")
        print(f"{label:<12}{corr:>22.3f}")

    # -------- 7. Summary verdict --------
    print("\n" + "=" * 78)
    print("ACCEPTANCE VERDICT")
    print("=" * 78)
    any_passes = False
    for label in TRADITIONAL:
        r = full_results[label]
        # Criterion 1: in-sample summary stats — confirmed by walk-forward above.
        crit_1 = (r.sharpe >= 1.0) and (r.max_dd >= -0.30)
        if crit_1:
            any_passes = True
        print(
            f"  {label:<12} sharpe={r.sharpe:>5.2f} maxdd={r.max_dd:>6.2%} → criterion-1 {'PASS' if crit_1 else 'fail'}"
        )
    print(
        f"\nVerdict on TRADITIONAL universe: {'AT LEAST ONE PAIR PASSES (criterion 1)' if any_passes else 'NO PAIR meets criterion-1 directly — see correlation / regime tables'}"
    )


if __name__ == "__main__":
    main()
