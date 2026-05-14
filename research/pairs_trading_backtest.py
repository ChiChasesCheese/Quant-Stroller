"""Validation harness for PairsTrading: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold,
*on traditional-market pairs*; crypto is appendix only):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4 (diversification).
  3. Strong regime sub-period performance with clean economic story.

Primary universe (all traditional markets):
  - US equity pair  : AAPL vs MSFT (2019-01-02 → 2024-11-29, 1489 bars)
  - FX pair         : EUR vs GBP    (2019-01-02 → 2026-05-08, 1837 bars)

Secondary equity pairs (robustness): AMZN/MSFT, GOOG/META, NVDA/AMZN.

Crypto appendix (cross-check only): BTC/ETH.

Usage::

    uv run python research/pairs_trading_backtest.py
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

from data_loader import (  # type: ignore[import-not-found]
    fetch_coin,
    fetch_equity,
    fetch_fx,
    merge_pair,
    slice_window,
)

from quant.alpha.spread_zscore import SpreadZScore
from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Pairs-aware backtester.
#
# A long-spread position is a synthetic asset: +1 USD of leg A and -beta USD
# of leg B (the rolling hedge ratio at entry). We normalise total gross
# exposure to 1.0 so PnL is unit-comparable across pairs.
#
# Causal execution: signals at bar t are decided on close[t] and executed at
# the NEXT close[t+1] — same convention the PortfolioEngine uses internally.
#
# Cost model: round-trip leg-by-leg fees on each rebalance, denominated in
# bps of *traded notional*. Default for equities 5 bps, FX 2 bps, crypto 10
# bps (each side independently).
# ---------------------------------------------------------------------------


@dataclass
class PairsBTOut:
    equity: pd.Series
    n_trades: int
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def pairs_backtest(
    bars: pd.DataFrame,
    strat: PairsTrading,
    fees_bps: float,
    periods_per_year: int,
    init_cash: float = 10_000.0,
) -> PairsBTOut:
    """Run PairsTrading on a two-leg bars frame and return PnL stats."""
    sig = strat.signals(bars)
    long_e = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    long_x = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    assert sig.short_entries is not None and sig.short_exits is not None
    short_e = sig.short_entries.reset_index(drop=True).astype(bool).to_numpy()
    short_x = sig.short_exits.reset_index(drop=True).astype(bool).to_numpy()
    n = len(bars)

    # Recompute the hedge ratio at every bar; lock the value at entry so the
    # exposure stays static until we close.
    beta_series = (
        SpreadZScore(
            beta_window=strat.beta_window,
            zscore_window=strat.zscore_window,
            leg_b_col=strat.leg_b_col,
        )
        .compute(bars)
        .reset_index(drop=True)
    )
    # The factor exposes z, but we need beta itself. Recompute the rolling beta.
    from quant.alpha.spread_zscore import rolling_ols_beta

    close_a = bars["close"].astype(float).reset_index(drop=True)
    close_b = bars[strat.leg_b_col].astype(float).reset_index(drop=True)
    log_a = np.log(close_a.where(close_a > 0))
    log_b = np.log(close_b.where(close_b > 0))
    beta_t = rolling_ols_beta(log_a, log_b, strat.beta_window).reset_index(drop=True)
    # silence unused-variable noise — beta_series exists for downstream inspection
    del beta_series

    # Weights per leg, in fraction of equity. Long spread → (+w, -beta * w_b).
    # We pick w_a, w_b so that |w_a| + |w_b * close_b/close_a| ≈ 1 (gross =
    # 1.0). Equivalent: dollar-neutral with target gross 1.
    # Simpler & robust: w_a = +/-0.5; w_b = -/+ 0.5 * beta. Gross ~ 0.5(1+|beta|).
    w_a = np.zeros(n)
    w_b = np.zeros(n)
    cur = 0
    entry_beta = np.nan
    for t in range(n):
        if cur == 0:
            if long_e[t]:
                cur = 1
                entry_beta = beta_t.iloc[t - 1] if t > 0 else np.nan
            elif short_e[t]:
                cur = -1
                entry_beta = beta_t.iloc[t - 1] if t > 0 else np.nan
        else:
            if (cur == 1 and long_x[t]) or (cur == -1 and short_x[t]):
                cur = 0
                entry_beta = np.nan
        if cur != 0 and np.isfinite(entry_beta):
            # Total gross dollar exposure normalised so leg-A + |beta|*leg-B = 1.
            g = 1.0 / (1.0 + abs(entry_beta))
            w_a[t] = g * cur
            w_b[t] = -g * cur * entry_beta

    # Causal execution: positions decided at t are filled at close of t+1.
    w_a_exec = np.concatenate([[0.0], w_a[:-1]])
    w_b_exec = np.concatenate([[0.0], w_b[:-1]])

    ret_a = close_a.pct_change().fillna(0.0).to_numpy()
    ret_b = close_b.pct_change().fillna(0.0).to_numpy()
    pnl = w_a_exec * ret_a + w_b_exec * ret_b

    # Per-leg turnover costs.
    fee = fees_bps / 1e4
    turn_a = np.abs(np.diff(np.concatenate([[0.0], w_a_exec])))
    turn_b = np.abs(np.diff(np.concatenate([[0.0], w_b_exec])))
    cost = (turn_a + turn_b) * fee
    net = pnl - cost
    equity = init_cash * np.cumprod(1.0 + net)
    n_trades = int(long_e.sum() + short_e.sum())

    eq_series = pd.Series(equity, index=bars["ts"].reset_index(drop=True))
    m = compute_metrics(eq_series, periods_per_year=periods_per_year)
    return PairsBTOut(
        equity=eq_series,
        n_trades=n_trades,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS.
# Like bb_reversion, we don't tune parameters between folds — the strategy
# uses fixed literature defaults. The expanding window proves time-period
# robustness, not overfit avoidance.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[PairsBTOut, PairsBTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        pairs_backtest(train, make_strat(), fees_bps, ppy),
        pairs_backtest(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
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
        r = pairs_backtest(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "n_trades": r.n_trades,
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep. 3 entry_z x 3 beta_window x 3 zscore_window.
# We report per-axis Sharpe ranges; robust ⇒ (max - min) / mean < 0.5.
# ---------------------------------------------------------------------------


def param_grid(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    rows = []
    for bw in (40, 60, 90):
        for zw in (20, 30, 45):
            for ez in (1.5, 2.0, 2.5):
                strat = PairsTrading(
                    beta_window=bw, zscore_window=zw, entry_z=ez, exit_z=0.5, max_hold=30
                )
                r = pairs_backtest(bars, strat, fees_bps, ppy)
                rows.append(
                    {
                        "beta_window": bw,
                        "zscore_window": zw,
                        "entry_z": ez,
                        "sharpe": r.sharpe,
                        "cagr": r.cagr,
                        "max_dd": r.max_dd,
                        "n_trades": r.n_trades,
                    }
                )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown. Sub-periods are hard-coded but match what bb_reversion
# uses: COVID & bull (2020-2021), Fed-hike bear (2022), recovery (2023-2025).
# ---------------------------------------------------------------------------


REGIMES: list[tuple[str, str, str]] = [
    ("2020-2021 (COVID + bull)", "2020-01-01", "2021-12-31"),
    ("2022 (Fed-hike bear)", "2022-01-01", "2022-12-31"),
    ("2023-2024 (recovery)", "2023-01-01", "2024-12-31"),
    ("2025+ (post-cut)", "2025-01-01", "2027-01-01"),
]


def regime_breakdown(
    bars: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    rows = []
    for label, lo, hi in REGIMES:
        sub = slice_window(bars, lo, hi)
        if len(sub) < 60:
            continue
        r = pairs_backtest(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "regime": label,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "n_trades": r.n_trades,
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation matrix against the existing repo strategies, computed on the
# *same primary-leg asset*. The pairs spread is market-neutral; correlations
# with directional strategies should be near zero, which is the point.
# ---------------------------------------------------------------------------


def existing_strategy_equity_long_only(
    single_bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    init_cash: float = 10_000.0,
) -> dict[str, pd.Series]:
    """Run a handful of repo strategies on a single-asset bars frame and
    return their equity curves keyed by name."""
    from quant.strategy.base import Signal

    def eq_from_signal(sig: Signal) -> pd.Series:
        close = single_bars["close"].astype(float).reset_index(drop=True).to_numpy()
        ent = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
        exi = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
        n = len(close)
        state = np.zeros(n)
        cur = 0.0
        for t in range(n):
            if ent[t]:
                cur = 1.0
            elif exi[t]:
                cur = 0.0
            state[t] = cur
        w = np.concatenate([[0.0], state[:-1]])
        rets = np.diff(close, prepend=close[0]) / close
        rets[0] = 0.0
        fee = fees_bps / 1e4
        cost = np.abs(np.diff(np.concatenate([[0.0], w]))) * fee
        net = w * rets - cost
        equity = init_cash * np.cumprod(1.0 + net)
        return pd.Series(equity, index=single_bars["ts"].reset_index(drop=True))

    out: dict[str, pd.Series] = {}
    for s in (
        SmaCrossover(fast=20, slow=50),
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
    ):
        sig = s.signals(single_bars)
        out[s.name] = eq_from_signal(sig)
    # Buy-and-hold benchmark. Use the bars["ts"] index so the curve aligns
    # with the strategy curves in downstream correlation math — without
    # this, concat sees a RangeIndex vs DatetimeIndex and returns all-NaN.
    ts_idx = pd.DatetimeIndex(single_bars["ts"].to_numpy())
    bh_close = single_bars["close"].astype(float).to_numpy()
    out["buy_and_hold"] = pd.Series(
        init_cash * (bh_close / bh_close[0]),
        index=ts_idx,
    )
    return out


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    """Return a Pearson correlation matrix of *daily returns*, not levels."""
    rets = pd.concat({k: v.pct_change().dropna() for k, v in curves.items()}, axis=1).dropna(
        how="any"
    )
    return rets.corr()


# ---------------------------------------------------------------------------
# Main driver.
# ---------------------------------------------------------------------------


def make_strategy() -> PairsTrading:
    """Literature defaults — not tuned to any specific pair or window."""
    return PairsTrading(
        beta_window=60,
        zscore_window=30,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=4.0,
        max_hold=30,
    )


def section(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def load_pair_equity(a: str, b: str, start: str) -> pd.DataFrame:
    return merge_pair(slice_window(fetch_equity(a), start), slice_window(fetch_equity(b), start))


def load_pair_fx(a: str, b: str, start: str) -> pd.DataFrame:
    return merge_pair(slice_window(fetch_fx(a), start), slice_window(fetch_fx(b), start))


def load_pair_coin(a: str, b: str, start: str) -> pd.DataFrame:
    return merge_pair(slice_window(fetch_coin(a), start), slice_window(fetch_coin(b), start))


def report_pair(
    label: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    """Run the full validation suite on one pair and print a table."""
    section(
        f"{label}  |  n={len(bars)}  |  {bars.ts.iloc[0].date()} → {bars.ts.iloc[-1].date()}  |  fees={fees_bps}bp  |  ppy={ppy}"
    )

    # ---- Full-sample baseline ----
    full = pairs_backtest(bars, make_strategy(), fees_bps, ppy)
    print(
        f"\nFull sample: Sharpe={full.sharpe:.2f}  CAGR={full.cagr * 100:.2f}%  "
        f"MaxDD={full.max_dd * 100:.2f}%  TotRet={full.total_return * 100:.2f}%  n_trades={full.n_trades}"
    )

    # ---- 70/30 walk-forward OOS ----
    tr, te = walk_forward_oos(bars, make_strategy, 0.7, fees_bps, ppy)
    print(
        f"\n70/30 walk-forward:\n"
        f"  IS  Sharpe={tr.sharpe:.2f}  CAGR={tr.cagr * 100:.2f}%  MaxDD={tr.max_dd * 100:.2f}%  trades={tr.n_trades}\n"
        f"  OOS Sharpe={te.sharpe:.2f}  CAGR={te.cagr * 100:.2f}%  MaxDD={te.max_dd * 100:.2f}%  trades={te.n_trades}"
    )

    # ---- 5-fold expanding-window walk-forward ----
    print("\nExpanding 5-fold walk-forward:")
    folds = expanding_walk_forward(bars, make_strategy, fees_bps, ppy, n_folds=5)
    print(folds.to_string())

    # ---- Param grid ----
    print("\nParameter robustness (3x3x3 grid):")
    grid = param_grid(bars, fees_bps, ppy)
    print(grid.to_string(index=False))
    center = grid[(grid.beta_window == 60) & (grid.zscore_window == 30) & (grid.entry_z == 2.0)]
    neighbours = grid[
        (grid.beta_window.isin([40, 60, 90]))
        & (grid.zscore_window.isin([20, 30, 45]))
        & (grid.entry_z.isin([1.5, 2.0, 2.5]))
    ]
    rel = (
        (neighbours.sharpe.max() - neighbours.sharpe.min()) / max(abs(center.sharpe.iloc[0]), 1e-9)
        if not center.empty
        else float("nan")
    )
    print(f"\nCentre Sharpe={center.sharpe.iloc[0]:.2f}; (max-min)/center = {rel:.2f}")

    # ---- Regime breakdown ----
    print("\nRegime breakdown:")
    rb = regime_breakdown(bars, make_strategy, fees_bps, ppy)
    print(rb.to_string())

    # ---- Correlation vs. existing strategies (on leg-A series) ----
    leg_a_bars = bars[["ts", "open", "high", "low", "close", "volume"]].copy()
    others = existing_strategy_equity_long_only(leg_a_bars, fees_bps, ppy)
    curves = {"pairs_trading": full.equity, **others}
    corr = correlation_matrix(curves)
    print("\nCorrelation matrix (daily returns vs leg-A directional strategies):")
    print(corr.to_string(float_format=lambda x: f"{x:+.3f}"))

    return {
        "label": label,
        "full": full,
        "oos": te,
        "folds": folds,
        "grid": grid,
        "regime": rb,
        "corr": corr,
    }


def main() -> None:
    results: list[dict[str, object]] = []

    # ---------------- Primary traditional-market pairs ----------------
    # US equity pair: AAPL vs MSFT. 5-bps fees per leg, 252 ppy.
    aapl_msft = load_pair_equity("AAPL", "MSFT", "2019-01-01")
    results.append(report_pair("US-EQUITY  AAPL vs MSFT", aapl_msft, fees_bps=5.0, ppy=252))

    # FX pair: EUR vs GBP. 2-bps fees per leg, 252 ppy.
    eur_gbp = load_pair_fx("EUR", "GBP", "2019-01-01")
    results.append(report_pair("FX  EUR vs GBP", eur_gbp, fees_bps=2.0, ppy=252))

    # ---------------- Secondary traditional-market pairs --------------
    amzn_msft = load_pair_equity("AMZN", "MSFT", "2019-01-01")
    results.append(report_pair("US-EQUITY  AMZN vs MSFT", amzn_msft, fees_bps=5.0, ppy=252))

    goog_meta = load_pair_equity("GOOG", "META", "2019-01-01")
    results.append(report_pair("US-EQUITY  GOOG vs META", goog_meta, fees_bps=5.0, ppy=252))

    aud_nzd = load_pair_fx("AUD", "NZD", "2019-01-01")
    results.append(report_pair("FX  AUD vs NZD", aud_nzd, fees_bps=2.0, ppy=252))

    # ---------------- Crypto appendix (cross-check only) --------------
    btc_eth = load_pair_coin("btc", "eth", "2019-01-01")
    results.append(report_pair("CRYPTO  BTC vs ETH (appendix)", btc_eth, fees_bps=10.0, ppy=365))

    # ---------------- Roll-up table ----------------------------------
    section("ROLL-UP — primary traditional markets first, crypto last")
    summary_rows = []
    for r in results:
        oos: PairsBTOut = r["oos"]  # type: ignore[assignment]
        full: PairsBTOut = r["full"]  # type: ignore[assignment]
        summary_rows.append(
            {
                "pair": r["label"],
                "OOS Sharpe": oos.sharpe,
                "OOS CAGR%": oos.cagr * 100,
                "OOS MaxDD%": oos.max_dd * 100,
                "OOS n_trades": oos.n_trades,
                "Full Sharpe": full.sharpe,
                "Full CAGR%": full.cagr * 100,
                "Full MaxDD%": full.max_dd * 100,
                "Full n_trades": full.n_trades,
            }
        )
    summary = pd.DataFrame(summary_rows)
    print(summary.to_string(index=False, float_format=lambda x: f"{x:.3f}"))


if __name__ == "__main__":
    main()
