"""Validation harness for TSMOM on G10 FX (primary) + VIX (secondary) +
BTC/ETH (cross-validation only).

Per the task's market-discipline rule, acceptance/rejection is decided on
the *traditional-market* table (FX + VIX). The crypto table is appended at
the bottom as robustness evidence only.

Acceptance criteria (at least one must hold on traditional markets):
  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with a clean economic story.

Usage:

    uv run python research/tsmom_fx_backtest.py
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

from data_loader import fetch_coin, fetch_fx, fetch_vix, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.tsmom import TSMOM

# ---------------------------------------------------------------------------
# Long/short cash-shared simulator.
# vectorbt's targetpercent will short, but the repo's PortfolioEngine assumes
# long-only. Rather than monkey-patch, we keep a self-contained close-to-close
# simulator here, mirroring portfolio_engine.PortfolioEngine's semantics:
#   - weights at row t are decided by close[<=t-1] (we shift by 1 at exec time)
#   - per-asset return at t = close[t] / close[t-1] - 1
#   - per-bar PnL = sum_i w_exec[t, i] * r[t, i]
#   - per-bar cost = fees_bps * sum_i |w_exec[t, i] - w_exec[t-1, i]|
# Returns are deterministic and the equity curve is reproducible.
# ---------------------------------------------------------------------------


def long_short_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not list(close.columns) == list(weights.columns):
        raise ValueError("close and weights must have matching columns")
    close_f = close.ffill()
    rets = close_f.pct_change().fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    port_ret = (w_exec * rets).sum(axis=1)
    turn = w_exec.diff().abs().sum(axis=1)
    # Bar 0: turnover = |w_exec[0]| (opening from cash).
    turn.iloc[0] = w_exec.iloc[0].abs().sum()
    cost = turn * fees_bps / 1e4
    net = port_ret - cost
    eq = init_cash * (1.0 + net).cumprod()
    return eq


def long_only_equity_from_signal(
    bars: pd.DataFrame,
    long_entries: pd.Series,
    long_exits: pd.Series,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Same harness used in bb_reversion_backtest.py — single-asset
    long/flat state machine with causal next-bar fill. Inlined to avoid
    a cross-file import."""
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = long_entries.reset_index(drop=True).astype(bool)
    long_exits = long_exits.reset_index(drop=True).astype(bool)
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
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


# ---------------------------------------------------------------------------
# Wrapper to run a PortfolioStrategy (long-only or signed) on a panel and
# return both equity and metrics.
# ---------------------------------------------------------------------------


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
    eq = long_short_equity(close, w, fees_bps=fees_bps)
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
# Walk-forward OOS. No parameter tuning between folds; TSMOM defaults are
# Moskowitz-Ooi-Pedersen 2012 literature values. This is purely a
# time-period-robustness check.
# ---------------------------------------------------------------------------


