"""End-to-end validation of CSReversal — primary on traditional markets.

Disciplines enforced (per the round's task brief):
  - Primary validation on traditional markets (FX, US equities).
  - Crypto only as a supplementary cross-check.
  - Walk-forward / OOS evaluation (70/30 split + 5-fold expanding window).
  - Realistic round-trip costs: 2 bps (FX), 5 bps (US equity), 10 bps (crypto).
  - Parameter stability around the literature defaults.
  - Regime decomposition: 2020-21 bull, 2022 bear, 2023-25 recovery.
  - Correlation matrix vs existing momentum strategies.

Sandbox network constraint
--------------------------
The agent sandbox blocks every host except ``raw.githubusercontent.com``.
yfinance / ccxt / Alpaca REST are unreachable. We work around this by
fetching three public GitHub-hosted CSVs:

  - ``datasets/exchange-rates``     22 daily FX series, 1971-2026 (current)
  - ``yhilpisch/py4fi2nd``          12 daily US equity / ETF series, 2010-2018
  - ``coinmetrics/data``            daily crypto reference rates 2010-2026

The FX series carries the full 2020-2025 regime; the US equity series
ends 2018-06-29. We report both — see ``research/rejected/cs_reversal.md``
for the final verdict and the criterion-by-criterion scorecard.

Reproduce: ``uv run python research/cs_reversal_backtest.py``
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Allow `from data_loader import ...` when invoked from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from data_loader import (
    fetch_coin,
    fetch_fx_panel,
    fetch_py4fi_panel,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.cs_reversal import CSReversal
from quant.strategy.trend_following import TrendFollowing

# ----------------------------------------------------------------------
# A. Universe builders
# ----------------------------------------------------------------------

FX_COUNTRIES = ["Australia", "Canada", "Euro", "Japan", "Switzerland", "United Kingdom"]
US_STOCKS = ["AAPL.O", "MSFT.O", "INTC.O", "AMZN.O", "GS.N"]
CRYPTO_SYMBOLS = ["btc", "eth", "bnb", "ltc", "xrp", "ada"]


def fx_close_panel(start: str = "2000-01-01") -> pd.DataFrame:
    """Wide FX panel in USD-per-foreign convention (intuitive: 'up = strong')."""
    raw = fetch_fx_panel(FX_COUNTRIES)
    raw = raw[raw.index >= pd.Timestamp(start, tz="UTC")]
    # Invert: source is foreign-per-USD. To treat each currency as an asset
    # priced in USD (so "rate goes up" = "the currency strengthened vs USD"
    # = "long this asset wins"), we take 1/rate. Rank-based strategies
    # are not invariant to this (pct_change of 1/x differs in sign from
    # pct_change of x by construction), so this orientation matters.
    inverted = 1.0 / raw
    inverted.columns = ["AUD", "CAD", "EUR", "JPY", "CHF", "GBP"]
    return inverted


def stock_close_panel(start: str = "2010-01-01") -> pd.DataFrame:
    raw = fetch_py4fi_panel(US_STOCKS)
    return raw[raw.index >= pd.Timestamp(start, tz="UTC")]


def crypto_close_panel(start: str = "2019-01-01") -> pd.DataFrame:
    series = {}
    for sym in CRYPTO_SYMBOLS:
        df = fetch_coin(sym)
        df = df[df["ts"] >= pd.Timestamp(start, tz="UTC")].set_index("ts")["close"]
        series[sym.upper()] = df
    wide = pd.concat(series, axis=1).sort_index()
    wide.index.name = "ts"
    wide = wide.ffill(limit=3).dropna(how="any")
    return wide


# ----------------------------------------------------------------------
# B. Long-only target-weight backtester with explicit cost charge
# ----------------------------------------------------------------------


def run_weights_backtest(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fee_bps_per_side: float,
    periods_per_year: int,
) -> pd.Series:
    """Daily-rebalanced backtest of a target-weight matrix.

    Convention: weights at t are decided from data up to t (the strategy
    is causal); they are shifted by one bar so they execute at t+1's
    close. Costs are levied as ``fee_bps_per_side`` on the L1 turnover
    of the EXECUTED weights between consecutive bars.

    This implementation is independent of vectorbt and is intentionally
    transparent: 30 lines of arithmetic so the reader can read the cost
    treatment off the page. The single-shared-cash assumption is implicit
    in computing portfolio return as ``sum_i(w_i * r_i)`` (weights sum to <= 1).
    """
    close = close.copy()
    weights = weights.reindex_like(close).fillna(0.0)

    # Causal shift: decided at t, in force at t+1.
    w_exec = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)

    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fee_bps_per_side / 10_000.0)

    net = gross - cost
    equity = (1.0 + net).cumprod()
    return equity


# ----------------------------------------------------------------------
# C. Walk-forward harness
# ----------------------------------------------------------------------


def split_70_30(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(close)
    split = int(n * 0.70)
    return close.iloc[:split].copy(), close.iloc[split:].copy()


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strategy,
    n_folds: int = 5,
    min_train_frac: float = 0.30,
    fee_bps_per_side: float = 5.0,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Expanding-window walk forward. Strategy is fixed (no in-sample fit
    here — we use literature defaults), so each fold's OOS Sharpe is a
    pure OOS measurement on a non-overlapping window.

    Returns a DataFrame: one row per fold with start/end timestamps and
    realized Sharpe / MaxDD / CAGR.
    """
    n = len(close)
    min_train = int(n * min_train_frac)
    remaining = n - min_train
    fold_size = remaining // n_folds
    rows = []
    for k in range(n_folds):
        oos_start = min_train + k * fold_size
        oos_end = oos_start + fold_size if k < n_folds - 1 else n
        # Use the full close panel up to oos_end so rolling stats have
        # context; backtest equity is measured only over the OOS slice.
        ctx = close.iloc[:oos_end].copy()
        strat = make_strategy()
        w = strat.target_weights(ctx)
        eq_full = run_weights_backtest(ctx, w, fee_bps_per_side, periods_per_year)
        eq_oos = eq_full.iloc[oos_start:]
        # Re-normalize the OOS slice so each fold starts at 1.0.
        eq_oos = eq_oos / eq_oos.iloc[0]
        m = compute_metrics(eq_oos, periods_per_year=periods_per_year)
        rows.append(
            {
                "fold": k + 1,
                "start": ctx.index[oos_start].date(),
                "end": ctx.index[oos_end - 1].date(),
                "n_bars": oos_end - oos_start,
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "cagr": m.cagr,
                "total_ret": m.total_return,
            }
        )
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------
# D. Headline / param-grid / regime / correlation reports
# ----------------------------------------------------------------------


