"""Walk-forward + regime + stability backtest harness for TSMomFX.

Why a script and not a notebook
-------------------------------
We need this to be reproducible across agent sessions, runnable headless,
and diff-able. The script writes its numerical results to stdout in
markdown-table form so they can be pasted into research/tsmom_fx.md
verbatim.

Two universes are evaluated:

* **Headline (cross-rate panel)**: 10 G10 cross-rates (foreign/foreign).
  This is the configuration the research note ships as the recommended
  production setup. It is USD-neutral by construction.
* **Ablation (vs-USD panel)**: 9 G10 currencies expressed as
  USD-per-foreign. The 2022 USD bull regime crushes this version and
  it is included only to motivate the choice of cross-rates.

* Period: 2010-01-04 → 2026-05-08 (full extent of the cached dataset).
* Engine: ``quant.backtest.PortfolioEngine`` with fees=2 bps per trade
  (FX conservative). ``periods_per_year=252`` (FX trades on US business
  days).
* Walk-forward: expanding window, 5 folds, minimum training 5 years,
  evaluating only the OOS slice of each fold.
* Static OOS split: in-sample 2010-2019 (10 yrs), out-of-sample
  2020-2026 (~6.4 yrs). The strategy has no tunable parameters, so
  the in-sample results are purely a sanity check; the OOS slice is
  the headline.
* Regime breakdown on OOS: COVID 2020-2021, hike-cycle 2022, recovery
  2023-2025, current 2026.
* Parameter stability: lookback ∈ {126, 189, 252, 378} and
  vol-window ∈ {30, 60, 90}.
* Correlation: TSMomFX equity returns vs three competing FX strategies
  (CSMomentum, TrendFollowing, RiskParity) run on the same cross-rate
  panel, so the comparison is apples-to-apples.

Run with: ``uv run python research/tsmom_fx_backtest.py``
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR.parent / "src"))
sys.path.insert(0, str(THIS_DIR))

from fx_data_loader import G10_NON_USD, load_fx_panel  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.cs_momentum import CSMomentum  # noqa: E402
from quant.strategy.risk_parity import RiskParity  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.tsmom_fx import TSMomFX  # noqa: E402

FEES_BPS = 2.0  # FX conservative per-leg
PPY = 252

# Pre-registered cross-rate set. Pairs are chosen by economic theme,
# not by data-snooped Sharpe — see research/tsmom_fx.md for the
# rationale. The set is sealed before any backtest is run.
CROSS_PAIRS: tuple[tuple[str, str], ...] = (
    ("Australia", "New Zealand"),  # Antipodean commodity twins
    ("Euro", "Japan"),  # EU vs deflationary Japan
    ("Euro", "Switzerland"),  # Euro-area, CHF safe-haven
    ("Australia", "Japan"),  # Classic risk-on/risk-off
    ("United Kingdom", "Japan"),  # Carry-trade favourite
    ("Australia", "Canada"),  # Commodity exporters
    ("New Zealand", "Canada"),  # Commodity exporters
    ("Euro", "United Kingdom"),  # Euro / GBP
    ("Norway", "Sweden"),  # Scandinavian
    ("Australia", "Norway"),  # Commodity proxies
)


# ----------------------  Panel construction  ----------------------


def cross_rate_panel(p_usd_per_foreign: pd.DataFrame) -> pd.DataFrame:
    """Build a wide panel of foreign/foreign synthetic cross-rates.

    Each column ``A_B`` is ``USD-per-A / USD-per-B`` — i.e., the price
    of one A in units of B. A positive return on this series means A
    has appreciated against B.
    """
    cols: dict[str, pd.Series] = {}
    for a, b in CROSS_PAIRS:
        cols[f"{a}_{b}"] = p_usd_per_foreign[a] / p_usd_per_foreign[b]
    return pd.DataFrame(cols)


# ----------------------  Single-run backtest  ---------------------


def run_one(
    close: pd.DataFrame,
    mom_lookback: int = 252,
    vol_lookback: int = 60,
    rebalance_days: int = 21,
) -> dict[str, float | pd.Series | pd.DataFrame]:
    """Backtest TSMomFX with given parameters on the supplied panel."""
    strat = TSMomFX(
        mom_lookback=mom_lookback,
        vol_lookback=vol_lookback,
        rebalance_days=rebalance_days,
    )
    w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_BPS, periods_per_year=PPY)
    res = eng.run(close, w)
    return {
        "equity": res.equity,
        "returns": res.returns,
        "weights": w,
        "turnover": res.turnover if res.turnover is not None else pd.Series(dtype=float),
        "sharpe": res.sharpe,
        "sortino": res.sortino,
        "cagr": res.cagr,
        "max_dd": res.max_drawdown,
        "calmar": res.calmar,
        "total_return": res.total_return,
    }


def equal_weight_baseline(close: pd.DataFrame) -> dict[str, float | pd.Series]:
    """Equal-weight monthly-rebalanced basket — no-alpha reference on
    the same universe to isolate TSMomFX's market-timing contribution."""
    rebal = 21
    n_assets = close.shape[1]
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    warm = 252
    if len(close) > warm:
        w.iloc[warm:] = 1.0 / n_assets
    mask = np.arange(len(w)) % rebal == 0
    w_gated = w.where(pd.Series(mask, index=w.index), other=np.nan)
    w = w_gated.ffill().fillna(0.0)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_BPS, periods_per_year=PPY)
    res = eng.run(close, w)
    return {
        "equity": res.equity,
        "returns": res.returns,
        "sharpe": res.sharpe,
        "max_dd": res.max_drawdown,
        "cagr": res.cagr,
    }


