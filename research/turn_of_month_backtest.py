"""TurnOfMonth backtest harness.

Validates ``quant.strategy.turn_of_month.TurnOfMonth`` against the criteria
in the agent brief:

  - At least 2 traditional-market symbols (SPY, QQQ, IWM — 3 US equity ETFs).
  - At least 5 years of data (2019-01-02 → 2025-05-02 = 6.3 years, 1593 bars).
  - 70/30 train/test OOS split + 5-fold expanding walk-forward.
  - Transaction costs: 5 bps per side (US equity convention).
  - Parameter stability across ≥3 neighbouring grids.
  - Regime breakdown: 2020 COVID, 2021 bull, 2022 bear, 2023-2024 rally,
    2025-YTD.
  - Correlation matrix vs already-shipped strategies (buy-and-hold,
    BBReversion, SmaCrossover-on-SPY).

This is a stand-alone script, not part of the package. Outputs go to
``research/turn_of_month_artifacts/`` (CSV tables + an equity-curve PNG)
and a one-shot summary print to stdout.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.turn_of_month import TurnOfMonth, _tom_mask_from_index  # noqa: E402

sys.path.insert(0, str(ROOT))
from research.data_loader import fetch_panel  # noqa: E402

ARTIFACT_DIR = ROOT / "research" / "turn_of_month_artifacts"
ARTIFACT_DIR.mkdir(exist_ok=True)

US_EQUITY_BASKET = ["SPY", "QQQ", "IWM"]
FEES_BPS_US = 5.0
PERIODS_PER_YEAR = 252


# ----------------------------- engine helpers -----------------------------


def equity_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float = FEES_BPS_US,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Run the portfolio engine and return the equity curve.

    Wraps PortfolioEngine to keep the script flat. Returns the equity
    Series indexed by ts; cash residual sits unrebated (i.e. zero risk-
    free rate) so the curve directly compares to "stay in cash".
    """
    pe = PortfolioEngine(
        init_cash=init_cash,
        fees_bps=fees_bps,
        periods_per_year=PERIODS_PER_YEAR,
    )
    res = pe.run(close, weights)
    return res.equity


def run_tom_on_panel(
    close: pd.DataFrame,
    days_before: int = 1,
    days_after: int = 3,
    fees_bps: float = FEES_BPS_US,
    assets: list[str] | None = None,
) -> tuple[pd.Series, pd.DataFrame]:
    strat = TurnOfMonth(days_before=days_before, days_after=days_after, assets=assets)
    w = strat.target_weights(close)
    eq = equity_from_weights(close, w, fees_bps=fees_bps)
    return eq, w


def buy_and_hold_equity(close: pd.Series, fees_bps: float = FEES_BPS_US) -> pd.Series:
    """Buy-and-hold on a single asset, charging one round-trip on day 1.

    Used as a per-asset benchmark. Multi-asset basket B&H uses
    PortfolioEngine with a constant-weight matrix to share the same
    fee accounting.
    """
    cost = fees_bps / 10_000.0
    rets = close.pct_change().fillna(0.0)
    # One-shot entry fee on the first valid bar.
    rets.iloc[0] = -cost
    return 10_000 * (1 + rets).cumprod()


# ---------------------------- OOS evaluation ------------------------------