def headline(name: str, close: pd.DataFrame, fee_bps: float, periods_per_year: int) -> None:
    """Full-sample and 70/30 OOS headline numbers with the default params."""
    print(f"\n===== {name}  (n={len(close)}, fee={fee_bps:g} bps/side) =====")
    print(f"Window: {close.index.min().date()} -> {close.index.max().date()}")
    print(f"Universe: {list(close.columns)}")

    strat = CSReversal()
    w = strat.target_weights(close)
    eq_full = run_weights_backtest(close, w, fee_bps, periods_per_year)
    full = compute_metrics(eq_full, periods_per_year=periods_per_year)
    print(
        f"Full-sample default params: Sharpe={full.sharpe:.2f}, CAGR={full.cagr * 100:.1f}%, "
        f"MaxDD={full.max_drawdown * 100:.1f}%, TotalRet={full.total_return * 100:.1f}%"
    )

    _, test = split_70_30(close)
    strat_oos = CSReversal()
    # Compute the strategy on the FULL panel (uses lookback windows that
    # straddle the train/test boundary at the very first OOS bar), then
    # measure equity only on the OOS slice. Strictly causal because the
    # rolling stats are backward-looking.
    w_full = strat_oos.target_weights(close)
    eq_full2 = run_weights_backtest(close, w_full, fee_bps, periods_per_year)
    eq_oos = eq_full2.loc[test.index[0] :]
    eq_oos = eq_oos / eq_oos.iloc[0]
    oos = compute_metrics(eq_oos, periods_per_year=periods_per_year)
    print(
        f"OOS (70/30 split):          Sharpe={oos.sharpe:.2f}, CAGR={oos.cagr * 100:.1f}%, "
        f"MaxDD={oos.max_drawdown * 100:.1f}%, TotalRet={oos.total_return * 100:.1f}%"
    )


