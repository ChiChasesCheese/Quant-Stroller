"""Validation harness for TSMOMVolTargeted: walk-forward OOS, parameter
stability, regime breakdown, and correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold on the
traditional-market table; crypto is supporting evidence only):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability on >=1 stock or FX.
  2. Equity-curve correlation with existing trend/reversion strategies < 0.4.
  3. Strong regime sub-period performance (esp. 2022 bear) with a clean
     economic story.

The strategy ships with literature defaults (mom_lookback=252, vol_window=60,
target_vol=0.10). The grid search below exists to verify stability around
those defaults, NOT to pick a winning parameter set.

Usage::

    uv run python research/tsmom_vt_backtest.py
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

from data_loader import fetch_aapl, fetch_coin, fetch_fx, fetch_spx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.tsmom_vt import TSMOMVolTargeted

# ---------------------------------------------------------------------------
# Lightweight close-to-close target-weight backtester. We avoid vectorbt here
# so we can run thousands of (param x market x window) cells without per-call
# overhead. Matches the contract of quant.backtest.portfolio_engine:
#
#   weight_t (computed from close[:t+1])
#       -> shift by 1 (causal execution lag)
#       -> apply to next-bar return
#       -> charge fee on |Δw|
# ---------------------------------------------------------------------------


def portfolio_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Run a target-weight panel through a cash-shared portfolio.

    Causality: weight[t] -> shift(1) -> w_exec[t] = w[t-1]. Return at t is
    realized from close[t-1] -> close[t]. Cost charged when w_exec changes.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close / weights index mismatch")
    w = weights.shift(1).fillna(0.0)
    rets = close.ffill().pct_change().fillna(0.0)
    port_ret = (w * rets).sum(axis=1)
    # L1 turnover (sum of |Δw_i|) -> per-bar transaction cost.
    turnover = (w.diff().abs().sum(axis=1)).fillna(w.iloc[0].abs().sum())
    cost = turnover * (fees_bps / 1e4)
    net = port_ret - cost
    return init_cash * (1.0 + net).cumprod()


@dataclass
class PortOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_panel(
    close: pd.DataFrame,
    strat: TSMOMVolTargeted,
    fees_bps: float,
    periods_per_year: int,
) -> PortOut:
    w = strat.target_weights(close)
    eq = portfolio_equity(close, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return PortOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. We do NOT tune parameters between folds —
# TSMOM defaults are literature constants (Moskowitz-Ooi-Pedersen 2012,
# AQR convention). Walk-forward is here to prove the strategy is not
# regime-dependent, not to search for the best params.
# ---------------------------------------------------------------------------


def walk_forward_70_30(
    close: pd.DataFrame,
    make_strat: Callable[[], TSMOMVolTargeted],
    fees_bps: float,
    ppy: int,
) -> tuple[PortOut, PortOut]:
    n = len(close)
    cut = int(n * 0.7)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        run_panel(train, make_strat(), fees_bps, ppy),
        run_panel(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], TSMOMVolTargeted],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 500,
) -> pd.DataFrame:
    """Expanding-window: fold i has train = close[:cut_i], test = close[cut_i:cut_{i+1}].

    Each fold runs the strategy fresh on its test slice; no in-sample fitting,
    so this is purely a *time-period robustness* check, not a fold-CV.

    Note: the strategy needs `mom_lookback` bars of history before any signal
    can fire. We ensure the test slice itself contains at least mom_lookback
    bars of warmup so the OOS Sharpe is computed on bars where the strategy
    is actually trading.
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
        # Feed the strategy the full prefix so its momentum lookback is satisfied,
        # then slice the equity curve to the OOS window. This is honest: at the
        # start of an OOS slice we already have a real momentum signal.
        full = close.iloc[:b]
        w = make_strat().target_weights(full)
        eq_full = portfolio_equity(full, w, fees_bps)
        eq = eq_full.iloc[a:b]
        m = compute_metrics(eq, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep. Run TSMOMVolTargeted across a 3x3 grid around
# the literature centre (mom_lookback 126/189/252, vol_window 30/60/120) and
# check Sharpe is stable. The strategy is acceptable only if perturbing the
# parameters by half / double does not move Sharpe by more than ~30% of the
# central value.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    close: pd.DataFrame, fees_bps: float, ppy: int, periods_per_year: int
) -> pd.DataFrame:
    mom_grid = [126, 189, 252, 315]
    vol_grid = [30, 60, 90, 120]
    out = []
    for ml in mom_grid:
        row: dict[str, float] = {"mom_lookback": float(ml)}
        for vw in vol_grid:
            strat = TSMOMVolTargeted(
                mom_lookback=ml,
                vol_window=vw,
                target_vol=0.10,
                periods_per_year=periods_per_year,
            )
            r = run_panel(close, strat, fees_bps, ppy)
            row[f"vw_{vw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("mom_lookback")


# ---------------------------------------------------------------------------
# Regime breakdown.  Same 7-bucket calendar as bb_reversion_backtest.py
# so the two strategies can be compared apples-to-apples in research notes.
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
# Correlation baselines: buy-and-hold, BBReversion (already in main),
# Donchian-breakout (the closest trend-following analogue to TSMOM-VT in
# the existing codebase). All on the same single-asset bar frame.
# ---------------------------------------------------------------------------


def donchian_weight(
    close: pd.DataFrame, entry_lookback: int = 20, exit_lookback: int = 10
) -> pd.DataFrame:
    roll_hi = close.rolling(entry_lookback).max().shift(1)
    roll_lo = close.rolling(exit_lookback).min().shift(1)
    entry = (close > roll_hi).astype(float)
    exit_ = (close < roll_lo).astype(float)
    state_events = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    state_events = state_events.mask(entry > 0, 1.0)
    state_events = state_events.mask(exit_ > 0, 0.0)
    return state_events.ffill().fillna(0.0)


def bb_reversion_equity_single_asset(
    bars: pd.DataFrame, fees_bps: float
) -> pd.Series:
    """Run the existing BBReversion strategy as a single-asset bar frame to
    produce a comparable equity curve. Used only for the correlation matrix."""
    strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    sig = strat.signals(bars)
    n = len(bars)
    close = bars["close"].astype(float).reset_index(drop=True)
    entries = sig.long_entries.reset_index(drop=True).astype(bool)
    exits = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if entries.iloc[t]:
            cur = 1.0
        elif exits.iloc[t]:
            cur = 0.0
        state[t] = cur
    w = np.empty(n)
    w[0] = 0.0
    w[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    turnover = np.zeros(n)
    turnover[0] = abs(w[0])
    turnover[1:] = np.abs(np.diff(w))
    net = w * rets - turnover * (fees_bps / 1e4)
    return pd.Series(10_000.0 * np.cumprod(1.0 + net), index=bars["ts"].reset_index(drop=True))


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def _bars_to_close_panel(bars: pd.DataFrame, name: str) -> pd.DataFrame:
    """Wide-panel adapter: take a single-asset bars frame and turn it into a
    1-column close panel keyed by ts. TSMOM-VT (PortfolioStrategy) consumes
    this format."""
    return bars.set_index("ts")[["close"]].rename(columns={"close": name})


def evaluate(
    label: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    periods_per_year: int | None = None,
) -> dict[str, object]:
    """Run the canonical battery (full / WF / grid / regime / corr) on one market.

    periods_per_year defaults to ppy. They can differ if the strategy's
    annualization base ought to be different from the metrics base, but for
    daily data they should match (252 for equity/FX, 365 for crypto).
    """
    if periods_per_year is None:
        periods_per_year = ppy
    close = _bars_to_close_panel(bars, label)

    print(
        f"\n[{label}]  rows={len(close)}  "
        f"range={close.index[0].date()}->{close.index[-1].date()}  "
        f"fees={fees_bps}bps  ppy={ppy}"
    )

    base = TSMOMVolTargeted(
        mom_lookback=252, vol_window=60, target_vol=0.10, periods_per_year=periods_per_year
    )
    full = run_panel(close, base, fees_bps, ppy)
    print(
        f"  full-sample TSMOM-VT(L252/W60/v0.10):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:7.2%}"
    )

    train, test = walk_forward_70_30(
        close,
        lambda: TSMOMVolTargeted(
            mom_lookback=252, vol_window=60, target_vol=0.10, periods_per_year=periods_per_year
        ),
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    try:
        folds = expanding_walk_forward(
            close,
            lambda: TSMOMVolTargeted(
                mom_lookback=252,
                vol_window=60,
                target_vol=0.10,
                periods_per_year=periods_per_year,
            ),
            fees_bps=fees_bps,
            ppy=ppy,
            n_folds=5,
            min_train=500,
        )
        pos_folds = int((folds["sharpe"] > 0).sum())
        print(
            f"  expanding walk-forward {len(folds)} folds  "
            f"{pos_folds}/{len(folds)} positive Sharpe  "
            f"mean={folds['sharpe'].mean():+.2f}  median={folds['sharpe'].median():+.2f}"
        )
        print(folds.round(3).to_string())
    except ValueError as e:
        print(f"  expanding walk-forward skipped: {e}")
        folds = pd.DataFrame()

    grid = param_grid_sharpe(close, fees_bps, ppy, periods_per_year=periods_per_year)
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

    # Baselines for correlation
    bh_close = close.iloc[:, 0]
    bh_eq = bh_close.ffill() / bh_close.dropna().iloc[0] * 10_000.0
    donch_w = donchian_weight(close, 20, 10)
    donch_eq = portfolio_equity(close, donch_w, fees_bps)
    bb_eq = bb_reversion_equity_single_asset(bars, fees_bps)
    # Align BB's ts-indexed Series with the close-panel's index.
    bb_eq.index = close.index

    corr = returns_corr_matrix(
        {
            "TSMOM-VT": full.equity,
            "BBReversion": bb_eq,
            "Donchian": donch_eq,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"Donchian Sharpe={compute_metrics(donch_eq, periods_per_year=ppy).sharpe:5.2f}  "
        f"BB-Rev Sharpe={compute_metrics(bb_eq, periods_per_year=ppy).sharpe:5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
        "folds": folds,
    }


def main() -> None:
    # -----------------------------  TRADITIONAL  -----------------------------
    # AAPL: 1980-2024 daily OHLC. Includes 2000 dot-com bust, 2008 GFC,
    # 2020 COVID crash, 2022 bear, recovery. 44 years of data, perfect for TSMOM.
    aapl = slice_window(fetch_aapl(), "2005-01-01", "2024-11-29")
    # SPX (S&P-500 reconstruction). Close-only; sufficient for TSMOM-VT since
    # it is a close-to-close return strategy.
    spx = slice_window(fetch_spx(), "2005-01-01", "2025-12-19")
    # EUR/USD. Forex, 252 ppy, fees 2 bps.
    eur = slice_window(fetch_fx("EURUSD"), "2013-01-01", "2022-03-04")

    header("AAPL (US stock) / 2005-2024 / fees=5 bps / 252 ppy")
    aapl_res = evaluate("AAPL", aapl, fees_bps=5.0, ppy=252)

    header("SPX (S&P-500 close reconstruction) / 2005-2025 / fees=5 bps / 252 ppy")
    spx_res = evaluate("SPX", spx, fees_bps=5.0, ppy=252)

    header("EUR/USD (forex) / 2013-2022 / fees=2 bps / 252 ppy")
    eur_res = evaluate("EURUSD", eur, fees_bps=2.0, ppy=252)

    # -----------------------------  CRYPTO  (supporting evidence only) --------
    btc = slice_window(fetch_coin("btc"), "2017-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2018-01-01", "2026-04-30")

    header("BTC (crypto / cross-check) / 2017-2026 / fees=10 bps / 365 ppy")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    header("ETH (crypto / cross-check) / 2018-2026 / fees=10 bps / 365 ppy")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # ------------------------------------------------------------------
    # Acceptance criteria summary. Decision is driven by AAPL/SPX/EURUSD;
    # BTC/ETH are reported as supporting evidence but not as the verdict.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY  (traditional markets decide)")
    print(f"  {'market':10s} | {'OOS Sharpe':>10s} | {'OOS MaxDD':>10s} | {'|corr|_avg':>10s} | {'verdict':s}")
    for r in (aapl_res, spx_res, eur_res, btc_res, eth_res):
        corr_df = r["corr"]
        assert isinstance(corr_df, pd.DataFrame)
        avg_corr = corr_df.loc["TSMOM-VT", ["BBReversion", "Donchian"]].abs().mean()
        test_out = r["test"]
        assert isinstance(test_out, PortOut)
        oos_sharpe = test_out.sharpe
        oos_dd = test_out.max_dd
        is_trad = r["label"] in {"AAPL", "SPX", "EURUSD"}
        tag = "trad" if is_trad else "crypto"
        print(
            f"  {r['label']:10s} | "
            f"{oos_sharpe:+10.2f} | "
            f"{oos_dd:+10.2%} | "
            f"{avg_corr:10.2f} | "
            f"{tag}"
        )


if __name__ == "__main__":
    main()