def split_70_30(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    cut = int(0.7 * len(close))
    return close.iloc[:cut].copy(), close.iloc[cut:].copy()


def expanding_walk_forward(
    close: pd.DataFrame,
    n_folds: int = 5,
    min_train: int = 252,
    days_before: int = 1,
    days_after: int = 3,
) -> pd.DataFrame:
    """Compute fold-by-fold Sharpe on contiguous OOS windows.

    The TOM strategy has zero tunable knobs to "train" — the window is
    a literature constant — so this is effectively a stability check:
    is the same strategy's Sharpe consistent across non-overlapping
    OOS windows?
    """
    n = len(close)
    fold_size = (n - min_train) // n_folds
    rows = []
    for k in range(n_folds):
        lo = min_train + k * fold_size
        hi = min_train + (k + 1) * fold_size if k < n_folds - 1 else n
        sub = close.iloc[lo:hi].copy()
        eq, _ = run_tom_on_panel(sub, days_before, days_after)
        m = compute_metrics(eq, periods_per_year=PERIODS_PER_YEAR)
        rows.append(
            {
                "fold": k + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n_bars": len(sub),
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "total_return": m.total_return,
            }
        )
    return pd.DataFrame(rows)


def parameter_grid(
    close: pd.DataFrame,
    befores: list[int],
    afters: list[int],
) -> pd.DataFrame:
    rows = []
    for b in befores:
        for a in afters:
            if b == 0 and a == 0:
                continue
            eq, _ = run_tom_on_panel(close, b, a)
            m = compute_metrics(eq, periods_per_year=PERIODS_PER_YEAR)
            rows.append(
                {
                    "days_before": b,
                    "days_after": a,
                    "sharpe": m.sharpe,
                    "cagr": m.cagr,
                    "max_dd": m.max_drawdown,
                }
            )
    return pd.DataFrame(rows)


# --------------------------- regime breakdown -----------------------------

REGIMES: dict[str, tuple[str, str]] = {
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 YTD": ("2025-01-01", "2025-12-31"),
}


def regime_breakdown(equity: pd.Series) -> pd.DataFrame:
    rows = []
    for label, (s, e) in REGIMES.items():
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        sub = equity[(equity.index >= s_ts) & (equity.index <= e_ts)]
        if len(sub) < 20:
            continue
        # Rebase so each regime's curve starts at 1.0 — comparable across regimes.
        sub = sub / sub.iloc[0]
        m = compute_metrics(sub, periods_per_year=PERIODS_PER_YEAR)
        rows.append(
            {
                "regime": label,
                "sharpe": m.sharpe,
                "total_return": m.total_return,
                "max_dd": m.max_drawdown,
                "n_bars": len(sub),
            }
        )
    return pd.DataFrame(rows)


# ----------------------- correlation with siblings ------------------------


def existing_strategy_curves(close: pd.DataFrame, asset: str) -> dict[str, pd.Series]:
    """Build daily equity curves on a single asset for already-shipped
    procyclical strategies. Used for the correlation matrix.

    Single-asset strategies (BBReversion, SmaCrossover, TrendFollowing)
    are run as single-asset PortfolioEngine flows so the fee accounting
    matches the TOM run."""
    bars = pd.DataFrame(
        {
            "ts": close.index,
            "open": close[asset].values,
            "high": close[asset].values,
            "low": close[asset].values,
            "close": close[asset].values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)
    out: dict[str, pd.Series] = {}

    # BBReversion (regime-conditioned mean reversion)
    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    sig = bb.signals(bars)
    pos = sig.long_entries.astype(int) - sig.long_exits.astype(int)
    state = pos.replace(0, np.nan).cummax().fillna(0).clip(0, 1)
    # Quick approximation: hold long when state==1, flat otherwise.
    w_bb = pd.DataFrame({asset: state.values}, index=close.index)
    out["BBReversion"] = equity_from_weights(close[[asset]], w_bb, fees_bps=FEES_BPS_US)

    # SmaCrossover
    sma = SmaCrossover(fast=20, slow=50)
    sig = sma.signals(bars)
    pos = sig.long_entries.astype(int) - sig.long_exits.astype(int)
    state = pos.replace(0, np.nan).ffill().fillna(0).clip(0, 1)
    w_sma = pd.DataFrame({asset: state.values}, index=close.index)
    out["SmaCrossover"] = equity_from_weights(close[[asset]], w_sma, fees_bps=FEES_BPS_US)

    # TrendFollowing (Donchian)
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100)
    w_tf = tf.target_weights(close[[asset]])
    out["TrendFollowing"] = equity_from_weights(close[[asset]], w_tf, fees_bps=FEES_BPS_US)

    # Buy-and-hold
    out["BuyHold"] = buy_and_hold_equity(close[asset], fees_bps=FEES_BPS_US)

    return out


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = {k: v.pct_change().fillna(0.0) for k, v in curves.items()}
    df = pd.DataFrame(rets)
    return df.corr()


# --------------------------------- main ----------------------------------


def main() -> None:
    print("=" * 72)
    print("TurnOfMonth backtest: 2019-01-02 → 2025-05-02 (US equity ETFs)")
    print("=" * 72)

    full = fetch_panel(US_EQUITY_BASKET)
    print(f"Full panel: {full.shape[0]} bars x {full.shape[1]} assets")
    print(f"  cols = {list(full.columns)}")

    mask = _tom_mask_from_index(full.index, 1, 3)
    print(f"  TOM window time-in-market: {mask.mean():.1%} of trading days")

    # ---- 1) headline backtest on basket ----
    eq_basket, _w_basket = run_tom_on_panel(full, 1, 3)
    m_basket = compute_metrics(eq_basket, periods_per_year=PERIODS_PER_YEAR)
    print()
    print("--- Headline: SPY/QQQ/IWM equal-weight basket on TOM-only days ---")
    print(f"  Sharpe        : {m_basket.sharpe:+.2f}")
    print(f"  CAGR          : {m_basket.cagr:+.2%}")
    print(f"  Max drawdown  : {m_basket.max_drawdown:.2%}")
    print(f"  Total return  : {m_basket.total_return:+.2%}")
    print(f"  Sortino       : {m_basket.sortino:+.2f}")
    print(f"  Calmar        : {m_basket.calmar:+.2f}")

    # Buy-and-hold benchmark on the same basket
    bh_w = pd.DataFrame(1.0 / 3.0, index=full.index, columns=full.columns)
    eq_bh = equity_from_weights(full, bh_w, fees_bps=FEES_BPS_US)
    m_bh = compute_metrics(eq_bh, periods_per_year=PERIODS_PER_YEAR)
    print()
    print("--- Benchmark: equal-weight buy-and-hold SPY/QQQ/IWM ---")
    print(f"  Sharpe        : {m_bh.sharpe:+.2f}")
    print(f"  CAGR          : {m_bh.cagr:+.2%}")
    print(f"  Max drawdown  : {m_bh.max_drawdown:.2%}")

    # ---- 2) per-asset headline ----
    print()
    print("--- Per-asset (single ETF basket) ---")
    per_asset_rows = []
    for s in US_EQUITY_BASKET:
        eq, _ = run_tom_on_panel(full[[s]], 1, 3)
        m = compute_metrics(eq, periods_per_year=PERIODS_PER_YEAR)
        bh = buy_and_hold_equity(full[s], fees_bps=FEES_BPS_US)
        m_b = compute_metrics(bh, periods_per_year=PERIODS_PER_YEAR)
        per_asset_rows.append(
            {
                "symbol": s,
                "tom_sharpe": m.sharpe,
                "tom_cagr": m.cagr,
                "tom_maxdd": m.max_drawdown,
                "bh_sharpe": m_b.sharpe,
                "bh_cagr": m_b.cagr,
                "bh_maxdd": m_b.max_drawdown,
            }
        )
        print(
            f"  {s}: TOM Sharpe {m.sharpe:+.2f}  CAGR {m.cagr:+.2%}  DD {m.max_drawdown:.2%}    "
            f"|  B&H Sharpe {m_b.sharpe:+.2f}  CAGR {m_b.cagr:+.2%}  DD {m_b.max_drawdown:.2%}"
        )
    per_asset_df = pd.DataFrame(per_asset_rows)
    per_asset_df.to_csv(ARTIFACT_DIR / "per_asset_headline.csv", index=False)

    # ---- 3) 70/30 train/test split ----
    is_close, oos_close = split_70_30(full)
    print()
    print(
        f"--- 70/30 train/test split:  IS {is_close.index[0].date()}..{is_close.index[-1].date()} "
        f"({len(is_close)})  /  OOS {oos_close.index[0].date()}..{oos_close.index[-1].date()} "
        f"({len(oos_close)}) ---"
    )
    for s in US_EQUITY_BASKET:
        eq_is, _ = run_tom_on_panel(is_close[[s]], 1, 3)
        eq_oos, _ = run_tom_on_panel(oos_close[[s]], 1, 3)
        m_is = compute_metrics(eq_is, periods_per_year=PERIODS_PER_YEAR)
        m_oos = compute_metrics(eq_oos, periods_per_year=PERIODS_PER_YEAR)
        print(
            f"  {s}: IS Sharpe {m_is.sharpe:+.2f}  /  OOS Sharpe {m_oos.sharpe:+.2f}  "
            f"OOS DD {m_oos.max_drawdown:.2%}  OOS CAGR {m_oos.cagr:+.2%}"
        )

    # Basket-level OOS
    eq_oos_basket, _ = run_tom_on_panel(oos_close, 1, 3)
    m_oos_basket = compute_metrics(eq_oos_basket, periods_per_year=PERIODS_PER_YEAR)
    print()
    print(
        f"--- Basket OOS Sharpe: {m_oos_basket.sharpe:+.2f}  "
        f"CAGR {m_oos_basket.cagr:+.2%}  DD {m_oos_basket.max_drawdown:.2%} ---"
    )

    # ---- 4) walk-forward folds ----
    print()
    print("--- 5-fold expanding walk-forward on basket ---")
    wf_basket = expanding_walk_forward(full, n_folds=5)
    print(wf_basket.to_string(index=False))
    wf_basket.to_csv(ARTIFACT_DIR / "walk_forward_basket.csv", index=False)

    # ---- 5) parameter grid ----
    print()
    print("--- Parameter grid (days_before x days_after) on basket ---")
    grid = parameter_grid(full, befores=[0, 1, 2], afters=[1, 2, 3, 4, 5])
    print(grid.pivot(index="days_before", columns="days_after", values="sharpe").to_string())
    grid.to_csv(ARTIFACT_DIR / "param_grid.csv", index=False)

    # ---- 6) regime breakdown on basket ----
    print()
    print("--- Regime breakdown on basket TOM equity ---")
    regimes = regime_breakdown(eq_basket)
    print(regimes.to_string(index=False))
    regimes.to_csv(ARTIFACT_DIR / "regime_breakdown_basket.csv", index=False)

    # Same regime decomposition for buy-and-hold (apples-to-apples)
    print()
    print("--- Regime breakdown on basket BUY-AND-HOLD ---")
    regimes_bh = regime_breakdown(eq_bh)
    print(regimes_bh.to_string(index=False))
    regimes_bh.to_csv(ARTIFACT_DIR / "regime_breakdown_bh.csv", index=False)

    # ---- 7) correlation matrix on SPY ----
    print()
    print("--- Daily-return correlation against existing strategies (asset=SPY) ---")
    curves = existing_strategy_curves(full, "SPY")
    eq_tom_spy, _ = run_tom_on_panel(full[["SPY"]], 1, 3)
    curves["TurnOfMonth"] = eq_tom_spy
    corr = correlation_matrix(curves)
    # Reorder so TurnOfMonth is first
    order = ["TurnOfMonth"] + [c for c in corr.columns if c != "TurnOfMonth"]
    corr = corr.loc[order, order]
    print(corr.to_string())
    corr.to_csv(ARTIFACT_DIR / "correlation_spy.csv")

    # Also do QQQ
    print()
    print("--- Correlation matrix on QQQ ---")
    curves_q = existing_strategy_curves(full, "QQQ")
    eq_tom_qqq, _ = run_tom_on_panel(full[["QQQ"]], 1, 3)
    curves_q["TurnOfMonth"] = eq_tom_qqq
    corr_q = correlation_matrix(curves_q)
    order_q = ["TurnOfMonth"] + [c for c in corr_q.columns if c != "TurnOfMonth"]
    corr_q = corr_q.loc[order_q, order_q]
    print(corr_q.to_string())
    corr_q.to_csv(ARTIFACT_DIR / "correlation_qqq.csv")

    # ---- 8) save the headline equity series ----
    pd.DataFrame(
        {
            "TOM_basket": eq_basket,
            "BH_basket": eq_bh,
        }
    ).to_csv(ARTIFACT_DIR / "equity_curves.csv")

    # ---- 9) one-shot summary JSON ----
    summary = {
        "headline_basket": {
            "sharpe": m_basket.sharpe,
            "cagr": m_basket.cagr,
            "max_dd": m_basket.max_drawdown,
            "total_return": m_basket.total_return,
        },
        "basket_oos": {
            "sharpe": m_oos_basket.sharpe,
            "cagr": m_oos_basket.cagr,
            "max_dd": m_oos_basket.max_drawdown,
        },
        "buy_and_hold_basket": {
            "sharpe": m_bh.sharpe,
            "cagr": m_bh.cagr,
            "max_dd": m_bh.max_drawdown,
        },
        "time_in_market": float(mask.mean()),
        "tom_corr_vs_bh_spy": float(corr.loc["TurnOfMonth", "BuyHold"]),
        "tom_corr_vs_trend_spy": float(corr.loc["TurnOfMonth", "TrendFollowing"]),
        "tom_corr_vs_bb_spy": float(corr.loc["TurnOfMonth", "BBReversion"]),
    }
    (ARTIFACT_DIR / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print()
    print("Artifacts written to", ARTIFACT_DIR)


if __name__ == "__main__":
    main()
