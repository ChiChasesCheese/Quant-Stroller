"""Validation harness for TSMomentum: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing portfolio strategies.

Primary acceptance market: a 6-currency G10 FX basket vs USD
(EUR / JPY / GBP / AUD / CAD / CHF) sampled at daily close from
``datasets/exchange-rates``. Crypto (BTC + ETH) is run only as a
robustness side-check, per task discipline ("crypto cannot anchor
acceptance").

Acceptance criteria reminder (per task spec — at least one must hold on
the traditional market):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation vs existing strategies < 0.4.
  3. Strong regime sub-period story (e.g. 2022 USD-bull, 2023-24 ease).

Usage::

    uv run python research/tsmom_backtest.py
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

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.tsmom import TSMomentum

# ---------------------------------------------------------------------------
# A lean close-to-close portfolio backtester. We avoid vectorbt here for the
# same reason ``bb_reversion_backtest`` does: the OOS / parameter / regime
# sweeps run hundreds of (universe x window x params) cells; vbt's per-call
# overhead would dominate. Causality is enforced by ``weights.shift(1)``,
# matching ``PortfolioEngine``.
# ---------------------------------------------------------------------------


def portfolio_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Equity curve for a target-weight panel, with per-trade fees on turnover.

    The shift on weights is the *execution lag*: weights computed at the end
    of bar t (using close[:t+1]) trade at the close of t+1 — same convention
    as ``PortfolioEngine``.
    """
    close_f = close.ffill()
    rets = close_f.pct_change().fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    port_ret = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fees_bps / 1e4)
    net = port_ret - cost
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