def walk_forward_70_30(
    close: pd.DataFrame,
    make_strat: Callable[[], PortfolioStrategy],
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * 0.7)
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
# Parameter-stability sweep around the literature default 252 / 60 / 0.10.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    lookbacks = [126, 189, 252, 315, 378]  # 6M, 9M, 12M, 15M, 18M
    vol_windows = [30, 60, 90, 120]
    out = []
    for lb in lookbacks:
        row: dict[str, float] = {"lookback": float(lb)}
        for vw in vol_windows:
            s = TSMOM(
                lookback_days=lb,
                vol_window=vw,
                target_vol=0.10,
                gross_cap=1.0,
                rebalance_days=21,
                periods_per_year=ppy,
            )
            r = run_portfolio(close, s, fees_bps, ppy)
            row[f"vol_{vw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("lookback")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 USD weak / risk-on": ("2021-01-01", "2021-12-31"),
    "2022 Fed-hike bear": ("2022-01-01", "2022-12-31"),
    "2023 mixed": ("2023-01-01", "2023-12-31"),
    "2024 USD strong": ("2024-01-01", "2024-12-31"),
    "2025-26 cycle high": ("2025-01-01", "2026-12-31"),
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
# Correlation against existing strategies on the *same* close panel.
# All strategies in the repo are long-only multi-asset; we run them on the
# FX panel and compare daily returns.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    """Inner-join daily returns across the curves before correlating."""
    common = None
    for v in curves.values():
        common = v.index if common is None else common.intersection(v.index)
    rets = pd.DataFrame({k: v.reindex(common).pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# FX universe + load helpers.
# ---------------------------------------------------------------------------

# G10 ex-DKK (DKK is hard-pegged to EUR via the ERM2 ±2.25% band, so it
# carries no independent signal).
G10_FX = ["EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK"]


def load_fx_panel(start: str = "2010-01-01", end: str = "2026-04-30") -> pd.DataFrame:
    """Return a (ts-indexed) wide close panel of G10 vs USD, in
    USD-per-unit convention. Holes from publishing holidays are
    ffill-ed to a common daily calendar so all currencies share the
    same index.
    """
    wide = fetch_fx(G10_FX)
    wide = wide.set_index("ts").sort_index()
    wide = wide.loc[
        (wide.index >= pd.Timestamp(start, tz="UTC")) & (wide.index <= pd.Timestamp(end, tz="UTC"))
    ]
    # FRB H.10 has a single-day grid but skips weekends/holidays. Keep
    # business-day grid (no resampling) — we want true publishing days.
    # Just forward-fill scattered NaN cells inside each column.
    wide = wide.ffill()
    return wide


def load_vix_panel(start: str = "2010-01-01", end: str = "2026-04-30") -> pd.DataFrame:
    """VIX-as-panel for engines that want a wide frame."""
    vix = slice_window(fetch_vix(), start, end)
    return vix.set_index("ts")[["close"]].rename(columns={"close": "VIX"})


def load_crypto_panel(start: str = "2018-01-01", end: str = "2026-04-30") -> pd.DataFrame:
    btc = slice_window(fetch_coin("btc"), start, end).set_index("ts")[["close"]]
    eth = slice_window(fetch_coin("eth"), start, end).set_index("ts")[["close"]]
    btc = btc.rename(columns={"close": "BTC"})
    eth = eth.rename(columns={"close": "ETH"})
    panel = btc.join(eth, how="outer").ffill().dropna(how="all")
    return panel


# ---------------------------------------------------------------------------
# Reporting driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def report_panel(
    label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    competitor_curves: dict[str, pd.Series] | None = None,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(close)}  "
        f"range={close.index[0].date()} -> {close.index[-1].date()}  "
        f"cols={list(close.columns)}"
    )

    base = TSMOM(
        lookback_days=252,
        vol_window=60,
        target_vol=0.10,
        gross_cap=1.0,
        rebalance_days=21,
        periods_per_year=ppy,
    )
    full = run_portfolio(close, base, fees_bps, ppy)
    print(
        "  full-sample TSMOM(252/60/0.10/cap1.0/rebal21):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_70_30(
        close,
        lambda: TSMOM(
            lookback_days=252,
            vol_window=60,
            target_vol=0.10,
            gross_cap=1.0,
            rebalance_days=21,
            periods_per_year=ppy,
        ),
        fees_bps,
        ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    try:
        folds = expanding_walk_forward(
            close,
            lambda: TSMOM(
                lookback_days=252,
                vol_window=60,
                target_vol=0.10,
                gross_cap=1.0,
                rebalance_days=21,
                periods_per_year=ppy,
            ),
            fees_bps,
            ppy,
            n_folds=5,
            min_train=365,
        )
        pos = int((folds["sharpe"] > 0).sum())
        print(
            f"  expanding walk-forward {len(folds)} folds — "
            f"{pos}/{len(folds)} positive Sharpe, "
            f"mean={folds['sharpe'].mean():+.2f}  median={folds['sharpe'].median():+.2f}"
        )
        print(folds.round(3).to_string())
    except ValueError as e:
        print(f"  expanding walk-forward skipped: {e}")
        folds = pd.DataFrame()

    grid = param_grid_sharpe(close, fees_bps, ppy)
    g_min, g_mean, g_max = grid.values.min(), grid.values.mean(), grid.values.max()
    spread = (g_max - g_min) / max(abs(g_mean), 1e-9) * 100
    print(
        f"  param-grid Sharpe (5 lookbacks x 4 vol windows):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread:5.0f}% of |mean|"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    competitor_curves = competitor_curves or {}
    competitor_curves = {**competitor_curves, "TSMOM": full.equity}
    corr = returns_corr_matrix(competitor_curves)
    print("  daily-return correlation vs existing strategies on this panel:")
    print(corr.round(3).to_string())

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


# ---------------------------------------------------------------------------
# Competitor strategies on FX panel.
# We run the existing repo strategies on the same FX close panel so the
# correlation matrix in §5 of the research note is apples-to-apples.
# ---------------------------------------------------------------------------


def fx_competitor_curves(close: pd.DataFrame, fees_bps: float, ppy: int) -> dict[str, pd.Series]:
    """Run existing PortfolioStrategy implementations on the FX panel."""
    out: dict[str, pd.Series] = {}

    # TrendFollowing (Donchian breakout, long-only) — directly applicable.
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100)
    w_tf = tf.target_weights(close)
    out["TrendFollow"] = long_short_equity(close, w_tf, fees_bps)

    # CSMomentum — uses ranking; small lookback for the FX universe.
    csm = CSMomentum(lookback=60, top_k=3, holding_period=21)
    w_csm = csm.target_weights(close)
    out["CSMomentum"] = long_short_equity(close, w_csm, fees_bps)

    # RiskParity — inverse-vol weighted long-only basket.
    rp = RiskParity(vol_window=60, rebalance_days=21)
    w_rp = rp.target_weights(close)
    out["RiskParity"] = long_short_equity(close, w_rp, fees_bps)

    # Buy-and-hold the equal-weighted basket (passive benchmark).
    bh = close.ffill()
    bh_norm = bh.div(bh.iloc[0])
    out["BuyHoldEW"] = bh_norm.mean(axis=1) * 10_000.0
    return out


def vix_competitor_curves(
    vix_close: pd.DataFrame, fees_bps: float, ppy: int
) -> dict[str, pd.Series]:
    """Run BB-Reversion (the existing single-asset counter-trend) on VIX
    for an apples-to-apples diversification comparison."""
    out: dict[str, pd.Series] = {}
    bars = vix_close.reset_index().rename(columns={"VIX": "close"})
    bars["open"] = bars["close"]
    bars["high"] = bars["close"]
    bars["low"] = bars["close"]
    bars["volume"] = 0.0
    bars = bars[["ts", "open", "high", "low", "close", "volume"]]

    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    sig = bb.signals(bars)
    eq = long_only_equity_from_signal(bars, sig.long_entries, sig.long_exits, fees_bps=fees_bps)
    eq.index = vix_close.index[: len(eq)]
    out["BBReversion"] = eq

    bh = vix_close["VIX"].ffill()
    out["BuyHoldVIX"] = bh / bh.iloc[0] * 10_000.0
    return out


def crypto_competitor_curves(crypto_close: pd.DataFrame, fees_bps: float) -> dict[str, pd.Series]:
    """Run existing crypto-pet strategies on BTC/ETH for the crypto cross-check."""
    out: dict[str, pd.Series] = {}
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100)
    w = tf.target_weights(crypto_close)
    out["TrendFollow"] = long_short_equity(crypto_close, w, fees_bps)

    rp = RiskParity(vol_window=60, rebalance_days=21)
    w = rp.target_weights(crypto_close)
    out["RiskParity"] = long_short_equity(crypto_close, w, fees_bps)

    bh = crypto_close.ffill()
    out["BuyHoldBTC"] = bh["BTC"] / bh["BTC"].iloc[0] * 10_000.0
    return out


# ---------------------------------------------------------------------------
# Per-currency contribution.
# Useful as the "where did the alpha come from" check — TSMOM may earn
# its keep on a handful of currencies (the trending ones) while losing
# small amounts on others. Worth surfacing.
# ---------------------------------------------------------------------------


def per_asset_contribution(close: pd.DataFrame, strat: TSMOM, fees_bps: float) -> pd.Series:
    w = strat.target_weights(close)
    rets = close.ffill().pct_change().fillna(0.0)
    w_exec = w.shift(1).fillna(0.0)
    contrib = (w_exec * rets).sum(axis=0)  # ignores fees — direction-only attribution
    return contrib.sort_values(ascending=False)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def standalone_metrics(curves: dict[str, pd.Series], ppy: int) -> pd.DataFrame:
    """Per-strategy headline metrics on a shared time axis."""
    rows = []
    for name, eq in curves.items():
        m = compute_metrics(eq, periods_per_year=ppy)
        rows.append(
            {
                "strategy": name,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
                "tot_ret": m.total_return,
            }
        )
    return pd.DataFrame(rows).set_index("strategy")


def blended_equity(
    eq_a: pd.Series, eq_b: pd.Series, weight_a: float = 0.5, init_cash: float = 10_000.0
) -> pd.Series:
    """Equal-weighted (by default) blend of two equity curves, rebalanced
    daily. Useful as the simplest "does TSMOM add diversification value"
    demonstration: a 50/50 daily-rebalanced blend should land between the
    two component Sharpes if the components were uncorrelated, and *above*
    the higher of the two if they are negatively correlated and have
    comparable mean returns.
    """
    common = eq_a.index.intersection(eq_b.index)
    ra = eq_a.reindex(common).pct_change().fillna(0.0)
    rb = eq_b.reindex(common).pct_change().fillna(0.0)
    blend = weight_a * ra + (1.0 - weight_a) * rb
    return init_cash * (1.0 + blend).cumprod()


def regime_table(curves: dict[str, pd.Series], ppy: int) -> pd.DataFrame:
    """Sharpe by regime, one column per strategy."""
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        row: dict[str, object] = {"regime": name}
        for strat, eq in curves.items():
            sub = eq[(eq.index >= ss) & (eq.index <= ee)]
            if len(sub) < 20:
                row[strat] = np.nan
            else:
                row[strat] = compute_metrics(sub, periods_per_year=ppy).sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("regime")


def main() -> None:
    # ----- Traditional markets (PRIMARY) -----
    fx = load_fx_panel(start="2010-01-01", end="2026-04-30")
    print(f"FX panel rows={len(fx)}  date range {fx.index[0].date()} -> {fx.index[-1].date()}")
    print("Currency coverage:")
    print(fx.notna().sum().to_string())

    header("G10 FX / 2010-2026 / fees=2 bps / 252 ppy   [PRIMARY anchor]")
    fx_comp = fx_competitor_curves(fx, fees_bps=2.0, ppy=252)
    fx_res = report_panel("G10 FX", fx, fees_bps=2.0, ppy=252, competitor_curves=fx_comp)

    # Per-currency contribution: which legs earned the money?
    print("\n  Per-currency PnL attribution (sign * |w| * return, pre-fees):")
    contrib = per_asset_contribution(
        fx,
        TSMOM(
            lookback_days=252,
            vol_window=60,
            target_vol=0.10,
            gross_cap=1.0,
            rebalance_days=21,
            periods_per_year=252,
        ),
        fees_bps=2.0,
    )
    print(contrib.round(4).to_string())

    # All-strategy standalone metrics on the FX panel.
    print("\n  Per-strategy standalone metrics on the G10 FX panel:")
    fx_all = {**fx_comp, "TSMOM": fx_res["full"].equity}  # type: ignore[attr-defined]
    fx_metrics = standalone_metrics(fx_all, ppy=252)
    print(fx_metrics.round(3).to_string())

    # Regime-by-regime Sharpe table.
    print("\n  Per-strategy Sharpe by regime on G10 FX:")
    print(regime_table(fx_all, ppy=252).round(2).to_string())

    # Diversification demonstration: 50/50 blend of TSMOM + each existing
    # strategy. If the blended Sharpe exceeds the best component AND the
    # blended MaxDD undercuts the worse component, the diversification
    # claim is concrete (not just a correlation number).
    print("\n  50/50 daily-rebalanced blend of TSMOM with each existing strategy:")
    tsmom_eq = fx_res["full"].equity  # type: ignore[attr-defined]
    blend_rows = []
    for other_name, other_eq in fx_comp.items():
        if other_name == "BuyHoldEW":
            continue
        bl = blended_equity(tsmom_eq, other_eq, weight_a=0.5)
        m = compute_metrics(bl, periods_per_year=252)
        std_t = compute_metrics(tsmom_eq.reindex(bl.index), periods_per_year=252).sharpe
        std_o = compute_metrics(other_eq.reindex(bl.index), periods_per_year=252).sharpe
        blend_rows.append(
            {
                "pair": f"TSMOM + {other_name}",
                "TSMOM_Sharpe": std_t,
                "Other_Sharpe": std_o,
                "Blend_Sharpe": m.sharpe,
                "Blend_MaxDD": m.max_drawdown,
            }
        )
    print(pd.DataFrame(blend_rows).set_index("pair").round(3).to_string())

    # VIX — second traditional instrument. We do not expect TSMOM to make
    # money on VIX (a mean-reverting vol index trends against itself), but
    # the result is reported honestly for completeness and as another
    # decorrelation candidate.
    header("VIX / 2010-2026 / fees=5 bps / 252 ppy   [secondary traditional]")
    vix = load_vix_panel(start="2010-01-01", end="2026-04-30")
    vix_comp = vix_competitor_curves(vix, fees_bps=5.0, ppy=252)
    vix_res = report_panel("VIX", vix, fees_bps=5.0, ppy=252, competitor_curves=vix_comp)

    # ----- Crypto (SECONDARY, robustness only) -----
    header("BTC/ETH / 2018-2026 / fees=10 bps / 365 ppy   [crypto cross-check only]")
    crypto = load_crypto_panel(start="2018-01-01", end="2026-04-30")
    crypto_comp = crypto_competitor_curves(crypto, fees_bps=10.0)
    crypto_res = report_panel(
        "BTC/ETH", crypto, fees_bps=10.0, ppy=365, competitor_curves=crypto_comp
    )

    # ----- Summary -----
    header("ACCEPTANCE CRITERIA SUMMARY  [decided on TRADITIONAL markets only]")
    for r in (fx_res, vix_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TSMOM"]
            .drop("TSMOM")
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:8s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"avg |corr| vs existing = {avg_corr:.2f}"
        )
    print("\nCrypto cross-check (not used for acceptance):")
    for r in (crypto_res,):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TSMOM"]
            .drop("TSMOM")
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:8s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"avg |corr| vs existing = {avg_corr:.2f}"
        )

    # Demonstrate dual_momentum is irrelevant to FX (needs a safe asset
    # column) — silently skipped.
    _ = DualMomentumRotation


if __name__ == "__main__":
    main()
