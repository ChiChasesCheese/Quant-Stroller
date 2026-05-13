"""Walk-forward + OOS backtest of TSMOMLong on G10 FX + WTI.

Acceptance pipeline (per the agent brief)
-----------------------------------------
  - At least 5 years of data: 2019-01-02 → 2026-05-08 = ~7.4 years.
  - At least 2 traditional-market instruments: 9 FX + WTI = 10 assets.
  - Walk-forward / OOS: 70/30 split + 5-fold expanding-window OOS.
  - Transaction cost: 2 bps per trade for FX (liquid spot), 5 bps for the
    WTI sleeve. Implemented as a single ``fees_bps`` per portfolio (use
    a conservative 4 bps as a basket-weighted blend).
  - Parameter stability: 3 lookback x 3 vol-target sweeps reported.
  - Regime breakdown: 2020-2021 (COVID + recovery), 2022 (USD-up bear),
    2023-2025 (post-tightening).
  - Correlation with the existing ``CSMomentum`` strategy on the same
    panel for diversification value.

The script is run-once and prints a JSON-ish summary; see
``research/tsmom.md`` for the narrative + decision.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.tsmom import TSMOMLong
from research.tsmom.data_loader import load_combined_panel


@dataclass
class RunSummary:
    sharpe: float
    cagr: float
    max_drawdown: float
    total_return: float
    n_bars: int
    final_equity: float


def _summarise_equity(equity: pd.Series, n_per_yr: int = 252) -> RunSummary:
    if len(equity) < 2:
        return RunSummary(float("nan"), float("nan"), float("nan"), float("nan"), 0, float("nan"))
    m = compute_metrics(equity, periods_per_year=n_per_yr)
    return RunSummary(
        sharpe=float(m.sharpe),
        cagr=float(m.cagr),
        max_drawdown=float(m.max_drawdown),
        total_return=float(m.total_return),
        n_bars=len(equity),
        final_equity=float(equity.iloc[-1]),
    )


def run_strategy(
    panel: pd.DataFrame,
    strat: TSMOMLong | CSMomentum,
    fees_bps: float = 4.0,
) -> pd.Series:
    """Execute a target-weight strategy through the standard PortfolioEngine.
    Returns the equity curve."""
    weights = strat.target_weights(panel)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=252)
    res = eng.run(panel, weights)
    return res.equity


def split_70_30(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(panel)
    cut = int(n * 0.7)
    return panel.iloc[:cut], panel.iloc[cut:]


def expanding_window_oos(
    panel: pd.DataFrame,
    strat: TSMOMLong,
    n_folds: int = 5,
    fees_bps: float = 4.0,
) -> list[RunSummary]:
    """5-fold expanding-window OOS Sharpe.

    The strategy uses literature-default parameters with no in-sample
    tuning, so the "train" period is just historical context. Each fold
    runs the strategy on a strictly expanding panel and reports metrics
    on the most recent slice (the new window vs the prior fold).
    """
    n = len(panel)
    # Skip the first ~1 year (calibration warmup window for momentum + vol)
    warmup = 252 + 63
    if n < warmup + n_folds * 30:
        raise ValueError(
            f"Need more bars for {n_folds} folds. Have {n}, need {warmup + n_folds * 30}."
        )
    fold_size = (n - warmup) // n_folds
    out: list[RunSummary] = []
    for k in range(n_folds):
        end = warmup + (k + 1) * fold_size
        sub = panel.iloc[:end]
        equity = run_strategy(sub, strat, fees_bps=fees_bps)
        # Report metrics on just the most recent fold-slice.
        slice_start = end - fold_size
        slice_eq = equity.iloc[slice_start:]
        out.append(_summarise_equity(slice_eq))
    return out


def regime_breakdown(
    equity: pd.Series, regimes: dict[str, tuple[str, str]]
) -> dict[str, RunSummary]:
    out: dict[str, RunSummary] = {}
    for label, (a, b) in regimes.items():
        seg = equity.loc[a:b]
        out[label] = _summarise_equity(seg)
    return out


def parameter_sensitivity(
    panel: pd.DataFrame,
    lookbacks: list[int],
    vol_targets: list[float],
    fees_bps: float = 4.0,
) -> pd.DataFrame:
    rows = []
    for lb in lookbacks:
        for vt in vol_targets:
            strat = TSMOMLong(
                lookback_days=lb,
                skip_days=21,
                vol_window=63,
                rebalance_days=21,
                vol_target=vt,
                max_gross=1.0,
                periods_per_year=252,
            )
            eq = run_strategy(panel, strat, fees_bps=fees_bps)
            s = _summarise_equity(eq)
            rows.append(
                {
                    "lookback": lb,
                    "vol_target": vt,
                    "sharpe": round(s.sharpe, 3),
                    "cagr": round(s.cagr, 4),
                    "maxdd": round(s.max_drawdown, 4),
                }
            )
    return pd.DataFrame(rows)


def correlation_vs_cs_momentum(panel: pd.DataFrame, fees_bps: float = 4.0) -> float:
    """Daily-return correlation of TSMOMLong vs CSMomentum on the same panel.

    CSMomentum wasn't designed for FX, but it's a valid sanity benchmark:
    if the two strategies' equity-curve returns are nearly the same, the
    new strategy adds no diversification value.
    """
    tsm = TSMOMLong(
        lookback_days=252,
        skip_days=21,
        vol_window=63,
        rebalance_days=21,
        vol_target=0.10,
    )
    csm = CSMomentum(lookback=126, top_k=3, holding_period=21)
    eq_t = run_strategy(panel, tsm, fees_bps=fees_bps)
    eq_c = run_strategy(panel, csm, fees_bps=fees_bps)
    rets = pd.DataFrame({"tsmom": eq_t.pct_change(), "csmom": eq_c.pct_change()}).dropna()
    return float(rets.corr().iloc[0, 1])


def main() -> None:
    panel = load_combined_panel(start="2019-01-01")
    print(f"Panel: {panel.shape}, range {panel.index.min().date()} → {panel.index.max().date()}")
    print(f"Assets: {list(panel.columns)}")

    fees = 4.0  # bps; basket-weighted blend (FX 2bps + WTI 5bps)

    # ------------------ Headline run ------------------
    base = TSMOMLong(
        lookback_days=252,
        skip_days=21,
        vol_window=63,
        rebalance_days=21,
        vol_target=0.10,
        max_gross=1.0,
        periods_per_year=252,
    )
    eq_full = run_strategy(panel, base, fees_bps=fees)
    full_summary = _summarise_equity(eq_full)
    print("\n[Headline — full sample, default params]")
    print(json.dumps(full_summary.__dict__, indent=2, default=str))

    # ------------------ 70/30 OOS ------------------
    _train_panel, test_panel = split_70_30(panel)
    eq_test = run_strategy(test_panel, base, fees_bps=fees)
    test_summary = _summarise_equity(eq_test)
    print(
        f"\n[70/30 OOS — test from {test_panel.index.min().date()} to {test_panel.index.max().date()}]"
    )
    print(json.dumps(test_summary.__dict__, indent=2, default=str))

    # ------------------ 5-fold expanding-window OOS ------------------
    folds = expanding_window_oos(panel, base, n_folds=5, fees_bps=fees)
    fold_sharpes = [round(f.sharpe, 3) for f in folds]
    print("\n[5-fold expanding-window OOS Sharpes]")
    print(fold_sharpes)
    print(f"  mean OOS Sharpe = {np.nanmean(fold_sharpes):.3f}")

    # ------------------ Regime breakdown ------------------
    regimes = {
        "2020-2021 (COVID + recovery)": ("2020-01-01", "2021-12-31"),
        "2022 (Fed hiking, USD bull)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (post-tightening)": ("2023-01-01", "2025-12-31"),
    }
    rb = regime_breakdown(eq_full, regimes)
    print("\n[Regime breakdown — full-sample equity restricted to regime]")
    for k, v in rb.items():
        print(f"  {k}: Sharpe={v.sharpe:.2f} CAGR={v.cagr:.2%} MaxDD={v.max_drawdown:.2%}")

    # ------------------ Parameter sensitivity ------------------
    sens = parameter_sensitivity(
        panel,
        lookbacks=[126, 189, 252],
        vol_targets=[0.05, 0.10, 0.15],
        fees_bps=fees,
    )
    print("\n[Parameter sensitivity — Sharpe / CAGR / MaxDD]")
    print(sens.to_string(index=False))

    # ------------------ Buy-and-hold benchmark ------------------
    eq_bh = buy_and_hold_equity(panel, weights={c: 1.0 / panel.shape[1] for c in panel.columns})
    bh_summary = _summarise_equity(eq_bh)
    print("\n[Equal-weight buy-and-hold of the same panel]")
    print(json.dumps(bh_summary.__dict__, indent=2, default=str))

    # ------------------ Correlation vs CSMomentum ------------------
    corr = correlation_vs_cs_momentum(panel, fees_bps=fees)
    print(f"\n[Correlation vs CSMomentum on same panel]: {corr:.3f}")


if __name__ == "__main__":
    main()