def run_portfolio(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = portfolio_equity(close, w, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


def metrics_of(eq: pd.Series, ppy: int) -> BacktestResult:
    return compute_metrics(eq, periods_per_year=ppy)


# ---------------------------------------------------------------------------
# Universe assembly: align a set of single-asset bars onto a common UTC
# trading-day index, build the wide close panel.
# ---------------------------------------------------------------------------


def fx_panel(start: str, end: str | None = None) -> pd.DataFrame:
    """6 G10 FX vs USD, daily close, common index (intersection of dates).

    We use the intersection (inner-join) so every bar has every leg present —
    avoids spurious NaNs that would shift the inverse-vol denominator.
    """
    codes = ["EUR", "JPY", "GBP", "AUD", "CAD", "CHF"]
    bars = {c: slice_window(fetch_fx(c), start, end) for c in codes}
    closes = {c: b.set_index("ts")["close"] for c, b in bars.items()}
    panel = pd.concat(closes, axis=1, join="inner").sort_index()
    panel.columns = codes
    return panel


def crypto_panel(start: str, end: str | None = None) -> pd.DataFrame:
    """BTC + ETH daily close, common index. Robustness cross-check only."""
    codes = ["btc", "eth"]
    bars = {c: slice_window(fetch_coin(c), start, end) for c in codes}
    closes = {c: b.set_index("ts")["close"] for c, b in bars.items()}
    panel = pd.concat(closes, axis=1, join="inner").sort_index()
    panel.columns = [c.upper() for c in codes]
    return panel


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. We do not tune parameters: defaults are
# Moskowitz-Ooi-Pedersen literature values. Walk-forward proves the strategy
# is not regime-dependent on the train/test split.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], PortfolioStrategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        run_portfolio(train, make_strat(), fees_bps, ppy),
        run_portfolio(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PortfolioStrategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 252,
) -> pd.DataFrame:
    """Expanding-window 5-fold walk-forward — sub-period robustness check."""
    n = len(close)
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 60:
            continue
        r = run_portfolio(sub, make_strat(), fees_bps, ppy)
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
# Parameter robustness sweep. Three neighbouring values on each of the two
# main knobs (lookback, vol_window). The aim is to confirm the strategy is
# not perched on a single (L, V) cell.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    lb_grid = [63, 126, 189, 252]
    vw_grid = [30, 60, 90, 120]
    out = []
    for lb in lb_grid:
        row: dict[str, float] = {"lookback": float(lb)}
        for vw in vw_grid:
            strat = TSMomentum(lookback=lb, vol_window=vw, holding_period=21, periods_per_year=ppy)
            r = run_portfolio(close, strat, fees_bps, ppy)
            row[f"vol_{vw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("lookback")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 pre-COVID": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 USD bull / hike cycle": ("2022-01-01", "2022-12-31"),
    "2023 disinflation": ("2023-01-01", "2023-12-31"),
    "2024 plateau": ("2024-01-01", "2024-12-31"),
    "2025 easing cycle": ("2025-01-01", "2025-12-31"),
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
        m = metrics_of(sub, ppy)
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
# Correlation against existing portfolio strategies. We compare daily returns
# of TSMomentum vs TrendFollowing (Donchian) and CSMomentum on the SAME
# universe — these are the closest cousins in the repo and the ones a
# multi-strategy allocator would weigh against.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


def buy_and_hold_equity(close: pd.DataFrame, init_cash: float = 10_000.0) -> pd.Series:
    """Equal-weight buy-and-hold baseline on the same universe."""
    n = close.shape[1]
    w = pd.DataFrame(1.0 / n, index=close.index, columns=close.columns)
    return portfolio_equity(close, w, fees_bps=0.0, init_cash=init_cash)


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  bars={len(close)}  universe={list(close.columns)}  "
        f"range={close.index[0].date()}->{close.index[-1].date()}"
    )

    base = TSMomentum(
        lookback=126,
        vol_window=60,
        vol_target_per_asset=0.10,
        holding_period=21,
        periods_per_year=ppy,
    )
    full = run_portfolio(close, base, fees_bps, ppy)
    print(
        f"  full-sample TSMomentum(L126/V60/t.10/h21):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        close,
        lambda: TSMomentum(lookback=126, vol_window=60, holding_period=21, periods_per_year=ppy),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        close,
        lambda: TSMomentum(lookback=126, vol_window=60, holding_period=21, periods_per_year=ppy),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=252,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    g_vals = grid.values
    g_min, g_max, g_mean = g_vals.min(), g_vals.max(), g_vals.mean()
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

    # Compare on same universe.
    don = run_portfolio(
        close,
        TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True),
        fees_bps,
        ppy,
    )
    cs = run_portfolio(
        close,
        CSMomentum(lookback=28, top_k=max(1, close.shape[1] // 3), holding_period=7),
        fees_bps,
        ppy,
    )
    bh_eq = buy_and_hold_equity(close)

    corr = returns_corr_matrix(
        {
            "TSMomentum": full.equity,
            "Donchian": don.equity,
            "CSMomentum": cs.equity,
            "EWBuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    bh_sharpe = metrics_of(bh_eq, ppy).sharpe
    print(
        f"  baseline strats on this universe:  "
        f"Donchian Sharpe={don.sharpe:5.2f}  CSMomentum Sharpe={cs.sharpe:5.2f}  "
        f"EWBuyHold Sharpe={bh_sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
        "baselines": {"donchian": don, "csmom": cs, "bh": bh_eq},
    }


def main() -> None:
    # ===========================================================
    # PRIMARY MARKET: FX (traditional, the only one acceptance is judged on)
    # ===========================================================
    fx = fx_panel("2019-01-01", "2026-04-30")
    header(f"FX BASKET (6 G10 vs USD) / fees=2 bps / 252 ppy / rows={len(fx)}")
    fx_res = evaluate("FX-6", fx, fees_bps=2.0, ppy=252)

    # ===========================================================
    # ROBUSTNESS SIDE-CHECK: BTC + ETH (crypto cross-validation only)
    # Per task discipline, this CANNOT enter acceptance. Crypto rocketship
    # makes any long-bias strategy look good; reported for sanity.
    # ===========================================================
    crypto = crypto_panel("2019-01-01", "2026-04-30")
    header(
        f"CRYPTO BASKET (BTC+ETH) — robustness only, NOT scoring / "
        f"fees=10 bps / 365 ppy / rows={len(crypto)}"
    )
    crypto_res = evaluate("CRYPTO", crypto, fees_bps=10.0, ppy=365)

    # ===========================================================
    # ACCEPTANCE SUMMARY — judged on traditional market (FX) only.
    # ===========================================================
    header("ACCEPTANCE CRITERIA SUMMARY (FX is the scoring market)")
    for r in (fx_res, crypto_res):
        avg_corr = (
            r["corr"].loc["TSMomentum", ["Donchian", "CSMomentum"]].abs().mean()  # type: ignore[index]
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:7s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ trend|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
