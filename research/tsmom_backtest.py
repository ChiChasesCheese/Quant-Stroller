"""Validation harness for TimeSeriesMomentum: walk-forward OOS, parameter
stability, regime breakdown, multi-asset portfolio, and correlation against
existing strategies.

The primary validation markets per the round-spec are FX pairs and gold
(traditional markets). Crypto is run only as a robustness cross-check.

Acceptance criteria (at least one on traditional markets):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance, especially the 2022 bear.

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

from data_loader import fetch_coin, fetch_fx_extended, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.tsmom import TimeSeriesMomentum

# ---------------------------------------------------------------------------
# Long/short backtest with optional inverse-vol position sizing.
#
# Why inline instead of VBTEngine: the repo's engines are long-only; TSMOM's
# whole point is to capture downside trends via shorts. The inline harness
# below is ~30 lines of pure numpy, fully causal, supports both ±1 sign and
# vol-scaled sizing. The corresponding logic for BBReversion / SmaCrossover
# (the two long-only baselines we correlate against) is the same routine
# with negative-state masked off — so the correlation comparison is apples
# to apples.
# ---------------------------------------------------------------------------


def _signed_state_series(strat: Strategy, bars: pd.DataFrame) -> pd.Series:
    """Reduce a Strategy.Signal back to a continuous ±1 / 0 state vector.

    Long entry → state = +1, long exit → state = 0; same for short side.
    Conflicts resolved entry-priority (matches the strategy ABC convention).
    """
    sig: Signal = strat.signals(bars)
    n = len(bars)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    le = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    lx = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    if sig.short_entries is not None:
        se = sig.short_entries.reset_index(drop=True).astype(bool).to_numpy()
        sx = sig.short_exits.reset_index(drop=True).astype(bool).to_numpy()
    else:
        se = np.zeros(n, dtype=bool)
        sx = np.zeros(n, dtype=bool)
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif se[t]:
            cur = -1.0
        elif (lx[t] and cur > 0) or (sx[t] and cur < 0):
            cur = 0.0
        state[t] = cur
    return pd.Series(state, index=bars["ts"].reset_index(drop=True))


def equity_curve_longshort(
    bars: pd.DataFrame,
    state: pd.Series,
    fees_bps: float,
    *,
    vol_target: float | None = None,
    vol_lookback: int = 60,
    periods_per_year: int = 252,
    max_leverage: float = 2.0,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Vectorized close-to-close PnL with optional inverse-vol scaling.

    Args:
        bars: bar frame (must have ``ts`` and ``close``).
        state: causal position state in [-1, 0, +1] aligned with ``bars``.
        fees_bps: per-trade fee in basis points, applied on each side of
            a position change (so a flip from +1 to -1 pays ``2 * fees_bps``).
        vol_target: target annualized volatility for the position. If None,
            position size = state (binary ±1). If set (e.g. 0.15 = 15%
            annualized), position size = state x min(vol_target / sigma,
            max_leverage), where sigma is the rolling annualized stdev.
        vol_lookback: rolling window for sigma.
        periods_per_year: 252 for stocks/forex, 365 for crypto.
        max_leverage: cap on the inverse-vol multiplier (avoids extreme
            leverage in dead-flat regimes).
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    state = state.reset_index(drop=True).astype(float)

    # Causal exec shift: decision at t executes at t+1. Without this we'd
    # be using close[t] in the PnL of bar t and pretending we held the
    # position over it — pure look-ahead.
    pos = state.shift(1, fill_value=0.0)

    if vol_target is not None:
        ret = close.pct_change(fill_method=None)
        sigma_ann = ret.rolling(vol_lookback).std(ddof=0) * np.sqrt(periods_per_year)
        scale = (vol_target / sigma_ann.replace(0.0, np.nan)).clip(upper=max_leverage)
        scale = scale.shift(1, fill_value=0.0).fillna(0.0)
        pos = pos * scale

    rets = close.pct_change(fill_method=None).fillna(0.0).to_numpy()
    pnl = pos.to_numpy() * rets
    fee = fees_bps / 1e4
    turnover = np.zeros(len(close))
    turnover[0] = abs(pos.iloc[0])
    turnover[1:] = np.abs(np.diff(pos.to_numpy()))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    state: pd.Series


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
    vol_target: float | None = None,
) -> BTOut:
    state = _signed_state_series(strat, bars)
    eq = equity_curve_longshort(
        bars,
        state,
        fees_bps,
        vol_target=vol_target,
        periods_per_year=periods_per_year,
    )
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        state=state,
    )


# ---------------------------------------------------------------------------
# Walk-forward / OOS evaluation. TSMOM has fixed canonical parameters
# (Moskowitz-Ooi-Pedersen 2012 spec); we do not tune. Walk-forward is here
# to show the strategy is *regime-robust*, not to search for the best params.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
    vol_target: float | None,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run(train, make_strat(), fees_bps, ppy, vol_target=vol_target),
        run(test, make_strat(), fees_bps, ppy, vol_target=vol_target),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
    vol_target: float | None,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward. Same contract as in bb_reversion_backtest."""
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy, vol_target=vol_target)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter sensitivity. The TSMOM literature uses 12-month lookback and
# monthly rebalance as canonical; we sweep ±50% around those to make sure
# nothing is fragile.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame, fees_bps: float, ppy: int, vol_target: float | None
) -> pd.DataFrame:
    lookback_grid = [126, 189, 252, 315, 378]  # 6 / 9 / 12 / 15 / 18 months
    rebal_grid = [10, 21, 42]  # bi-weekly / monthly / bi-monthly
    out = []
    for lb in lookback_grid:
        row: dict[str, float] = {"lookback": float(lb)}
        for rb in rebal_grid:
            strat = TimeSeriesMomentum(lookback=lb, rebalance=rb, allow_short=True)
            r = run(bars, strat, fees_bps, ppy, vol_target=vol_target)
            row[f"rebal_{rb}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("lookback")


# ---------------------------------------------------------------------------
# Regime breakdown. The round-spec calls out 2020-2021, 2022 (rate-hike bear),
# and 2023-2025 explicitly.
# ---------------------------------------------------------------------------

REGIMES = {
    "2018 risk-off Q4": ("2018-10-01", "2018-12-31"),
    "2019 calm": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 USD weakness": ("2021-01-01", "2021-12-31"),
    "2022 Fed-hike bear": ("2022-01-01", "2022-12-31"),
    "2023 disinflation": ("2023-01-01", "2023-12-31"),
    "2024 cuts pivot": ("2024-01-01", "2024-12-31"),
    "2025-26 YTD": ("2025-01-01", "2026-12-31"),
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
# Correlation against existing repo strategies (long-only).
# We run all candidates on the same bar frame and correlate their daily
# return series. TrendFollowing is the closest "neighbor" (Donchian
# breakout), so the most informative comparison.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Single-asset Donchian breakout (mirrors quant.strategy.trend_following
    behaviour for one symbol, long-only)."""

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


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change(fill_method=None) for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Multi-asset portfolio. Run TSMOM independently on each FX pair, then
# combine with equal risk-budget (sum of positions divided by N). This is
# what AQR actually trades; per-asset numbers are noisier than the basket.
# ---------------------------------------------------------------------------


def multi_asset_tsmom_equity(
    bar_frames: dict[str, pd.DataFrame],
    make_strat: Callable[[], TimeSeriesMomentum],
    *,
    fees_bps: float,
    ppy: int,
    vol_target_per_asset: float,
    init_cash: float = 10_000.0,
) -> tuple[pd.Series, pd.DataFrame]:
    """Run TSMOM per asset, average vol-scaled positions, return basket equity.

    Cash is shared: each asset is allocated 1/N of the capital, runs its own
    vol-scaled TSMOM, and the basket equity is the equal-weight sum of the
    per-asset equity curves. This is the standard AQR "vol-weighted multi-
    asset TSMOM" with one twist — we cap per-asset leverage at 2x so a
    single dead-quiet asset can't blow up the budget.
    """
    n_assets = len(bar_frames)
    cap_per = init_cash / n_assets
    eq_panels: dict[str, pd.Series] = {}
    for sym, bars in bar_frames.items():
        st = _signed_state_series(make_strat(), bars)
        eq = equity_curve_longshort(
            bars,
            st,
            fees_bps=fees_bps,
            vol_target=vol_target_per_asset,
            periods_per_year=ppy,
            init_cash=cap_per,
        )
        eq.index = bars["ts"].reset_index(drop=True)
        eq_panels[sym] = eq
    eq_df = pd.DataFrame(eq_panels)
    # Outer-join on dates, ffill within each asset to handle weekends/holidays.
    eq_df = eq_df.ffill().dropna(how="all")
    basket_eq = eq_df.sum(axis=1).rename("basket")
    return basket_eq, eq_df


# ---------------------------------------------------------------------------
# Drivers.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate_asset(
    label: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    *,
    vol_target: float | None = 0.15,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"fees={fees_bps:.0f} bps  ppy={ppy}  vol_target={vol_target}"
    )

    base = TimeSeriesMomentum(lookback=252, rebalance=21, allow_short=True)
    full = run(bars, base, fees_bps, ppy, vol_target=vol_target)
    print(
        f"  full-sample TSMOM(252/21/L+S):  "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TimeSeriesMomentum(252, 0, 21, allow_short=True),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
        vol_target=vol_target,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+5.2f}, OOS Sharpe={test.sharpe:+5.2f}")
    print(f"                       OOS CAGR={test.cagr:+6.2%}, OOS MaxDD={test.max_dd:+6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TimeSeriesMomentum(252, 0, 21, allow_short=True),
        fees_bps=fees_bps,
        ppy=ppy,
        vol_target=vol_target,
        n_folds=5,
        min_train=400,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy, vol_target=vol_target)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (5x3):  "
        f"min={g_min:+5.2f}  mean={g_mean:+5.2f}  max={g_max:+5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # Correlation against existing long-only strategies on the same bars.
    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy, vol_target=None)
    don = run(
        bars,
        SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10),
        fees_bps,
        ppy,
        vol_target=None,
    )
    bbr = run(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        ppy,
        vol_target=None,
    )
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TSMOM": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bbr.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA={sma.sharpe:+5.2f}  Donchian={don.sharpe:+5.2f}  "
        f"BBR={bbr.sharpe:+5.2f}  "
        f"BuyHold={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # ----------------- Traditional markets (primary anchor) ----------------
    fx_start = "2014-01-01"
    fx_end = "2026-04-30"
    eur = slice_window(fetch_fx_extended("EURUSD"), fx_start, fx_end)
    jpy = slice_window(fetch_fx_extended("USDJPY"), fx_start, fx_end)
    gbp = slice_window(fetch_fx_extended("GBPUSD"), fx_start, fx_end)
    # XAUUSD only has the ejtraderLabs source (no FRED fallback for gold).
    from data_loader import fetch_fx

    xau = slice_window(fetch_fx("XAUUSD"), fx_start, fx_end)

    # FX: ~2 bps round-trip on major pairs is realistic for institutional;
    # we use 2 bps per side (round-trip ~4 bps) to be conservative-ish.
    header("EURUSD / 2014-2026 / fees=2 bps / 252 ppy")
    eur_res = evaluate_asset("EURUSD", eur, fees_bps=2.0, ppy=252)

    header("USDJPY / 2014-2026 / fees=2 bps / 252 ppy")
    jpy_res = evaluate_asset("USDJPY", jpy, fees_bps=2.0, ppy=252)

    header("GBPUSD / 2014-2026 / fees=2 bps / 252 ppy")
    gbp_res = evaluate_asset("GBPUSD", gbp, fees_bps=2.0, ppy=252)

    header("XAUUSD (gold) / 2014-2022 / fees=5 bps / 252 ppy")
    xau_res = evaluate_asset("XAUUSD", xau, fees_bps=5.0, ppy=252)

    # ----------------- Multi-asset FX basket --------------------------------
    header("FX basket: EUR + JPY + GBP (vol-target 10%/asset)")
    pairs = {"EURUSD": eur, "USDJPY": jpy, "GBPUSD": gbp}
    basket_eq, panel = multi_asset_tsmom_equity(
        pairs,
        lambda: TimeSeriesMomentum(252, 0, 21, allow_short=True),
        fees_bps=2.0,
        ppy=252,
        vol_target_per_asset=0.10,
    )
    bm = compute_metrics(basket_eq, periods_per_year=252)
    print(
        f"  basket  Sharpe={bm.sharpe:+5.2f}  CAGR={bm.cagr:+6.2%}  "
        f"MaxDD={bm.max_drawdown:+6.2%}  TotRet={bm.total_return:+6.2%}"
    )
    print("  per-asset terminal equity contribution:")
    for col in panel.columns:
        ser = panel[col].dropna()
        if len(ser) > 1:
            print(f"    {col}: {ser.iloc[-1] / ser.iloc[0] - 1:+.2%}")

    # Basket walk-forward OOS. Honest: train each asset on the first 70%,
    # then evaluate the basket on the held-out 30%. Multi-asset TSMOM is
    # the canonical Moskowitz-Ooi-Pedersen construction — single-asset
    # numbers are noisier.
    bws_is: dict[str, pd.DataFrame] = {}
    bws_oos: dict[str, pd.DataFrame] = {}
    for sym, bars_ in pairs.items():
        n_ = len(bars_)
        cut_ = int(n_ * 0.7)
        bws_is[sym] = bars_.iloc[:cut_].reset_index(drop=True)
        bws_oos[sym] = bars_.iloc[cut_:].reset_index(drop=True)
    basket_is, _ = multi_asset_tsmom_equity(
        bws_is,
        lambda: TimeSeriesMomentum(252, 0, 21, allow_short=True),
        fees_bps=2.0,
        ppy=252,
        vol_target_per_asset=0.10,
    )
    basket_oos, _ = multi_asset_tsmom_equity(
        bws_oos,
        lambda: TimeSeriesMomentum(252, 0, 21, allow_short=True),
        fees_bps=2.0,
        ppy=252,
        vol_target_per_asset=0.10,
    )
    m_is = compute_metrics(basket_is, periods_per_year=252)
    m_oos = compute_metrics(basket_oos, periods_per_year=252)
    print(
        f"  basket WF 70/30  IS Sharpe={m_is.sharpe:+5.2f}  "
        f"OOS Sharpe={m_oos.sharpe:+5.2f}  OOS CAGR={m_oos.cagr:+6.2%}  "
        f"OOS MaxDD={m_oos.max_drawdown:+6.2%}"
    )

    print("  basket regime breakdown:")
    print(regime_breakdown(basket_eq, 252).round(3).to_string())

    # ----------------- Crypto cross-check (robustness only) -----------------
    header("CRYPTO ROBUSTNESS — supplementary evidence only")
    btc = slice_window(fetch_coin("btc"), "2018-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2018-01-01", "2026-04-30")
    btc_res = evaluate_asset("BTC", btc, fees_bps=10.0, ppy=365)
    eth_res = evaluate_asset("ETH", eth, fees_bps=10.0, ppy=365)

    # ----------------- Acceptance summary -----------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY")
    print("  Traditional markets are the anchor; crypto is supplementary.\n")
    rows = []
    for r, label in (
        (eur_res, "EURUSD"),
        (jpy_res, "USDJPY"),
        (gbp_res, "GBPUSD"),
        (xau_res, "XAUUSD"),
        (btc_res, "BTC*"),
        (eth_res, "ETH*"),
    ):
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TSMOM", ["SmaCrossover", "Donchian", "BBReversion"]]
            .abs()
            .mean()
        )
        rows.append(
            {
                "asset": label,
                "full_sharpe": round(full_sharpe, 2),
                "oos_sharpe": round(oos_sharpe, 2),
                "oos_max_dd": f"{oos_dd:.1%}",
                "|corr|_avg": round(avg_corr, 2),
            }
        )
    print(pd.DataFrame(rows).to_string(index=False))
    print(
        f"\n  basket (EUR+JPY+GBP) full-sample:  "
        f"Sharpe={bm.sharpe:+.2f}  MaxDD={bm.max_drawdown:+.1%}"
    )
    print("  (* crypto rows are supplementary; acceptance decided on FX + gold.)")


if __name__ == "__main__":
    main()
