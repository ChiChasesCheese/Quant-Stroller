"""Validation harness for TSMOM (Moskowitz-Ooi-Pedersen 2012).

Acceptance criteria reminder (at least one must hold on traditional markets):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance (esp. 2022 bear) with clean story.

Universe:
  PRIMARY (traditional markets, decides acceptance):
    - SPX  (US S&P 500 close from SteelCerberus/us-market-data)
    - FX_EUR  (Federal Reserve EUR/USD H.10 daily)
    - FX_JPY  (Federal Reserve JPY/USD H.10 daily)
    - FX_GBP  (Federal Reserve GBP/USD H.10 daily)
  ROBUSTNESS (crypto, appendix only):
    - BTC, ETH (coinmetrics daily close)

Run:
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

from data_loader import fetch_coin, fetch_fx, fetch_spx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.momentum_tilted_rp import MomentumTiltedRP
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.tsmom import TSMOM
from quant.strategy.universal_rp import UniversalRP

PERIODS_PER_YEAR_EQ = 252
PERIODS_PER_YEAR_CRYPTO = 365


# ---------------------------------------------------------------------------
# Build a wide close panel from a list of (label, bars) pairs. Outer-join on
# the ts index, forward-fill within asset to handle local holidays
# (SPX/Fed FX have non-trading days that crypto does not). We do NOT
# back-fill — leading NaNs are honoured by the strategy.
# ---------------------------------------------------------------------------


def build_panel(bars_list: list[tuple[str, pd.DataFrame]]) -> pd.DataFrame:
    panel = None
    for label, df in bars_list:
        sub = df[["ts", "close"]].copy()
        sub = sub.set_index("ts").rename(columns={"close": label})
        panel = sub if panel is None else panel.join(sub, how="outer")
    assert panel is not None
    panel = panel.sort_index()
    # Forward-fill non-trading-day gaps per asset (do not back-fill: leading
    # NaNs from before an asset existed must remain NaN).
    panel = panel.ffill()
    return panel


# ---------------------------------------------------------------------------
# Multi-asset close-to-close backtester.
# Causal: target_weights(close) returns weights aligned with close; the
# engine shifts weights by 1 bar so today's return is multiplied by
# yesterday's weight. Per-asset arithmetic returns; per-asset turnover
# fees on weight changes.
# ---------------------------------------------------------------------------


def portfolio_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    # Align columns (strategy may emit a subset)
    cols = [c for c in close.columns if c in weights.columns]
    c = close[cols].copy()
    w = weights[cols].reindex(index=c.index).fillna(0.0)

    # Causal execution: weight known at t is enacted on returns t -> t+1.
    w_lag = w.shift(1).fillna(0.0)
    # Per-asset arithmetic returns. NaN returns (no price yet) zero out.
    rets = c.pct_change().fillna(0.0)
    port_ret = (w_lag * rets).sum(axis=1)

    # Turnover fees: |Δw| per asset, summed cross-sectionally, at fee_bps each side.
    fee = fees_bps / 1e4
    turnover = w.diff().abs().fillna(w.abs()).sum(axis=1)
    cost = turnover * fee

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


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation (single 70/30 cut + expanding 5-fold).
# Per the task: BBReversion's harness intentionally did NOT tune parameters
# in-sample. TSMOM's parameters are the literature defaults (252 / 60 /
# 0.10 / 21); walk-forward is here to prove time-period robustness, not
# overfit detection on a search.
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
    min_train: int = 504,
) -> pd.DataFrame:
    n = len(close)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars, got {n}")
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
# Parameter robustness sweep.
# 4x3 grid around the MOP-2012 centre (lookback 252, target_vol 0.10).
# Acceptance requires spread (max-min) <= 30% of central neighborhood mean.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    lookbacks = [126, 189, 252, 378]
    tvs = [0.05, 0.10, 0.15]
    rows = []
    for lb in lookbacks:
        row: dict[str, float] = {"lookback": float(lb)}
        for tv in tvs:
            strat = TSMOM(
                lookback_days=lb,
                vol_window=60,
                target_vol=tv,
                rebalance_days=21,
                periods_per_year=ppy,
            )
            r = run_portfolio(close, strat, fees_bps, ppy)
            row[f"tv_{tv:g}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("lookback")


# ---------------------------------------------------------------------------
# Regime breakdown. Slice the equity curve into named sub-periods, recompute
# metrics, return as a table. Covers the COVID / bull / 2022 bear / recovery
# / cycle-high / YTD splits per the task's regime list.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rate hikes)": ("2022-01-01", "2022-12-31"),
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
# Cross-strategy correlation matrix on equity-curve daily returns.
# Run TSMOM alongside DualMomentum, MomentumTiltedRP, UniversalRP, and
# Donchian TrendFollowing on the SAME panel, then correlate the
# resulting equity curves' pct_change series.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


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
    competitors_safe_asset: str | None,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(close)} assets={list(close.columns)}  "
        f"range={close.index[0].date()}->{close.index[-1].date()}"
    )

    base = TSMOM(
        lookback_days=252,
        vol_window=60,
        target_vol=0.10,
        rebalance_days=21,
        periods_per_year=ppy,
    )
    full = run_portfolio(close, base, fees_bps, ppy)
    print(
        f"  full-sample TSMOM(L252/v60/tv0.10/r21):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        close,
        lambda: TSMOM(
            lookback_days=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=21,
            periods_per_year=ppy,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        close,
        lambda: TSMOM(
            lookback_days=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=21,
            periods_per_year=ppy,
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=504,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds: "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():+.2f}, median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    g_min, g_max, g_mean = grid.values.min(), grid.values.max(), grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x3): min={g_min:5.2f}  mean={g_mean:5.2f}  "
        f"max={g_max:5.2f}  spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # Existing-strategy correlation. Only compute against multi-asset
    # strategies that can take the same panel.
    print("  comparators on the same panel:")
    tf = run_portfolio(
        close,
        TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True),
        fees_bps,
        ppy,
    )
    urp = run_portfolio(close, UniversalRP(), fees_bps, ppy)
    print(f"    TrendFollowing(20/10):  Sharpe={tf.sharpe:5.2f}  CAGR={tf.cagr:6.2%}")
    print(f"    UniversalRP        :  Sharpe={urp.sharpe:5.2f}  CAGR={urp.cagr:6.2%}")

    curves = {"TSMOM": full.equity, "TrendFollowing": tf.equity, "UniversalRP": urp.equity}

    # DualMomentum + MomentumTiltedRP only when there is a safe asset.
    if competitors_safe_asset and competitors_safe_asset in close.columns:
        dm = run_portfolio(
            close,
            DualMomentumRotation(
                safe_asset=competitors_safe_asset,
                lookback_days=252 if ppy == 252 else 365,
                rebalance_days=21 if ppy == 252 else 30,
            ),
            fees_bps,
            ppy,
        )
        mt = run_portfolio(close, MomentumTiltedRP(), fees_bps, ppy)
        print(
            f"    DualMomentum (safe={competitors_safe_asset}):  "
            f"Sharpe={dm.sharpe:5.2f}  CAGR={dm.cagr:6.2%}"
        )
        print(f"    MomentumTiltedRP    :  Sharpe={mt.sharpe:5.2f}  CAGR={mt.cagr:6.2%}")
        curves["DualMomentum"] = dm.equity
        curves["MomentumTiltedRP"] = mt.equity

    # Equal-weight buy & hold baseline
    bh_ret = close.pct_change().fillna(0.0).mean(axis=1)
    bh_eq = (1.0 + bh_ret).cumprod() * 10_000.0
    bh_eq.index = close.index
    curves["EqualWeightBH"] = bh_eq

    corr = returns_corr_matrix(curves)
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    # Comparative regime breakdown vs Buy & Hold baseline. This is the
    # criterion-3 evidence: TSMOM should outperform passive in stress regimes.
    print("  regime comparison TSMOM vs Equal-Weight BH (sharpe / tot_ret / max_dd):")
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        ts = full.equity[(full.equity.index >= ss) & (full.equity.index <= ee)]
        bh = curves["EqualWeightBH"]
        bh = bh[(bh.index >= ss) & (bh.index <= ee)]
        if len(ts) < 20 or len(bh) < 20:
            continue
        ts_m = compute_metrics(ts, periods_per_year=ppy)
        bh_m = compute_metrics(bh, periods_per_year=ppy)
        print(
            f"    {name:25s}  "
            f"TSMOM={ts_m.sharpe:+.2f}/{ts_m.total_return:+6.1%}/{ts_m.max_drawdown:+6.1%}  "
            f"BH={bh_m.sharpe:+.2f}/{bh_m.total_return:+6.1%}/{bh_m.max_drawdown:+6.1%}"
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
        "curves": curves,
    }


def main() -> None:
    # Common date range: Euro starts 1999-01-04; SPX & most FX go to mid-2026.
    # Use 2000-01-01 onward so we get >25 years of multi-asset history.
    start = "2000-01-01"
    end = "2026-05-29"

    spx = slice_window(fetch_spx(), start, end)
    eur = slice_window(fetch_fx("Euro"), start, end)
    jpy = slice_window(fetch_fx("Japan"), start, end)
    gbp = slice_window(fetch_fx("United Kingdom"), start, end)
    chf = slice_window(fetch_fx("Switzerland"), start, end)

    cad = slice_window(fetch_fx("Canada"), start, end)
    aud = slice_window(fetch_fx("Australia"), start, end)

    # ------------- Traditional markets (the only thing that counts) -------------
    trad_panel = build_panel(
        [
            ("SPX", spx),
            ("EUR", eur),
            ("JPY", jpy),
            ("GBP", gbp),
            ("CAD", cad),
            ("AUD", aud),
        ]
    )
    # Drop leading rows until we have at least 3 non-NaN columns (warm-up).
    trad_panel = trad_panel.dropna(thresh=3)
    print(f"Traditional panel: {len(trad_panel)} rows, cols={list(trad_panel.columns)}")

    header("TRADITIONAL MARKETS: SPX + EUR + JPY + GBP / 2000-2026 / fees=5bps / 252 ppy")
    trad_res = evaluate(
        "Traditional",
        trad_panel,
        fees_bps=5.0,
        ppy=PERIODS_PER_YEAR_EQ,
        competitors_safe_asset=None,
    )

    # Two-asset SPX+CHF version (CHF has its own trend dynamics; a safety-
    # haven currency that often moves opposite to SPX). Sanity check that
    # TSMOM holds up on a smaller, more dispersed panel.
    spx_chf_panel = build_panel([("SPX", spx), ("CHF", chf)]).dropna()
    header("TRADITIONAL MARKETS — sanity panel: SPX + CHF / 2000-2026 / fees=5bps / 252 ppy")
    sanity_res = evaluate(
        "SPX_CHF",
        spx_chf_panel,
        fees_bps=5.0,
        ppy=PERIODS_PER_YEAR_EQ,
        competitors_safe_asset=None,
    )

    # ------------- Crypto cross-validation (appendix only) -------------
    try:
        btc = slice_window(fetch_coin("btc"), start, end)
        eth = slice_window(fetch_coin("eth"), start, end)
        crypto_panel = build_panel([("BTC", btc), ("ETH", eth)]).dropna()
        header("CRYPTO APPENDIX (does NOT decide acceptance): BTC + ETH / fees=10bps / 365 ppy")
        crypto_res = evaluate(
            "Crypto",
            crypto_panel,
            fees_bps=10.0,
            ppy=PERIODS_PER_YEAR_CRYPTO,
            competitors_safe_asset=None,
        )
    except Exception as e:
        print(f"\nCrypto appendix skipped: {e}")
        crypto_res = None

    # ------------- Acceptance summary -------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets decide)")
    for r in (trad_res, sanity_res):
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        full_dd = r["full"].max_dd  # type: ignore[attr-defined]
        corr_matrix: pd.DataFrame = r["corr"]  # type: ignore[assignment]
        # Avg |corr| against the strongest momentum/trend cousins we ran.
        existing = [c for c in corr_matrix.columns if c not in ("TSMOM", "EqualWeightBH")]
        avg_corr = corr_matrix.loc["TSMOM", existing].abs().mean() if existing else float("nan")
        print(
            f"  {r['label']:14s}: "
            f"FULL Sharpe={full_sharpe:+.2f} MaxDD={full_dd:+.2%}  "
            f"OOS Sharpe={oos_sharpe:+.2f} MaxDD={oos_dd:+.2%}  "
            f"|corr|_avg vs existing={avg_corr:.2f}"
        )

    if crypto_res is not None:
        oos_sharpe = crypto_res["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = crypto_res["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = crypto_res["full"].sharpe  # type: ignore[attr-defined]
        print(
            f"  Crypto (info)   : FULL Sharpe={full_sharpe:+.2f}  "
            f"OOS Sharpe={oos_sharpe:+.2f}  MaxDD={oos_dd:+.2%}   "
            "[crypto does NOT decide acceptance]"
        )


if __name__ == "__main__":
    main()