# ----------------------  Formatting helpers  ----------------------


def metrics_md_row(label: str, eq: pd.Series, ppy: int = PPY) -> str:
    m = compute_metrics(eq, periods_per_year=ppy)
    return (
        f"| {label} | {m.cagr * 100:6.2f}% | {m.sharpe:5.2f} | "
        f"{m.sortino:5.2f} | {m.max_drawdown * 100:6.2f}% | {m.calmar:5.2f} |"
    )


def slice_eq(eq: pd.Series, start: str, end: str) -> pd.Series:
    e = eq.loc[pd.Timestamp(start, tz="UTC") : pd.Timestamp(end, tz="UTC")]
    if e.empty:
        return e
    return 10_000.0 * (e / e.iloc[0])


# ----------------------  Walk-forward  ----------------------------


def expanding_walk_forward(
    close: pd.DataFrame,
    n_folds: int = 5,
    min_train_years: float = 5.0,
) -> pd.DataFrame:
    """Expanding-window walk-forward Sharpe per OOS fold.

    Because TSMomFX has no in-sample tuning, "train" is just warm-up.
    We measure metrics on the OOS slice of each fold and aggregate.
    """
    n = len(close)
    min_train = int(min_train_years * PPY)
    if n <= min_train + n_folds * 30:
        raise ValueError("not enough data for the requested walk-forward")
    fold_size = (n - min_train) // n_folds
    rows = []
    for k in range(n_folds):
        oos_start = min_train + k * fold_size
        oos_end = oos_start + fold_size if k < n_folds - 1 else n
        partial = close.iloc[:oos_end]
        out = run_one(partial)
        eq = out["equity"]
        assert isinstance(eq, pd.Series)
        oos_idx = close.index[oos_start:oos_end]
        oos_eq = eq.loc[eq.index.intersection(oos_idx)]
        if oos_eq.empty:
            continue
        oos_eq = 10_000.0 * (oos_eq / oos_eq.iloc[0])
        m = compute_metrics(oos_eq, periods_per_year=PPY)
        rows.append(
            {
                "fold": k + 1,
                "oos_start": str(oos_idx[0].date()),
                "oos_end": str(oos_idx[-1].date()),
                "n_days": len(oos_eq),
                "cagr": m.cagr,
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "calmar": m.calmar,
            }
        )
    return pd.DataFrame(rows)


def parameter_grid(close: pd.DataFrame) -> pd.DataFrame:
    """Sharpe across nearby parameter values, on the OOS window 2020+."""
    oos_start = pd.Timestamp("2020-01-01", tz="UTC")
    rows = []
    for lb in (126, 189, 252, 378):
        for vw in (30, 60, 90):
            out = run_one(close, mom_lookback=lb, vol_lookback=vw)
            eq = out["equity"]
            assert isinstance(eq, pd.Series)
            eq_oos = eq.loc[eq.index >= oos_start]
            if eq_oos.empty:
                continue
            eq_oos = 10_000.0 * (eq_oos / eq_oos.iloc[0])
            m = compute_metrics(eq_oos, periods_per_year=PPY)
            rows.append(
                {
                    "mom_lookback": lb,
                    "vol_lookback": vw,
                    "cagr": m.cagr,
                    "sharpe": m.sharpe,
                    "max_dd": m.max_drawdown,
                }
            )
    return pd.DataFrame(rows)