def walk_forward_table(
    name: str, close: pd.DataFrame, fee_bps: float, periods_per_year: int
) -> pd.DataFrame:
    print(f"\n----- Walk-forward (5 folds, expanding) on {name} -----")
    res = expanding_walk_forward(
        close,
        make_strategy=CSReversal,
        n_folds=5,
        fee_bps_per_side=fee_bps,
        periods_per_year=periods_per_year,
    )
    print(res.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    print(
        f"OOS Sharpe — mean={res.sharpe.mean():.2f}  "
        f"median={res.sharpe.median():.2f}  "
        f"min={res.sharpe.min():.2f}  "
        f"positive_folds={(res.sharpe > 0).sum()}/{len(res)}"
    )
    return res


def param_grid_report(name: str, close: pd.DataFrame, fee_bps: float, periods_per_year: int):
    """Adjacent-parameter Sharpe grid measured on the OOS (test) split.

    The task requires ≥3 neighbouring grid configurations to demonstrate
    that the literature defaults are not a knife-edge optimum.
    """
    print(f"\n----- Parameter grid (OOS-only Sharpe) on {name} -----")
    lookbacks = [3, 5, 7, 10]
    bottom_ks = [2, 3, 4]
    _, test = split_70_30(close)
    rows = []
    for lb in lookbacks:
        for k in bottom_ks:
            strat = CSReversal(
                lookback=lb,
                bottom_k=k,
                holding_period=lb,
                trend_window=200,
                use_trend_filter=True,
            )
            w = strat.target_weights(close)
            eq = run_weights_backtest(close, w, fee_bps, periods_per_year)
            eq_oos = eq.loc[test.index[0] :]
            eq_oos = eq_oos / eq_oos.iloc[0]
            m = compute_metrics(eq_oos, periods_per_year=periods_per_year)
            rows.append({"lookback": lb, "bottom_k": k, "sharpe": m.sharpe})
    grid = pd.DataFrame(rows).pivot(index="lookback", columns="bottom_k", values="sharpe")
    print(grid.to_string(float_format=lambda x: f"{x:6.3f}"))
    default = float(grid.loc[5, 3])
    neighbors = []
    for lb in lookbacks:
        for k in bottom_ks:
            if (lb, k) == (5, 3):
                continue
            if abs(lb - 5) <= 2 and abs(k - 3) <= 1:
                neighbors.append(float(grid.loc[lb, k]))
    if neighbors:
        spread = max(abs(default - n_) for n_ in neighbors)
        rel = spread / (abs(default) + 1e-9)
        print(
            f"default (lb=5, k=3) Sharpe={default:+.3f}  "
            f"adjacent_spread={spread:.3f}  relative={rel * 100:.0f}%"
        )


def regime_decomp(name: str, close: pd.DataFrame, fee_bps: float, periods_per_year: int) -> None:
    print(f"\n----- Regime decomposition on {name} -----")
    regimes = [
        ("2020-2021 bull", "2020-01-01", "2021-12-31"),
        ("2022 bear / rates", "2022-01-01", "2022-12-31"),
        ("2023-2025 recovery", "2023-01-01", "2025-12-31"),
    ]
    strat = CSReversal()
    w = strat.target_weights(close)
    eq = run_weights_backtest(close, w, fee_bps, periods_per_year)
    rows = []
    for label, s, e in regimes:
        mask = (eq.index >= pd.Timestamp(s, tz="UTC")) & (eq.index <= pd.Timestamp(e, tz="UTC"))
        sub = eq[mask]
        if len(sub) < 30:
            rows.append(
                {"regime": label, "n": len(sub), "sharpe": np.nan, "ret": np.nan, "max_dd": np.nan}
            )
            continue
        sub = sub / sub.iloc[0]
        m = compute_metrics(sub, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": label,
                "n": len(sub),
                "sharpe": m.sharpe,
                "ret": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    print(pd.DataFrame(rows).to_string(index=False, float_format=lambda x: f"{x:.3f}"))


def correlation_report(
    name: str, close: pd.DataFrame, fee_bps: float, periods_per_year: int
) -> None:
    """Daily-return correlation matrix vs existing strategies on the same
    universe. Computed on the full sample for stability of the estimate."""
    print(f"\n----- Strategy daily-return correlation on {name} -----")
    eqs = {}
    eqs["CSReversal"] = run_weights_backtest(
        close, CSReversal().target_weights(close), fee_bps, periods_per_year
    )
    eqs["CSMomentum_28_3"] = run_weights_backtest(
        close,
        CSMomentum(lookback=28, top_k=3, holding_period=7).target_weights(close),
        fee_bps,
        periods_per_year,
    )
    eqs["TrendFollowing"] = run_weights_backtest(
        close, TrendFollowing().target_weights(close), fee_bps, periods_per_year
    )
    # Buy-and-hold equal weight as a passive baseline.
    n_assets = len(close.columns)
    bh_w = pd.DataFrame(1.0 / n_assets, index=close.index, columns=close.columns)
    eqs["EqualWeight_BH"] = run_weights_backtest(close, bh_w, fee_bps, periods_per_year)

    rets = pd.DataFrame({k: v.pct_change() for k, v in eqs.items()}).dropna()
    corr = rets.corr()
    print(corr.to_string(float_format=lambda x: f"{x:+.3f}"))
    other = [c for c in corr.columns if c != "CSReversal"]
    avg_abs = corr.loc["CSReversal", other].abs().mean()
    print(f"avg |corr| of CSReversal vs others = {avg_abs:.3f}  (criterion-2 hurdle: < 0.4)")


# ----------------------------------------------------------------------
# E. Main
# ----------------------------------------------------------------------


def main() -> None:
    pd.set_option("display.width", 130)
    pd.set_option("display.max_columns", 30)

    # --- 1. FX (PRIMARY traditional market — full 2020-2025 regime) ---
    fx = fx_close_panel(start="2000-01-01")
    headline("FX (G6 majors, USD-per-foreign)", fx, fee_bps=2.0, periods_per_year=252)
    walk_forward_table("FX", fx, fee_bps=2.0, periods_per_year=252)
    param_grid_report("FX", fx, fee_bps=2.0, periods_per_year=252)
    regime_decomp("FX", fx, fee_bps=2.0, periods_per_year=252)
    correlation_report("FX", fx, fee_bps=2.0, periods_per_year=252)

    # --- 2. US equities (PRIMARY traditional market — older but ample sample) ---
    stk = stock_close_panel(start="2010-01-01")
    headline("US large-cap equities (py4fi)", stk, fee_bps=5.0, periods_per_year=252)
    walk_forward_table("US stocks", stk, fee_bps=5.0, periods_per_year=252)
    param_grid_report("US stocks", stk, fee_bps=5.0, periods_per_year=252)
    correlation_report("US stocks", stk, fee_bps=5.0, periods_per_year=252)
    print(
        "\n[note] py4fi dataset ends 2018-06-29 — regime decomposition over "
        "2020-2025 is not possible on this universe. Reported as cross-asset "
        "robustness only; the acceptance verdict rests on the FX result."
    )

    # --- 3. Crypto (supplementary cross-check ONLY — NOT acceptance evidence) ---
    crypto = crypto_close_panel(start="2019-01-01")
    headline("Crypto majors (cross-check only)", crypto, fee_bps=10.0, periods_per_year=365)
    walk_forward_table("Crypto", crypto, fee_bps=10.0, periods_per_year=365)
    regime_decomp("Crypto", crypto, fee_bps=10.0, periods_per_year=365)
    print(
        "\n[reminder] Crypto results are reported as supplementary evidence only. "
        "Per task instruction, acceptance is decided strictly on traditional-market results."
    )


if __name__ == "__main__":
    main()
