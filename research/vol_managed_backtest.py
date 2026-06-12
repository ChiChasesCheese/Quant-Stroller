"""Validation harness for VolManaged: walk-forward OOS, parameter stability,
regime breakdown, correlation against existing trend / mean-reversion strategies.

Acceptance criteria reminder (per task spec — at least one must hold on the
*traditional-market* symbols; crypto only as cross-check, not for acceptance):
  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter stability.
  2. Equity-curve return correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story (esp.
     during the 2022 hiking-cycle bear market).

Usage::

    uv run python research/vol_managed_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

from data_loader import fetch_coin, fetch_fx, fetch_spy, slice_window  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.vol_managed import VolManaged  # noqa: E402

# ---------------------------------------------------------------------------
# Lightweight close-to-close fractional-weight backtester.
#
# Why not PortfolioEngine? Because for thousands of (param x symbol x window)
# cells the per-call vectorbt overhead dominates. This harness implements the
# same discipline (causal shift, per-trade fee on turnover) in pure numpy and
# reports compute_metrics() to keep the metric definitions identical to the
# rest of the repo.
# ---------------------------------------------------------------------------


def equity_curve_from_weight(
    bars: pd.DataFrame,
    weight: pd.Series,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Equity curve from a per-bar weight series (fractional, 0 to leverage).

    Convention: ``weight[t]`` is the target fraction of equity held *during*
    bar t. Causal exec: we shift by 1 so the weight decided at close[t-1]
    is in force across bar t. Per-trade cost ``fees_bps`` is applied on
    the L1 change of weight each bar.
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    w = weight.reset_index(drop=True).fillna(0.0).astype(float)
    n = len(close)
    if len(w) != n:
        raise ValueError(f"weight len {len(w)} != bars len {n}")

    w_exec = np.empty(n, dtype=float)
    w_exec[0] = 0.0
    w_exec[1:] = w.values[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = w_exec * rets
    fee = fees_bps / 1e4
    turnover = np.empty(n, dtype=float)
    turnover[0] = abs(w_exec[0])
    turnover[1:] = np.abs(np.diff(w_exec))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def equity_curve_from_signal(
    bars: pd.DataFrame,
    long_entries: pd.Series,
    long_exits: pd.Series,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Equity curve from binary entry/exit signals (1 = long, 0 = flat)."""
    close = bars["close"].astype(float).reset_index(drop=True)
    le = long_entries.reset_index(drop=True).astype(bool)
    lx = long_exits.reset_index(drop=True).astype(bool)
    n = len(close)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur
    return equity_curve_from_weight(bars, pd.Series(state), fees_bps, init_cash)


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_vol_managed(
    bars: pd.DataFrame,
    strat: VolManaged,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    """Run VolManaged on a single-asset bar frame and return summary metrics."""
    close = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    weights = strat.target_weights(close)
    w_series = weights["X"].reset_index(drop=True)
    eq = equity_curve_from_weight(bars, w_series, fees_bps)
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
# OOS / walk-forward
# ---------------------------------------------------------------------------


def split_70_30(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Train / test split on a single contiguous run."""
    n = len(bars)
    cut = int(n * 0.7)
    return bars.iloc[:cut].reset_index(drop=True), bars.iloc[cut:].reset_index(drop=True)


def expanding_folds(
    bars: pd.DataFrame, n_folds: int = 5, min_train_frac: float = 0.4
) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """Expanding-window walk-forward: each fold appends the next chunk to train,
    holds the next chunk as test. min_train_frac fixes the start of the test
    window so the first fold still has enough train history."""
    n = len(bars)
    test_start = int(n * min_train_frac)
    test_len = (n - test_start) // n_folds
    folds: list[tuple[pd.DataFrame, pd.DataFrame]] = []
    for k in range(n_folds):
        t0 = test_start + k * test_len
        t1 = t0 + test_len if k < n_folds - 1 else n
        train = bars.iloc[:t0].reset_index(drop=True)
        test = bars.iloc[t0:t1].reset_index(drop=True)
        folds.append((train, test))
    return folds


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------

REGIMES: list[tuple[str, str, str]] = [
    ("2008 GFC", "2007-10-01", "2009-03-31"),
    ("2018 vol-spike", "2018-01-01", "2018-12-31"),
    ("2020 COVID", "2020-01-01", "2020-12-31"),
    ("2021 risk-on", "2021-01-01", "2021-12-31"),
    ("2022 hiking bear", "2022-01-01", "2022-12-31"),
    ("2023 recovery", "2023-01-01", "2023-12-31"),
    ("2024 disinflation", "2024-01-01", "2024-12-31"),
    ("2025 cycle late", "2025-01-01", "2025-12-31"),
]


def regime_compare(
    vm_eq: pd.Series,
    bh_eq: pd.Series,
    regimes: list[tuple[str, str, str]],
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Side-by-side VM vs BH per-regime metrics. Both equity curves must
    share the same datetime index (ts in UTC)."""
    rows: list[dict[str, float | str]] = []
    for s in (vm_eq, bh_eq):
        if s.index.tz is None:
            s.index = pd.to_datetime(s.index, utc=True)
    for name, sd, ed in regimes:
        mask = (vm_eq.index >= pd.Timestamp(sd, tz="UTC")) & (
            vm_eq.index <= pd.Timestamp(ed, tz="UTC")
        )
        sl_vm = vm_eq[mask]
        sl_bh = bh_eq[mask]
        if len(sl_vm) < 5:
            continue
        mv = compute_metrics(sl_vm, periods_per_year=periods_per_year)
        mb = compute_metrics(sl_bh, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": name,
                "VM_sharpe": mv.sharpe,
                "BH_sharpe": mb.sharpe,
                "VM_cagr": mv.cagr,
                "BH_cagr": mb.cagr,
                "VM_maxdd": mv.max_drawdown,
                "BH_maxdd": mb.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------


def fmt_metrics(label: str, m: BTOut) -> str:
    calmar = m.cagr / abs(m.max_dd) if m.max_dd < 0 else 0.0
    return (
        f"{label:<28}  Sharpe={m.sharpe:+.2f}  CAGR={m.cagr:+.2%}  "
        f"MaxDD={m.max_dd:+.2%}  Calmar={calmar:+.2f}  TotRet={m.total_return:+.2%}"
    )


def parameter_grid(
    bars: pd.DataFrame,
    vol_windows: list[int],
    target_vols: list[float],
    fees_bps: float,
    periods_per_year: int,
    max_leverage: float = 1.5,
) -> pd.DataFrame:
    rows: list[dict[str, float]] = []
    for w in vol_windows:
        for tv in target_vols:
            strat = VolManaged(
                vol_window=w,
                target_vol=tv,
                max_leverage=max_leverage,
                periods_per_year=periods_per_year,
                cross_sectional_cap=False,
            )
            out = run_vol_managed(bars, strat, fees_bps, periods_per_year)
            rows.append(
                {
                    "vol_window": w,
                    "target_vol": tv,
                    "sharpe": out.sharpe,
                    "cagr": out.cagr,
                    "max_dd": out.max_dd,
                    "total_ret": out.total_return,
                }
            )
    return pd.DataFrame(rows)


def baseline_buy_hold(bars: pd.DataFrame, fees_bps: float) -> BTOut:
    """Plain long-only buy-and-hold for the same period (single trade, no rebal)."""
    close = bars["close"].astype(float).reset_index(drop=True)
    w = pd.Series(1.0, index=close.index)
    eq = equity_curve_from_weight(bars, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=252)
    return BTOut(eq, m.sharpe, m.cagr, m.max_drawdown, m.total_return, m.sortino)


# ---------------------------------------------------------------------------
# Existing-strategy reference equity for correlation matrix
# ---------------------------------------------------------------------------


def existing_strategy_curves(bars: pd.DataFrame, fees_bps: float) -> dict[str, pd.Series]:
    """Run a handful of existing strategies on the same bars for correlation."""
    out: dict[str, pd.Series] = {}

    # SmaCrossover: signal-based
    sma = SmaCrossover(fast=20, slow=100)
    sig = sma.signals(bars)
    out["SmaCrossover"] = equity_curve_from_signal(bars, sig.long_entries, sig.long_exits, fees_bps)

    # BBReversion: signal-based
    bb = BBReversion(bb_window=20, trend_window=100, max_hold=10)
    sig = bb.signals(bars)
    out["BBReversion"] = equity_curve_from_signal(bars, sig.long_entries, sig.long_exits, fees_bps)

    # Buy-and-hold
    out["BuyHold"] = baseline_buy_hold(bars, fees_bps).equity

    # Donchian trend (multi-asset portfolio strategy, but accepts a single-col frame).
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100)
    close = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    weights = tf.target_weights(close)["X"].reset_index(drop=True)
    out["Donchian"] = equity_curve_from_weight(bars, weights, fees_bps)

    return out


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    """Day-on-day return correlation matrix."""
    df = pd.DataFrame({name: eq.pct_change().fillna(0.0).values for name, eq in curves.items()})
    return df.corr()


# ---------------------------------------------------------------------------
# Main: per-symbol report
# ---------------------------------------------------------------------------


@dataclass
class SymbolSpec:
    name: str
    fetch: Callable[[], pd.DataFrame]
    start: str
    end: str | None
    fees_bps: float
    periods_per_year: int
    is_traditional: bool
    is_acceptance_anchor: bool  # only True for the main equity / FX anchors


def main() -> None:
    pd.options.display.width = 130
    pd.options.display.max_columns = 30

    specs: list[SymbolSpec] = [
        SymbolSpec("SPY", lambda: fetch_spy(), "2000-09-01", "2025-09-01", 5.0, 252, True, True),
        SymbolSpec(
            "GBPUSD", lambda: fetch_fx("GBPUSD"), "2000-09-01", "2025-12-31", 2.0, 252, True, True
        ),
        SymbolSpec(
            "USDJPY", lambda: fetch_fx("USDJPY"), "2000-09-01", "2025-12-31", 2.0, 252, True, True
        ),
        SymbolSpec(
            "EURUSD", lambda: fetch_fx("EURUSD"), "2000-09-01", "2025-12-31", 2.0, 252, True, False
        ),
        SymbolSpec(
            "BTC", lambda: fetch_coin("btc"), "2019-01-01", "2025-12-31", 10.0, 365, False, False
        ),
        SymbolSpec(
            "ETH", lambda: fetch_coin("eth"), "2019-01-01", "2025-12-31", 10.0, 365, False, False
        ),
    ]

    for spec in specs:
        print("=" * 90)
        flag = "TRADITIONAL" if spec.is_traditional else "CRYPTO (cross-check only)"
        anchor = "  [ACCEPTANCE ANCHOR]" if spec.is_acceptance_anchor else ""
        print(f"### {spec.name} — {flag}{anchor}")
        bars_full = slice_window(spec.fetch(), spec.start, spec.end)
        # Drop NaN close so the cumprod returns make sense
        bars_full = bars_full.dropna(subset=["close"]).reset_index(drop=True)
        if len(bars_full) < 252 * 3:
            print(f"  insufficient data ({len(bars_full)} bars), skipping")
            continue
        print(
            f"  window: {bars_full['ts'].iloc[0].date()} -> {bars_full['ts'].iloc[-1].date()}"
            f"   n={len(bars_full)}"
        )

        # ---------- Defaults ----------
        defaults = VolManaged(
            vol_window=22,
            target_vol=0.15,
            max_leverage=1.5,
            periods_per_year=spec.periods_per_year,
            cross_sectional_cap=False,
        )
        full = run_vol_managed(bars_full, defaults, spec.fees_bps, spec.periods_per_year)
        bh = baseline_buy_hold(bars_full, spec.fees_bps)
        print()
        print("  full-sample (default params):")
        print("    " + fmt_metrics("VolManaged 22 / 15 % / 1.5x", full))
        print("    " + fmt_metrics("Buy-and-hold", bh))

        # ---------- 70/30 OOS ----------
        _, test = split_70_30(bars_full)
        oos = run_vol_managed(test, defaults, spec.fees_bps, spec.periods_per_year)
        bh_oos = baseline_buy_hold(test, spec.fees_bps)
        print()
        print(f"  70/30 OOS  ({test['ts'].iloc[0].date()} -> {test['ts'].iloc[-1].date()}):")
        print("    " + fmt_metrics("VolManaged OOS", oos))
        print("    " + fmt_metrics("BuyHold OOS", bh_oos))

        # ---------- 5-fold expanding walk-forward ----------
        print()
        print("  expanding walk-forward (5 folds, no per-fold tuning):")
        fold_rows: list[dict[str, float | str]] = []
        for k, (_, test_k) in enumerate(expanding_folds(bars_full, n_folds=5, min_train_frac=0.4)):
            out = run_vol_managed(test_k, defaults, spec.fees_bps, spec.periods_per_year)
            bh_k = baseline_buy_hold(test_k, spec.fees_bps)
            fold_rows.append(
                {
                    "fold": k + 1,
                    "window": (f"{test_k['ts'].iloc[0].date()} to {test_k['ts'].iloc[-1].date()}"),
                    "vm_sharpe": out.sharpe,
                    "bh_sharpe": bh_k.sharpe,
                    "vm_maxdd": out.max_dd,
                    "bh_maxdd": bh_k.max_dd,
                }
            )
        print(pd.DataFrame(fold_rows).to_string(index=False))

        # ---------- Parameter grid ----------
        print()
        print("  parameter grid (vol_window x target_vol, full-sample Sharpe):")
        grid = parameter_grid(
            bars_full,
            vol_windows=[10, 15, 22, 30, 45],
            target_vols=[0.10, 0.15, 0.20],
            fees_bps=spec.fees_bps,
            periods_per_year=spec.periods_per_year,
            max_leverage=1.5,
        )
        pivot = grid.pivot(index="vol_window", columns="target_vol", values="sharpe")
        print(pivot.to_string(float_format=lambda x: f"{x:+.2f}"))

        # ---------- Regime breakdown VM vs BH ----------
        print()
        print("  regime breakdown VM vs BH (full sample, default params):")
        vm_eq_ts = full.equity.copy()
        vm_eq_ts.index = bars_full["ts"].values
        bh_eq_ts = bh.equity.copy()
        bh_eq_ts.index = bars_full["ts"].values
        rb = regime_compare(vm_eq_ts, bh_eq_ts, REGIMES, spec.periods_per_year)
        if not rb.empty:
            with pd.option_context("display.max_columns", 30, "display.width", 200):
                print(rb.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))

        # ---------- Correlation against existing strategies ----------
        if spec.is_traditional:
            print()
            print("  daily-return correlation vs existing strategies:")
            curves = existing_strategy_curves(bars_full, spec.fees_bps)
            curves["VolManaged"] = full.equity
            corr = correlation_matrix(curves)
            print(corr.to_string(float_format=lambda x: f"{x:+.2f}"))


def basket_test() -> None:
    """Multi-asset basket: SPY + USDJPY + GBPUSD, each VM-targeted independently
    and combined as 1/3 of the row weight. This is the "independent vol sleeves"
    composition described in the strategy module docstring.
    """
    print("=" * 90)
    print("### BASKET: SPY + USDJPY + GBPUSD (1/3 each, independently vol-managed)")
    spy = slice_window(fetch_spy(), "2003-01-01", "2025-08-29").dropna(subset=["close"])
    jpy = slice_window(fetch_fx("USDJPY"), "2003-01-01", "2025-08-29").dropna(subset=["close"])
    gbp = slice_window(fetch_fx("GBPUSD"), "2003-01-01", "2025-08-29").dropna(subset=["close"])

    # Align on the intersection of trading days (SPY's calendar is the bottleneck:
    # US equity holidays). Use SPY's index as the master.
    spy_idx = spy.set_index("ts")["close"]
    jpy_idx = jpy.set_index("ts")["close"]
    gbp_idx = gbp.set_index("ts")["close"]
    panel = pd.concat({"SPY": spy_idx, "USDJPY": jpy_idx, "GBPUSD": gbp_idx}, axis=1).dropna()
    print(f"  aligned panel: {panel.index[0].date()} -> {panel.index[-1].date()}  n={len(panel)}")

    # Per-leg VolManaged sleeves at target_vol=0.15, max_leverage=1.0 each so
    # the row sum stays <= 1.0 after the cross-sectional /3 normalization.
    strat = VolManaged(
        vol_window=22,
        target_vol=0.15,
        max_leverage=1.5,
        cross_sectional_cap=True,
        periods_per_year=252,
    )
    weights = strat.target_weights(panel)

    # Daily portfolio return: shift weights by 1 then dot with asset returns.
    w_exec = weights.shift(1).fillna(0.0)
    asset_rets = panel.pct_change().fillna(0.0)
    port_ret = (w_exec * asset_rets).sum(axis=1)
    # Per-leg turnover cost at 5 bps SPY / 2 bps FX (use the heavier 5 bps as
    # the overall basket cost — conservative).
    fees_bps = 5.0
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * fees_bps / 1e4
    eq = 10_000 * (1.0 + port_ret - cost).cumprod()
    metrics = compute_metrics(eq, periods_per_year=252)
    print(
        f"  Basket VM  Sharpe={metrics.sharpe:+.2f}  CAGR={metrics.cagr:+.2%}  "
        f"MaxDD={metrics.max_drawdown:+.2%}  Calmar={metrics.calmar:+.2f}"
    )

    # Equal-weight BH on the three assets — fair baseline.
    bh_eq_w = pd.DataFrame(1.0 / 3, index=panel.index, columns=panel.columns)
    bh_ret = (bh_eq_w.shift(1).fillna(0.0) * asset_rets).sum(axis=1)
    bh_eq = 10_000 * (1.0 + bh_ret).cumprod()
    bh_metrics = compute_metrics(bh_eq, periods_per_year=252)
    print(
        f"  Equal-Weight BH  Sharpe={bh_metrics.sharpe:+.2f}  CAGR={bh_metrics.cagr:+.2%}  "
        f"MaxDD={bh_metrics.max_drawdown:+.2%}  Calmar={bh_metrics.calmar:+.2f}"
    )

    # 70/30 OOS split
    cut = int(len(panel) * 0.7)
    panel_oos = panel.iloc[cut:]
    w_oos = w_exec.iloc[cut:]
    rets_oos = panel_oos.pct_change().fillna(0.0)
    port_oos = (w_oos * rets_oos).sum(axis=1)
    turnover_oos = w_oos.diff().abs().sum(axis=1).fillna(0.0)
    cost_oos = turnover_oos * fees_bps / 1e4
    eq_oos = 10_000 * (1.0 + port_oos - cost_oos).cumprod()
    oos = compute_metrics(eq_oos, periods_per_year=252)
    bh_oos_ret = (1.0 / 3 * rets_oos).sum(axis=1)
    bh_oos_eq = 10_000 * (1.0 + bh_oos_ret).cumprod()
    bh_oos_m = compute_metrics(bh_oos_eq, periods_per_year=252)
    print()
    print(f"  70/30 OOS  ({panel_oos.index[0].date()} -> {panel_oos.index[-1].date()}):")
    print(
        f"    Basket VM OOS  Sharpe={oos.sharpe:+.2f}  CAGR={oos.cagr:+.2%}  "
        f"MaxDD={oos.max_drawdown:+.2%}  Calmar={oos.calmar:+.2f}"
    )
    print(
        f"    EW BH      OOS  Sharpe={bh_oos_m.sharpe:+.2f}  CAGR={bh_oos_m.cagr:+.2%}  "
        f"MaxDD={bh_oos_m.max_drawdown:+.2%}  Calmar={bh_oos_m.calmar:+.2f}"
    )

    # Regime breakdown
    print()
    print("  basket regime breakdown VM vs BH:")
    vm_eq_ts = eq.copy()
    bh_eq_ts = bh_eq.copy()
    rb = regime_compare(vm_eq_ts, bh_eq_ts, REGIMES, 252)
    if not rb.empty:
        with pd.option_context("display.max_columns", 30, "display.width", 200):
            print(rb.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))


if __name__ == "__main__":
    main()
    basket_test()
