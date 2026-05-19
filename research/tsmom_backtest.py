"""TSMOM FX backtest harness.

Produces the headline numbers used in research/tsmom.md:

  - Full-period OOS Sharpe on a G10 FX universe (USD/JPY ± reciprocal,
    EUR/USD, GBP/USD, USD/CHF, USD/CAD, AUD/USD ± reciprocals).
  - 70/30 train/test split: the strategy is parameter-free at train time
    (no fitting — we use literature-standard 12-1 month with 60d vol).
    OOS = 2018-2026, IS = 1999-2017.
  - 5-fold expanding-window walk-forward OOS Sharpe.
  - Regime decomposition: 2020-2021, 2022 (Fed hiking), 2023-2025.
  - Parameter stability: 3 neighbouring (lookback, skip) combinations.
  - Correlation with the existing FX-applicable repo strategies.

Run:
    uv run python research/tsmom_backtest.py

The script is idempotent: on repeated runs it re-uses the cached CSV in
research/_cache/ so no extra network is required after the first run.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from tsmom_data import fx_close_panel

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.tsmom import TSMomentum

FX_FEES_BPS = 2.0
PERIODS_PER_YEAR = 252


# ----------------------------------------------------------------------
def _run(close: pd.DataFrame, strat: PortfolioStrategy, fees_bps: float = FX_FEES_BPS):
    w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=PERIODS_PER_YEAR)
    return eng.run(close, w)


def _summary_row(name: str, equity: pd.Series, prefix: str = "") -> dict:
    m = compute_metrics(equity, periods_per_year=PERIODS_PER_YEAR)
    return {
        "name": f"{prefix}{name}",
        "n_days": len(equity),
        "total_return": round(m.total_return, 4),
        "cagr": round(m.cagr, 4),
        "sharpe": round(m.sharpe, 3),
        "sortino": round(m.sortino, 3),
        "max_dd": round(m.max_drawdown, 4),
        "calmar": round(m.calmar, 3),
    }


# ----------------------------------------------------------------------
def regime_decomposition(close: pd.DataFrame, strat: PortfolioStrategy) -> pd.DataFrame:
    """Split the equity curve into the three required regimes and
    re-compute metrics on each slice."""
    res = _run(close, strat)
    equity = res.equity
    regimes = {
        "2020-2021 (covid+rally)": ("2020-01-01", "2021-12-31"),
        "2022 (Fed-hiking bear)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (post-cycle)": ("2023-01-01", "2025-12-31"),
    }
    rows = [_summary_row("full", equity)]
    for label, (start, end) in regimes.items():
        slc = equity.loc[start:end]
        if len(slc) < 30:
            continue
        # Re-base the slice so total_return is meaningful within the window.
        slc = slc / slc.iloc[0] * 10_000.0
        rows.append(_summary_row(label, slc))
    return pd.DataFrame(rows)


def walk_forward(close: pd.DataFrame, strat_factory) -> pd.DataFrame:
    """5-fold expanding-window walk-forward.

    Fold k uses [start, start + k*step) as the "warm-up" and computes
    metrics on the immediately-following step-sized window. Because TSMOM
    has no fitted parameters (we use literature-standard 12-1m / 60d vol),
    this is purely an out-of-sample stability check rather than a
    hyperparameter search.
    """
    rows: list[dict] = []
    total = len(close)
    n_folds = 5
    # Reserve ~ 252 + skip warmup at the start.
    warmup = 300
    body = total - warmup
    fold_len = body // n_folds
    for k in range(n_folds):
        oos_start = warmup + k * fold_len
        oos_end = oos_start + fold_len if k < n_folds - 1 else total
        close_slice = close.iloc[:oos_end]
        strat = strat_factory()
        res = _run(close_slice, strat)
        # Take the OOS slice of the equity curve (everything after the
        # warmup + previous folds).
        eq_full = res.equity
        eq_oos = eq_full.iloc[oos_start:oos_end]
        if eq_oos.empty:
            continue
        eq_oos_rebased = eq_oos / eq_oos.iloc[0] * 10_000.0
        rows.append(
            _summary_row(
                f"fold_{k + 1}_[{eq_oos.index[0].date()}..{eq_oos.index[-1].date()}]",
                eq_oos_rebased,
            )
        )
    return pd.DataFrame(rows)


def parameter_stability(close: pd.DataFrame) -> pd.DataFrame:
    """Neighbouring (lookback, skip, vol_window) triples around the
    literature-standard center (252, 21, 60).

    Acceptance: Sharpe of the best variant within ≤30% of the *median*
    of the panel (avoids a single lucky run inflating the headline).
    """
    grid = [
        (189, 21, 60),  # 9-1 month
        (252, 21, 60),  # 12-1 month (default)
        (315, 21, 60),  # 15-1 month
        (252, 0, 60),  # no skip
        (252, 42, 60),  # 2-month skip
        (252, 21, 30),  # faster vol estimate
        (252, 21, 90),  # slower vol estimate
    ]
    rows: list[dict] = []
    for lookback, skip, vw in grid:
        strat = TSMomentum(
            lookback=lookback,
            skip=skip,
            vol_window=vw,
            target_vol=0.10,
            rebalance_days=21,
            periods_per_year=PERIODS_PER_YEAR,
        )
        res = _run(close, strat)
        rows.append(_summary_row(f"L{lookback}_s{skip}_v{vw}", res.equity, prefix=""))
    return pd.DataFrame(rows)


def correlation_vs_existing(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute daily-return correlation matrix between TSMOM and a
    handful of existing repo strategies, all run on the same FX panel.

    Returns: (summary_table, correlation_matrix).
    """
    strategies: dict[str, PortfolioStrategy] = {
        "tsmom": TSMomentum(
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=21,
            periods_per_year=PERIODS_PER_YEAR,
        ),
        "cs_momentum": CSMomentum(lookback=63, top_k=3, holding_period=21),
        "trend_following_dc": TrendFollowing(
            entry_lookback=63, exit_lookback=21, regime_filter=True, trend_period=200
        ),
        "risk_parity": RiskParity(vol_window=60, rebalance_days=21),
    }
    summary_rows: list[dict] = []
    returns: dict[str, pd.Series] = {}
    for name, strat in strategies.items():
        res = _run(close, strat)
        summary_rows.append(_summary_row(name, res.equity))
        returns[name] = res.equity.pct_change().fillna(0.0)
    rets_df = pd.DataFrame(returns)
    corr = rets_df.corr().round(3)
    return pd.DataFrame(summary_rows), corr