def regime_table(close: pd.DataFrame) -> pd.DataFrame:
    """Headline metrics on each named regime sub-window."""
    out = run_one(close)
    eq_full = out["equity"]
    assert isinstance(eq_full, pd.Series)
    regimes = [
        ("Full sample 2011-2026", "2011-01-01", "2026-05-08"),
        ("Pre-2020 IS", "2011-01-01", "2019-12-31"),
        ("OOS 2020-2026", "2020-01-01", "2026-05-08"),
        ("COVID 2020-2021", "2020-01-01", "2021-12-31"),
        ("Hike cycle 2022", "2022-01-01", "2022-12-31"),
        ("Recovery 2023-2025", "2023-01-01", "2025-12-31"),
        ("Latest 2026 YTD", "2026-01-01", "2026-05-08"),
    ]
    rows = []
    for label, s, e in regimes:
        eq = slice_eq(eq_full, s, e)
        if eq.empty or len(eq) < 5:
            continue
        m = compute_metrics(eq, periods_per_year=PPY)
        rows.append(
            {
                "regime": label,
                "n_days": len(eq),
                "cagr": m.cagr,
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "calmar": m.calmar,
            }
        )
    return pd.DataFrame(rows)


# ----------  Correlation against same-universe baselines  ---------


def correlation_against_existing_strategies(close: pd.DataFrame) -> pd.DataFrame:
    """Run TSMomFX and three existing PortfolioStrategy implementations
    on the *same* FX cross-rate panel and compute their daily-return
    correlation matrix on the OOS window. Same universe = apples-to-
    apples diversification value, not a different-asset trivially-low
    correlation."""
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_BPS, periods_per_year=PPY)
    strategies = {
        "TSMomFX": TSMomFX(mom_lookback=252, vol_lookback=60, rebalance_days=21),
        "CSMomentum": CSMomentum(lookback=126, top_k=3, holding_period=21, min_valid_history=252),
        "TrendFollowing": TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=False),
        "RiskParity": RiskParity(vol_window=60, rebalance_days=21),
    }
    curves: dict[str, pd.Series] = {}
    for name, s in strategies.items():
        w = s.target_weights(close)
        res = eng.run(close, w)
        curves[name] = res.returns
    df = pd.DataFrame(curves).dropna()
    df = df.loc[df.index >= pd.Timestamp("2020-01-01", tz="UTC")]
    return df.corr()


