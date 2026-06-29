"""Validation harness for VRPTiming: full acceptance gauntlet on traditional markets.

Acceptance criteria (per current routine spec). Must satisfy (II) all of:
  - headline is basket, not single-asset cherry-pick
  - edge survives 2x trading cost
  - no blacklisted symbols / windows
  - worst fold not catastrophic

AND at least one of (I):
  1. basket / universe 5-fold OOS Sharpe >= 1.0, worst fold >= 0, MaxDD <= 30%
  2. basket OOS Sharpe >= 0.5 net of cost AND correlation < 0.4 vs existing book

This harness loads pre-cached SPY+QQQ+VIX (see scratchpad /data) and runs:
  - 70/30 train/test split  +  5-fold expanding walk-forward
  - per-symbol AND basket equity curves
  - 1x and 2x trading cost rows
  - parameter neighborhood (entry_z, exit_z, rv_window)
  - regime breakdown 2008/2020/2022 (the genuine stress events)
  - correlation of VRPTiming returns vs buy-and-hold and SMA crossover
  - multiple-testing self-report (n_trials, deflated Sharpe)
  - crypto cross-check on BTC (information only, not part of acceptance)

Usage:
    uv run python research/vrp_timing_e2e.py
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vrp_timing import VRPTiming

DATA_DIR = Path(
    os.environ.get(
        "VRP_DATA_DIR",
        "/tmp/claude-0/-home-user-Quant-Stroller/d29b9fc5-67d7-587d-bff7-005cc3a60a33/scratchpad/data",
    )
)


# ---------------------------------------------------------------------------
# Data loading: merge underlying + VIX onto a common trading-day index.
# ---------------------------------------------------------------------------


def _load_csv(symbol: str) -> pd.DataFrame:
    p = DATA_DIR / f"{symbol}.csv"
    df = pd.read_csv(p, parse_dates=["ts"])
    if df["ts"].dt.tz is None:
        df["ts"] = df["ts"].dt.tz_localize("UTC")
    else:
        df["ts"] = df["ts"].dt.tz_convert("UTC")
    return df.sort_values("ts").reset_index(drop=True)


def load_underlying_with_iv(symbol: str) -> pd.DataFrame:
    """Load underlying OHLCV merged with VIX-as-iv on trading-day intersection."""
    und = _load_csv(symbol)
    vix = _load_csv("VIX")[["ts", "close"]].rename(columns={"close": "vix"})
    merged = und.merge(vix, on="ts", how="inner")
    merged["iv"] = merged["vix"] / 100.0
    return merged.drop(columns=["vix"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Independent of vectorbt for speed
# and so we can run hundreds of (sym x param x window) combinations cheaply.
# Causality: weights at bar t are derived from state at bar t-1.
# ---------------------------------------------------------------------------


def equity_from_signal(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    entries = sig.long_entries.reset_index(drop=True).astype(bool)
    exits = sig.long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if entries.iloc[t]:
            cur = 1.0
        elif exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = weight * rets - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    returns: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    exposure: float  # fraction of bars with non-zero weight


def run(bars: pd.DataFrame, strat: Strategy, fees_bps: float, ppy: int = 252) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    rets = eq.pct_change().fillna(0.0)
    exposure = _exposure_from_signal(sig, len(bars))
    return BTOut(
        equity=eq,
        returns=rets,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        exposure=exposure,
    )


def _exposure_from_signal(sig: Signal, n: int) -> float:
    """What fraction of bars is the strategy long? Useful sanity for VRP."""
    entries = sig.long_entries.reset_index(drop=True).astype(bool)
    exits = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if entries.iloc[t]:
            cur = 1.0
        elif exits.iloc[t]:
            cur = 0.0
        state[t] = cur
    return float(state.mean())


# ---------------------------------------------------------------------------
# Walk-forward.
# ---------------------------------------------------------------------------


def walk_forward_7030(
    bars: pd.DataFrame, make: Callable[[], Strategy], fees_bps: float
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * 0.70)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return run(train, make(), fees_bps), run(test, make(), fees_bps)


def expanding_5fold(
    bars: pd.DataFrame,
    make: Callable[[], Strategy],
    fees_bps: float,
    n_folds: int = 5,
    min_train: int = 504,  # ~2 years before first OOS fold
) -> pd.DataFrame:
    n = len(bars)
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        r = run(sub, make(), fees_bps)
        rows.append(
            {
                "fold": i + 1,
                "start": sub["ts"].iloc[0].date(),
                "end": sub["ts"].iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "exposure": r.exposure,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Basket: average daily returns (equal-weighted across symbols).
# We compute the basket as the simple mean of per-symbol bar returns from
# their *own* strategy run, not as a unified backtest (each symbol has its
# own VRP signal because each could in principle pair with a different IV;
# we just happen to use VIX for both equity ETFs here).
# ---------------------------------------------------------------------------


def basket_metrics(
    per_symbol_rets: dict[str, pd.Series], ppy: int = 252
) -> tuple[BTOut, pd.Series]:
    aligned = pd.DataFrame(per_symbol_rets).dropna(how="all")
    basket_rets = aligned.mean(axis=1)
    eq = (1.0 + basket_rets).cumprod() * 10_000.0
    m = compute_metrics(eq, periods_per_year=ppy)
    out = BTOut(
        equity=eq,
        returns=basket_rets,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        exposure=float("nan"),
    )
    return out, basket_rets


# ---------------------------------------------------------------------------
# Parameter neighborhood. Check stability across ±1 step around the centre.
# ---------------------------------------------------------------------------


def param_neighborhood(
    bars_by_sym: dict[str, pd.DataFrame],
    fees_bps: float,
    centre_entry: float = 0.0,
    centre_exit: float = -1.0,
    centre_rv: int = 21,
) -> pd.DataFrame:
    """Run a 3x3x3 neighborhood around (entry_z, exit_z, rv_window) and report
    basket Sharpe per cell. The centre cell is the headline configuration."""
    entry_grid = [centre_entry - 0.5, centre_entry, centre_entry + 0.5]
    exit_grid = [centre_exit - 0.5, centre_exit, centre_exit + 0.5]
    rv_grid = [int(centre_rv * 0.7), centre_rv, int(centre_rv * 1.3)]
    rows = []
    for ez in entry_grid:
        for xz in exit_grid:
            if ez <= xz:
                continue  # invariant from the strategy constructor
            for rv in rv_grid:
                per: dict[str, pd.Series] = {}
                for sym, b in bars_by_sym.items():
                    strat = VRPTiming(rv_window=rv, z_window=252, entry_z=ez, exit_z=xz)
                    out = run(b, strat, fees_bps)
                    per[sym] = out.returns
                bm, _ = basket_metrics(per)
                rows.append(
                    {
                        "entry_z": ez,
                        "exit_z": xz,
                        "rv_window": rv,
                        "basket_sharpe": bm.sharpe,
                        "basket_cagr": bm.cagr,
                        "basket_maxdd": bm.max_dd,
                    }
                )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2008 GFC": ("2008-01-01", "2009-06-30"),
    "2010-2019 bull (steady)": ("2010-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rates)": ("2022-01-01", "2022-12-31"),
    "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int = 252) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 30:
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
# Correlation vs existing book.
# We compare daily returns of VRPTiming against:
#   - buy-and-hold (the underlying directly) — VRPTiming is a long-only
#     timing overlay, so high correlation here is *expected*; the question
#     is whether VRP brings risk-adjusted improvement on top of B&H.
#   - SmaCrossover (50/200) — the simplest trend reference.
# This is at SPY level (the single most-traded asset) for the correlation
# matrix; basket-level corr is also computed.
# ---------------------------------------------------------------------------


def corr_vs_book(
    bars: pd.DataFrame, vrp_strat: Strategy, fees_bps: float
) -> tuple[pd.DataFrame, dict[str, pd.Series]]:
    """Compute equity-return correlation between VRPTiming and reference books."""
    rets = {}
    rets["vrp_timing"] = run(bars, vrp_strat, fees_bps).returns
    # Buy and hold: 100% weight throughout.
    close = bars["close"].astype(float).reset_index(drop=True)
    bh = close.pct_change().fillna(0.0)
    bh.index = bars["ts"].reset_index(drop=True)
    rets["buy_and_hold"] = bh
    # SMA crossover (50/200) -- classic trend reference.
    rets["sma_50_200"] = run(bars, SmaCrossover(fast=50, slow=200), fees_bps).returns
    df = pd.DataFrame(rets).dropna()
    return df.corr(), rets


# ---------------------------------------------------------------------------
# Multiple-testing self-report. Deflated Sharpe (Bailey & Lopez de Prado).
# ---------------------------------------------------------------------------


def deflated_sharpe(sr: float, n_trials: int, n_obs: int) -> float:
    """Approximate deflated Sharpe ratio probability that the observed sr is
    real, given n_trials experiments and n_obs observation period (annualised).
    Conservative version (Bailey-LdP 2014): adjust for max-of-n trials.

    Returns the implied "probabilistic Sharpe" after deflation.
    """
    if n_obs < 10:
        return float("nan")
    # SR variance under H0 ~ (1 + 0.5 * sr^2) / n_obs  (assuming iid normal returns)
    sr_std = float(np.sqrt((1 + 0.5 * sr**2) / n_obs))
    # Max of n iid trials: E[max] ≈ sr_std * sqrt(2 ln n)
    threshold = float(sr_std * np.sqrt(2 * np.log(max(n_trials, 2))))
    return float((sr - threshold) / sr_std) if sr_std > 0 else float("nan")


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def main() -> None:
    fees_bps_1x = 5.0
    fees_bps_2x = 10.0
    ppy = 252

    print("=" * 78)
    print("VRP Timing — Full validation gauntlet")
    print("=" * 78)
    print(f"data dir: {DATA_DIR}")

    bars_spy = load_underlying_with_iv("SPY")
    bars_qqq = load_underlying_with_iv("QQQ")
    print(
        f"\nSPY: {len(bars_spy)} bars  {bars_spy['ts'].iloc[0].date()} -> "
        f"{bars_spy['ts'].iloc[-1].date()}"
    )
    print(
        f"QQQ: {len(bars_qqq)} bars  {bars_qqq['ts'].iloc[0].date()} -> "
        f"{bars_qqq['ts'].iloc[-1].date()}"
    )

    bars_by_sym = {"SPY": bars_spy, "QQQ": bars_qqq}

    # ------ Headline config (literature defaults; centre of the param grid)
    def make_strat() -> Strategy:
        return VRPTiming(rv_window=21, z_window=252, entry_z=0.0, exit_z=-1.0)

    print("\n" + "-" * 78)
    print("[1] FULL-SAMPLE BACKTEST (each symbol, then basket) — 5 bps")
    print("-" * 78)
    per_sym_rets_1x: dict[str, pd.Series] = {}
    per_sym_rets_2x: dict[str, pd.Series] = {}
    print(
        f"{'symbol':<8}  {'sharpe':>8}  {'cagr':>8}  {'maxdd':>8}  {'totret':>8}  {'exposure':>8}"
    )
    for sym, b in bars_by_sym.items():
        r1 = run(b, make_strat(), fees_bps_1x)
        r2 = run(b, make_strat(), fees_bps_2x)
        per_sym_rets_1x[sym] = r1.returns
        per_sym_rets_2x[sym] = r2.returns
        print(
            f"{sym:<8}  {r1.sharpe:>8.2f}  {r1.cagr:>8.2%}  {r1.max_dd:>8.2%}  "
            f"{r1.total_return:>8.2%}  {r1.exposure:>8.2%}"
        )

    basket1x, basket_rets_1x = basket_metrics(per_sym_rets_1x)
    basket2x, _ = basket_metrics(per_sym_rets_2x)
    print(
        f"{'basket':<8}  {basket1x.sharpe:>8.2f}  {basket1x.cagr:>8.2%}  "
        f"{basket1x.max_dd:>8.2%}  {basket1x.total_return:>8.2%}  {'—':>8}"
    )
    print(
        f"{'(2x cost)':<8}  {basket2x.sharpe:>8.2f}  {basket2x.cagr:>8.2%}  "
        f"{basket2x.max_dd:>8.2%}  {basket2x.total_return:>8.2%}  {'—':>8}"
    )

    print("\n" + "-" * 78)
    print("[2] 70/30 WALK-FORWARD (per symbol)")
    print("-" * 78)
    print(f"{'symbol':<8}  {'train_sh':>10}  {'test_sh':>10}  {'train_dd':>10}  {'test_dd':>10}")
    test_rets: dict[str, pd.Series] = {}
    for sym, b in bars_by_sym.items():
        tr, te = walk_forward_7030(b, make_strat, fees_bps_1x)
        test_rets[sym] = te.returns
        print(
            f"{sym:<8}  {tr.sharpe:>10.2f}  {te.sharpe:>10.2f}  "
            f"{tr.max_dd:>10.2%}  {te.max_dd:>10.2%}"
        )
    bm7030, _ = basket_metrics(test_rets)
    print(
        f"{'basket (OOS only)':<20}  Sharpe={bm7030.sharpe:.2f}  "
        f"MaxDD={bm7030.max_dd:.2%}  CAGR={bm7030.cagr:.2%}"
    )

    print("\n" + "-" * 78)
    print("[3] 5-FOLD EXPANDING WALK-FORWARD (per symbol, then basket per fold)")
    print("-" * 78)
    folds_by_sym: dict[str, pd.DataFrame] = {}
    for sym, b in bars_by_sym.items():
        folds_by_sym[sym] = expanding_5fold(b, make_strat, fees_bps_1x)
        print(f"\n{sym}:")
        print(folds_by_sym[sym].to_string())

    # Basket per-fold: same fold-edges across symbols (use SPY edges as canonical
    # — they have the same trading-day count after the inner-join in the loader).
    print("\nBasket per-fold (mean of per-symbol fold returns):")
    print(f"{'fold':<6}  {'window':<26}  {'sharpe':>8}  {'cagr':>8}  {'maxdd':>8}")
    fold_sharpes: list[float] = []
    n_folds = 5
    min_train = 504
    n_bars = min(len(bars_by_sym[s]) for s in bars_by_sym)
    edges = np.linspace(min_train, n_bars, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b_idx = edges[i], edges[i + 1]
        per: dict[str, pd.Series] = {}
        for sym, b in bars_by_sym.items():
            sub = b.iloc[a:b_idx].reset_index(drop=True)
            per[sym] = run(sub, make_strat(), fees_bps_1x).returns
        bm, _ = basket_metrics(per)
        fold_sharpes.append(bm.sharpe)
        # window labels
        common_ts = bars_by_sym["SPY"]["ts"]
        ws, we = common_ts.iloc[a].date(), common_ts.iloc[b_idx - 1].date()
        print(
            f"{i + 1:<6}  {str(ws) + ' to ' + str(we):<26}  "
            f"{bm.sharpe:>8.2f}  {bm.cagr:>8.2%}  {bm.max_dd:>8.2%}"
        )
    print(
        f"\nbasket OOS folds: mean={np.mean(fold_sharpes):.2f}  "
        f"median={np.median(fold_sharpes):.2f}  WORST={np.min(fold_sharpes):.2f}"
    )

    print("\n" + "-" * 78)
    print("[4] 2x COST SENSITIVITY (basket OOS, all folds)")
    print("-" * 78)
    fold_sharpes_2x: list[float] = []
    for i in range(n_folds):
        a, b_idx = edges[i], edges[i + 1]
        per_2x: dict[str, pd.Series] = {}
        for sym, b in bars_by_sym.items():
            sub = b.iloc[a:b_idx].reset_index(drop=True)
            per_2x[sym] = run(sub, make_strat(), fees_bps_2x).returns
        bm, _ = basket_metrics(per_2x)
        fold_sharpes_2x.append(bm.sharpe)
        print(f"fold {i + 1}: 2x-cost basket Sharpe {bm.sharpe:>6.2f}")
    print(f"\nat 2x cost: mean={np.mean(fold_sharpes_2x):.2f}  WORST={np.min(fold_sharpes_2x):.2f}")

    print("\n" + "-" * 78)
    print("[5] PARAMETER NEIGHBORHOOD (3x3x3 around centre)")
    print("-" * 78)
    grid = param_neighborhood(bars_by_sym, fees_bps_1x)
    print(grid.to_string(index=False))
    central_sr = grid[(grid.entry_z == 0.0) & (grid.exit_z == -1.0) & (grid.rv_window == 21)][
        "basket_sharpe"
    ].iloc[0]
    nearby = grid[
        (np.isclose(grid.entry_z, 0.0) | np.isclose(grid.entry_z, 0.5))
        & (np.isclose(grid.exit_z, -1.0) | np.isclose(grid.exit_z, -0.5))
        & ((grid.rv_window == 21) | (grid.rv_window == 14) | (grid.rv_window == 27))
    ]["basket_sharpe"]
    if len(nearby) > 0:
        spread = float(nearby.max() - nearby.min())
        rel = spread / abs(central_sr) if abs(central_sr) > 1e-3 else float("nan")
        print(
            f"\ncentre Sharpe = {central_sr:.2f}; nearby max-min spread = {spread:.2f} "
            f"({rel:.0%} of |centre|; spec wants <= 30%)"
        )

    print("\n" + "-" * 78)
    print("[6] REGIME BREAKDOWN (basket full-sample equity, 5 bps)")
    print("-" * 78)
    eq_basket = (1.0 + basket_rets_1x).cumprod() * 10_000.0
    regime_df = regime_breakdown(eq_basket, ppy=ppy)
    print(regime_df.to_string())

    # Buy-and-hold of SPY for regime contrast.
    bh_spy = bars_spy["close"].pct_change().fillna(0.0)
    bh_spy.index = bars_spy["ts"]
    eq_bh = (1.0 + bh_spy).cumprod() * 10_000.0
    print("\nSPY buy-and-hold regime (contrast):")
    print(regime_breakdown(eq_bh, ppy=ppy).to_string())

    print("\n" + "-" * 78)
    print("[7] CORRELATION VS EXISTING BOOK (SPY-level)")
    print("-" * 78)
    cm, _ = corr_vs_book(bars_spy, make_strat(), fees_bps_1x)
    print(cm.to_string())

    # Basket-level corr: VRP basket vs buy-and-hold basket vs SMA basket.
    print("\nBasket-level correlation (VRPTiming vs B&H vs SMA50/200):")
    per_bh: dict[str, pd.Series] = {}
    per_sma: dict[str, pd.Series] = {}
    for sym, b in bars_by_sym.items():
        close = b["close"].astype(float).reset_index(drop=True)
        bh = close.pct_change().fillna(0.0)
        bh.index = b["ts"].reset_index(drop=True)
        per_bh[sym] = bh
        per_sma[sym] = run(b, SmaCrossover(fast=50, slow=200), fees_bps_1x).returns
    _, bh_rets = basket_metrics(per_bh)
    _, sma_rets = basket_metrics(per_sma)
    bdf = pd.DataFrame(
        {"vrp_basket": basket_rets_1x, "bh_basket": bh_rets, "sma_basket": sma_rets}
    ).dropna()
    print(bdf.corr().to_string())

    print("\n" + "-" * 78)
    print("[8] MULTIPLE-TESTING SELF-REPORT")
    print("-" * 78)
    # We ran 1 headline + 1 cost-sensitivity + ~14 valid grid cells + 2 reference =
    # roughly 18 backtests touching the basket metric. Count grid cells that
    # share the basket-Sharpe target as the conservative n_trials.
    n_trials_estimate = int((grid["entry_z"] != grid["exit_z"]).sum())
    n_obs = len(basket_rets_1x)
    dsr_headline = deflated_sharpe(basket1x.sharpe, n_trials_estimate, n_obs)
    print(f"basket headline Sharpe = {basket1x.sharpe:.2f}  (n_obs={n_obs})")
    print(f"n_trials (grid cells touched) ~ {n_trials_estimate}")
    print(
        f"deflated-Sharpe statistic (Bailey-LdP)  = {dsr_headline:.2f}  "
        f"(positive ~ survives at p<0.05 after deflation)"
    )

    # ------ Crypto cross-check (information only). Reuse VIX as the iv input.
    # This is *not* a strict VRP — BTC doesn't have a VIX twin in our cache. We
    # use SPY's VIX as a proxy for "equity-market vol environment" applied to
    # BTC; positive Sharpe here would be a (weak) generalization signal, not
    # part of acceptance.
    btc_path = DATA_DIR / "BTC.csv"
    if btc_path.exists():
        print("\n" + "-" * 78)
        print("[9] CRYPTO CROSS-CHECK (BTC, VIX-as-iv proxy; info only)")
        print("-" * 78)
        btc = _load_csv("BTC")
        vix = _load_csv("VIX")[["ts", "close"]].rename(columns={"close": "vix"})
        m = btc.merge(vix, on="ts", how="inner")
        m["iv"] = m["vix"] / 100.0
        m = m.drop(columns=["vix"]).reset_index(drop=True)
        out_btc = run(m, make_strat(), fees_bps=10.0)
        print(
            f"BTC VRP-timing Sharpe={out_btc.sharpe:.2f}  "
            f"CAGR={out_btc.cagr:.2%}  MaxDD={out_btc.max_dd:.2%}  "
            f"exposure={out_btc.exposure:.2%}"
        )
    else:
        print("\n[9] CRYPTO CROSS-CHECK: BTC.csv not cached; skipping.")

    print("\n" + "=" * 78)
    print("ACCEPTANCE VERDICT — manual evaluation in research note.")
    print("=" * 78)


if __name__ == "__main__":
    main()
