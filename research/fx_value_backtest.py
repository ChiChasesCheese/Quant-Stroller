"""Walk-forward validation harness for the FX value strategy.

What this script does
---------------------
1. Loads daily LOCAL/USD spot from ``datasets/exchange-rates`` for a
   curated universe of free-floating G10 currencies (excluding managed
   pegs and the SNB-pegged CHF window of 2011-09 → 2015-01).
2. Computes the FX-value target weights (``FXValue.target_weights``).
3. Reports the headline acceptance evidence:
   - basket OOS Sharpe via (a) 70/30 train/test split and (b) 5-fold
     expanding-window walk-forward, **with every fold's Sharpe printed**
     (not just the mean — that's the BACKLOG rule).
   - 2x-cost robustness row.
   - Parameter stability across 3 nearby (lookback, quantile) settings.
   - Regime decomposition: 1990s, 2000-2007, 2008-2014, 2015-2021, 2022+.
   - Correlation vs S&P 500 buy-and-hold (the equity book proxy).
4. Saves results as a markdown table (printed to stdout) for the research
   note.

Runs entirely from cached parquet under ``research/data/`` once the first
fetch succeeds. No network is required for re-runs.

Acceptance criteria mapping
---------------------------
This script *computes* the numbers the research note then interprets
against the tightened criteria (basket OOS Sharpe >= 1.0 with worst-fold
>= 0 for criterion 1, OR >= 0.5 with corr < 0.4 for criterion 2, plus
2x-cost survival, regime breakdown not catastrophic, etc.). The script
itself doesn't pass/fail-judge — the maintainer reads the table.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from quant.strategy.fx_value import FXValue, fx_long_short_returns  # noqa: E402
from research.data_loader import fetch_fx_panel, fetch_sp500  # noqa: E402

# --- universe ----------------------------------------------------------------
# Free-floating G10 currencies present in the dataset. We *exclude* managed /
# pegged regimes (China, Hong Kong, Singapore, Malaysia, Thailand, etc.) and
# emerging-market currencies whose dynamics are dominated by capital-controls
# and crisis devaluations rather than PPP. We also exclude Denmark (DKK), which
# has been pegged to the EUR (ERM-II ±2.25% band) since 1999 — the band crushes
# the standalone value signal.
UNIVERSE = [
    "Australia",
    "Canada",
    "Euro",
    "Japan",
    "New Zealand",
    "Norway",
    "Sweden",
    "Switzerland",
    "United Kingdom",
]

# CHF Swiss-National-Bank floor on EUR/CHF: 6 Sep 2011 → 15 Jan 2015. During
# this window CHF/USD effectively tracks EUR/USD with no idiosyncratic vol,
# and on the unpeg day it jumped >20% intraday. Both behaviors would generate
# fake value signals. We blank CHF in the window (inclusive) so the rolling
# z-score's std stays sane and the unpeg day's price spike doesn't lever in
# a fake mean-reversion bet.
CHF_PEG_START = "2011-09-06"
CHF_PEG_END = "2015-01-15"


@dataclass
class Diagnostics:
    """Summary metrics from one walk-forward leg."""

    label: str
    n_bars: int
    sharpe: float
    cagr: float
    max_dd: float
    n_trades: int


def annualized_sharpe(returns: pd.Series, periods_per_year: int = 252) -> float:
    r = returns.dropna()
    if len(r) < 2 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(periods_per_year))


def cagr(equity: pd.Series, periods_per_year: int = 252) -> float:
    e = equity.dropna()
    if len(e) < 2 or e.iloc[0] <= 0:
        return 0.0
    years = len(e) / periods_per_year
    return float((e.iloc[-1] / e.iloc[0]) ** (1 / max(years, 1e-9)) - 1.0)


def max_drawdown(equity: pd.Series) -> float:
    e = equity.dropna()
    if e.empty:
        return 0.0
    peak = e.cummax()
    return float(((e / peak) - 1.0).min())


def load_universe() -> pd.DataFrame:
    fx = fetch_fx_panel(UNIVERSE).copy()
    # FX dataset has business-day calendar with some H.10 release gaps; the
    # value signal is fine on close-to-close so ffill within a 3-bar gap
    # (avoids tiny holes in single columns from torturing the rolling stats).
    fx = fx.ffill(limit=3)
    # Mask the SNB peg window for CHF.
    mask = (fx.index >= pd.Timestamp(CHF_PEG_START, tz="UTC")) & (
        fx.index <= pd.Timestamp(CHF_PEG_END, tz="UTC")
    )
    fx.loc[mask, "Switzerland"] = np.nan
    return fx


def walk_forward_split(
    close: pd.DataFrame, n_folds: int, warmup: int
) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """5-fold expanding-window walk-forward.

    Fold k uses ``close[: warmup + k * step]`` for in-sample (signal warm-up
    only, no fitting — the strategy has no fitted params) and the next
    ``step`` bars for out-of-sample evaluation. Returns the *full* slice
    (train + test) per fold so the strategy's rolling lookback stays
    continuous, and the eval-on-test mask separately.
    """
    n = len(close)
    test_start_min = warmup
    step = (n - test_start_min) // n_folds
    if step <= 0:
        raise ValueError(
            f"walk_forward_split: not enough bars ({n}) for warmup={warmup} + {n_folds} folds"
        )
    folds: list[tuple[pd.DataFrame, pd.DataFrame]] = []
    for k in range(n_folds):
        test_start = test_start_min + k * step
        test_end = test_start + step if k < n_folds - 1 else n
        full_slice = close.iloc[:test_end]
        # Test mask (boolean DataFrame restricted to the test window only).
        test_window = close.iloc[test_start:test_end]
        folds.append((full_slice, test_window))
    return folds


def run_strategy(close: pd.DataFrame, params: dict, cost_bps: float) -> pd.DataFrame:
    s = FXValue(**params)
    weights = s.target_weights(close)
    return fx_long_short_returns(close, weights, cost_bps_per_leg=cost_bps)


def diagnostics_from_pnl(pnl: pd.DataFrame, label: str) -> Diagnostics:
    rets = pnl["net"]
    # rough trade count: number of rebalance events with any weight change.
    trades = int((pnl["cost"] > 0).sum())
    return Diagnostics(
        label=label,
        n_bars=len(rets),
        sharpe=annualized_sharpe(rets),
        cagr=cagr((1 + rets).cumprod()),
        max_dd=max_drawdown((1 + rets).cumprod()),
        n_trades=trades,
    )


def main() -> None:
    close = load_universe()
    print(f"# Universe: {list(close.columns)}")
    print(f"# Bars:     {len(close)}  ({close.index[0].date()} -> {close.index[-1].date()})")

    # ------------------------------------------------------------------
    # 1. Baseline run — full sample, default params, 2 bps/leg cost.
    # ------------------------------------------------------------------
    base_params = dict(
        lookback=1260, quantile=0.33, rebalance_period=21, gross_exposure=1.0, min_n_assets=4
    )
    base_pnl = run_strategy(close, base_params, cost_bps=2.0)
    base_diag = diagnostics_from_pnl(base_pnl, "Baseline (full sample, 2 bps/leg)")
    print("\n## Baseline (full sample)")
    print(
        f"  Sharpe={base_diag.sharpe:.2f}   CAGR={base_diag.cagr:.2%}   "
        f"MaxDD={base_diag.max_dd:.2%}   trades={base_diag.n_trades}"
    )

    # ------------------------------------------------------------------
    # 2. 70/30 split (train: signal warmup; test: OOS)
    # ------------------------------------------------------------------
    split_idx = int(len(close) * 0.7)
    train_close = close.iloc[:split_idx]
    test_close_full = close  # signal needs trailing history → full slice
    # Score only the test window's returns.
    test_pnl_all = run_strategy(test_close_full, base_params, cost_bps=2.0)
    oos_pnl = test_pnl_all.iloc[split_idx:]
    oos_diag = diagnostics_from_pnl(oos_pnl, "OOS 70/30")
    is_pnl = run_strategy(train_close, base_params, cost_bps=2.0)
    is_diag = diagnostics_from_pnl(is_pnl, "IS 70/30")
    print("\n## 70/30 train/test")
    print(f"  IS  Sharpe={is_diag.sharpe:.2f}  ({is_diag.n_bars} bars)")
    print(f"  OOS Sharpe={oos_diag.sharpe:.2f}  ({oos_diag.n_bars} bars)")

    # ------------------------------------------------------------------
    # 3. 5-fold expanding-window — per-fold Sharpe + worst fold.
    # ------------------------------------------------------------------
    n_folds = 5
    warmup_bars = base_params["lookback"] + 21  # lookback + one rebalance period
    folds = walk_forward_split(close, n_folds=n_folds, warmup=warmup_bars)
    fold_sharpes: list[float] = []
    print("\n## 5-fold expanding-window walk-forward (per-fold OOS Sharpe)")
    for k, (full, test_window) in enumerate(folds):
        pnl_full = run_strategy(full, base_params, cost_bps=2.0)
        test_pnl = pnl_full.loc[test_window.index]
        sh = annualized_sharpe(test_pnl["net"])
        fold_sharpes.append(sh)
        print(
            f"  Fold {k + 1}: Sharpe={sh:.2f}  bars={len(test_pnl)}  "
            f"start={test_window.index[0].date()}  end={test_window.index[-1].date()}"
        )
    worst = float(min(fold_sharpes))
    mean = float(np.mean(fold_sharpes))
    print(f"  Mean fold Sharpe = {mean:.2f}   Worst fold = {worst:.2f}")

    # ------------------------------------------------------------------
    # 4. 2x cost robustness.
    # ------------------------------------------------------------------
    cost2_pnl = run_strategy(close, base_params, cost_bps=4.0)
    cost2_diag = diagnostics_from_pnl(cost2_pnl, "2x cost")
    print("\n## 2x cost (4 bps/leg)")
    print(f"  Sharpe={cost2_diag.sharpe:.2f}   CAGR={cost2_diag.cagr:.2%}")

    # Re-do walk-forward at 2x cost.
    fold_sharpes_2x: list[float] = []
    for full, test_window in folds:
        pnl_full = run_strategy(full, base_params, cost_bps=4.0)
        test_pnl = pnl_full.loc[test_window.index]
        fold_sharpes_2x.append(annualized_sharpe(test_pnl["net"]))
    print(f"  2x-cost worst-fold OOS Sharpe = {min(fold_sharpes_2x):.2f}")

    # ------------------------------------------------------------------
    # 5. Parameter stability (3 nearby points).
    # ------------------------------------------------------------------
    param_grid = [
        dict(lookback=1260, quantile=0.33, rebalance_period=21),  # base
        dict(lookback=1000, quantile=0.33, rebalance_period=21),
        dict(lookback=1500, quantile=0.33, rebalance_period=21),
        dict(lookback=1260, quantile=0.25, rebalance_period=21),
        dict(lookback=1260, quantile=0.40, rebalance_period=21),
        dict(lookback=1260, quantile=0.33, rebalance_period=5),
        dict(lookback=1260, quantile=0.33, rebalance_period=63),
    ]
    print("\n## Parameter neighborhood — full-sample net Sharpe @ 2 bps/leg")
    for p in param_grid:
        full_p = {**base_params, **p}
        pnl_p = run_strategy(close, full_p, cost_bps=2.0)
        sh = annualized_sharpe(pnl_p["net"])
        print(
            f"  lb={p.get('lookback')}  q={p.get('quantile')}  r={p.get('rebalance_period')}"
            f"   Sharpe={sh:.2f}"
        )

    # ------------------------------------------------------------------
    # 6. Regime decomposition (subperiods).
    # ------------------------------------------------------------------
    regimes = [
        ("1990s", "1990-01-01", "1999-12-31"),
        ("2000-2007", "2000-01-01", "2007-12-31"),
        ("2008-2014 (GFC + ZIRP)", "2008-01-01", "2014-12-31"),
        ("2015-2021 (post-GFC)", "2015-01-01", "2021-12-31"),
        ("2022-present (hiking)", "2022-01-01", "2026-12-31"),
    ]
    print("\n## Regime decomposition — OOS sharpe by sub-period (signal uses full warm-up)")
    full_pnl = run_strategy(close, base_params, cost_bps=2.0)
    for label, start, end in regimes:
        mask = (full_pnl.index >= pd.Timestamp(start, tz="UTC")) & (
            full_pnl.index <= pd.Timestamp(end, tz="UTC")
        )
        sub = full_pnl.loc[mask, "net"]
        if len(sub) < 30:
            print(f"  {label:<28s}  (insufficient bars — skipping)")
            continue
        sub_eq = (1 + sub).cumprod()
        print(
            f"  {label:<28s}  Sharpe={annualized_sharpe(sub):.2f}   "
            f"CAGR={cagr(sub_eq):.2%}   MaxDD={max_drawdown(sub_eq):.2%}   bars={len(sub)}"
        )

    # ------------------------------------------------------------------
    # 7. Correlation with the equity book (proxied by S&P 500 buy-and-hold).
    #    The repo's strategies are all long-equity-correlated; if FX value is
    #    truly orthogonal, its daily-return correlation to SP500 should be
    #    near zero across the overlap window.
    # ------------------------------------------------------------------
    sp = fetch_sp500().set_index("ts")["close"].sort_index()
    # vijinho/sp500 doesn't carry a tz — make it UTC.
    if sp.index.tz is None:
        sp.index = sp.index.tz_localize("UTC")
    sp_rets = sp.pct_change().dropna()
    joined = pd.concat(
        [full_pnl["net"].rename("fx_value"), sp_rets.rename("sp500")], axis=1
    ).dropna()
    if len(joined) > 30:
        rho = float(joined.corr().iloc[0, 1])
        print(f"\n## Correlation vs S&P 500 daily returns (n={len(joined)}): rho = {rho:.3f}")

    # ------------------------------------------------------------------
    # 8. Multiple-testing self-audit.
    # ------------------------------------------------------------------
    print("\n## Multiple-testing self-audit")
    print("  Universe sizes tried: 1 (the universe is fixed pre-analysis from BACKLOG rules).")
    print(
        f"  Parameter grid: {len(param_grid)} points (one base + 6 neighbors). "
        f"No grid search — the report shows neighborhood stability, not max-cherrypicking."
    )
    print("  Cost levels tested: 2 (1x = 2 bps/leg, 2x = 4 bps/leg).")
    print("  Headline is the basket OOS metric (no single-currency cherry-picking).")

    # Per-currency contribution (for the research note, not a criterion).
    print("\n## Per-currency PnL contribution (full sample, signed weight * log spot return)")
    spot = close.where(close > 0).astype(float)
    log_spot = np.log(spot)
    long_ret = -log_spot.diff()  # currency-by-currency "long it" daily return
    weights_exec = FXValue(**base_params).target_weights(close).shift(1).fillna(0.0)
    contrib = (weights_exec * long_ret).sum(axis=0).sort_values(ascending=False)
    for cur, c in contrib.items():
        print(f"  {cur:<20s}  {c:+.4f}")


if __name__ == "__main__":
    main()