def main() -> None:
    print("Loading G10 FX panel (cached after first run)...")
    close = fx_close_panel(start="1999-01-01", include_reciprocals=True)
    print(f"Loaded: {close.shape[0]} bars x {close.shape[1]} columns")
    print(f"Range: {close.index.min().date()} → {close.index.max().date()}\n")

    # ---------------- 1. Train / test 70-30 ----------------
    n = len(close)
    train_end = int(n * 0.7)
    train = close.iloc[:train_end]
    test = close.iloc[train_end:]
    print(f"Train: {train.index.min().date()}..{train.index.max().date()} ({len(train)} bars)")
    print(f"Test : {test.index.min().date()}..{test.index.max().date()} ({len(test)} bars)\n")

    strat = TSMomentum(
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.10,
        rebalance_days=21,
        periods_per_year=PERIODS_PER_YEAR,
    )
    # The strategy has no fitted params; we re-run on the full panel and
    # slice the equity curve at the train/test boundary so OOS retains
    # the full warm-up history.
    res_full = _run(close, strat)
    eq_train = res_full.equity.iloc[:train_end]
    eq_test = res_full.equity.iloc[train_end:]
    eq_train_rebased = eq_train / eq_train.iloc[0] * 10_000.0
    eq_test_rebased = eq_test / eq_test.iloc[0] * 10_000.0

    is_oos = pd.DataFrame(
        [
            _summary_row("IS (1999-2018)", eq_train_rebased),
            _summary_row("OOS (2018-2026)", eq_test_rebased),
            _summary_row("FULL (1999-2026)", res_full.equity),
        ]
    )
    print("=" * 60)
    print("Train / OOS / Full")
    print("=" * 60)
    print(is_oos.to_string(index=False))

    # ---------------- 2. Walk-forward ----------------
    print("\n" + "=" * 60)
    print("5-fold expanding-window walk-forward")
    print("=" * 60)
    wf = walk_forward(
        close,
        lambda: TSMomentum(
            lookback=252,
            skip=21,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=21,
            periods_per_year=PERIODS_PER_YEAR,
        ),
    )
    print(wf.to_string(index=False))

    # ---------------- 3. Regime decomposition ----------------
    print("\n" + "=" * 60)
    print("Regime decomposition")
    print("=" * 60)
    reg = regime_decomposition(close, strat)
    print(reg.to_string(index=False))

    # ---------------- 4. Parameter stability ----------------
    print("\n" + "=" * 60)
    print("Parameter stability (neighbour sweep)")
    print("=" * 60)
    ps = parameter_stability(close)
    print(ps.to_string(index=False))
    sh = ps["sharpe"]
    if len(sh) > 0:
        print(
            f"\nSharpe range: min={sh.min():.3f}  median={sh.median():.3f}  "
            f"max={sh.max():.3f}  ratio(max/median)={sh.max() / max(sh.median(), 1e-9):.2f}"
        )

    # ---------------- 5. Correlation vs existing strategies ----------------
    print("\n" + "=" * 60)
    print("Correlation vs existing repo strategies (FX universe)")
    print("=" * 60)
    summ, corr = correlation_vs_existing(close)
    print(summ.to_string(index=False))
    print("\nDaily-return correlation matrix:")
    print(corr.to_string())

    # ---------------- 6. Per-asset attribution ----------------
    print("\n" + "=" * 60)
    print("Per-asset attribution (full period)")
    print("=" * 60)
    print(res_full.asset_contrib.to_string())


if __name__ == "__main__":
    main()