def per_strategy_sharpe(close: pd.DataFrame) -> pd.DataFrame:
    """Side-by-side OOS Sharpe / DD of TSMomFX vs same-universe baselines."""
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_BPS, periods_per_year=PPY)
    strategies = {
        "TSMomFX": TSMomFX(mom_lookback=252, vol_lookback=60, rebalance_days=21),
        "CSMomentum": CSMomentum(lookback=126, top_k=3, holding_period=21, min_valid_history=252),
        "TrendFollowing": TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=False),
        "RiskParity": RiskParity(vol_window=60, rebalance_days=21),
    }
    rows = []
    for name, s in strategies.items():
        w = s.target_weights(close)
        res = eng.run(close, w)
        full = compute_metrics(res.equity, periods_per_year=PPY)
        oos_eq = res.equity.loc[res.equity.index >= pd.Timestamp("2020-01-01", tz="UTC")]
        oos_eq = 10_000.0 * (oos_eq / oos_eq.iloc[0])
        oos = compute_metrics(oos_eq, periods_per_year=PPY)
        rows.append(
            {
                "strategy": name,
                "full_sharpe": full.sharpe,
                "oos_sharpe": oos.sharpe,
                "oos_cagr": oos.cagr,
                "oos_max_dd": oos.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    print("# TSMomFX backtest harness output\n")

    p = load_fx_panel(start="2010-01-01", countries=G10_NON_USD)
    panel_cross = cross_rate_panel(p)
    print(
        f"Cross-rate panel: shape={panel_cross.shape}, "
        f"columns={list(panel_cross.columns)},\n"
        f"  range={panel_cross.index.min().date()} → "
        f"{panel_cross.index.max().date()}"
    )
    print(
        f"\nAblation panel (vs-USD): shape={p.shape}, "
        f"range={p.index.min().date()} → {p.index.max().date()}\n"
    )

    # ---- Headline cross-rate backtest ----
    print("\n## Headline: cross-rate basket (default 252/60/21, fees 2bps)\n")
    out = run_one(panel_cross)
    print("| segment | CAGR | Sharpe | Sortino | MaxDD | Calmar |\n|---|---|---|---|---|---|")
    eq = out["equity"]
    assert isinstance(eq, pd.Series)
    print(metrics_md_row("Full 2011-2026", slice_eq(eq, "2011-01-01", "2026-05-08")))
    print(metrics_md_row("In-sample 2011-2019", slice_eq(eq, "2011-01-01", "2019-12-31")))
    print(metrics_md_row("OOS 2020-2026", slice_eq(eq, "2020-01-01", "2026-05-08")))

    # ---- Ablation: same strategy on vs-USD panel ----
    print("\n## Ablation: same strategy on vs-USD G10 panel (motivates cross-rates)\n")
    out_us = run_one(p)
    eq_us = out_us["equity"]
    assert isinstance(eq_us, pd.Series)
    print("| segment | CAGR | Sharpe | Sortino | MaxDD | Calmar |\n|---|---|---|---|---|---|")
    print(metrics_md_row("Full 2011-2026", slice_eq(eq_us, "2011-01-01", "2026-05-08")))
    print(metrics_md_row("OOS 2020-2026", slice_eq(eq_us, "2020-01-01", "2026-05-08")))

    # ---- Equal-weight baseline ----
    print("\n## No-alpha baseline (equal-weight cross-rate basket, monthly rebal)\n")
    bw = equal_weight_baseline(panel_cross)
    bw_eq = bw["equity"]
    assert isinstance(bw_eq, pd.Series)
    print("| segment | CAGR | Sharpe | Sortino | MaxDD | Calmar |\n|---|---|---|---|---|---|")
    print(metrics_md_row("Full 2011-2026", slice_eq(bw_eq, "2011-01-01", "2026-05-08")))
    print(metrics_md_row("OOS 2020-2026", slice_eq(bw_eq, "2020-01-01", "2026-05-08")))

    # ---- Walk-forward on cross-rate panel ----
    print("\n## Walk-forward (5 expanding folds, min 5y warm-up)\n")
    wf = expanding_walk_forward(panel_cross)
    print(wf.to_string(index=False))
    print(
        f"\nWF Sharpe mean: {wf['sharpe'].mean():.3f}, "
        f"std: {wf['sharpe'].std():.3f}, min: {wf['sharpe'].min():.3f}, "
        f"max: {wf['sharpe'].max():.3f}, positive folds: "
        f"{int((wf['sharpe'] > 0).sum())}/{len(wf)}"
    )

    # ---- Parameter stability ----
    print("\n## Parameter stability (cross-rate, OOS 2020-2026)\n")
    grid = parameter_grid(panel_cross)
    print(grid.to_string(index=False))
    sh = grid["sharpe"]
    pos = int((sh > 0).sum())
    print(f"\npositive Sharpe across {pos}/{len(sh)} parameter cells")

    # ---- Regime breakdown ----
    print("\n## Regime breakdown (cross-rate, headline params)\n")
    rg = regime_table(panel_cross)
    print(rg.to_string(index=False))

    # ---- Strategy comparison & correlation on same FX universe ----
    print("\n## Same-universe baselines (Sharpe, OOS 2020-2026)\n")
    bs = per_strategy_sharpe(panel_cross)
    print(bs.to_string(index=False))

    print("\n## Strategy daily-return correlation (cross-rate, OOS 2020-2026)\n")
    corr = correlation_against_existing_strategies(panel_cross)
    print(corr.round(3).to_string())

    # ---- Per-pair weight + turnover sanity ----
    w_panel = out["weights"]
    assert isinstance(w_panel, pd.DataFrame)
    w_oos = w_panel.loc[w_panel.index >= pd.Timestamp("2020-01-01", tz="UTC")]
    print("\n## Per-pair average weight (cross-rate, OOS 2020-2026)\n")
    print(w_oos.mean().sort_values(ascending=False).to_string())

    tovr = out["turnover"]
    assert isinstance(tovr, pd.Series)
    annual_turnover = tovr.mean() * PPY
    print(f"\nAvg annualized one-way turnover: {annual_turnover:.2f}x")


if __name__ == "__main__":
    main()
