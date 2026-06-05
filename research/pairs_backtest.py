"""Backtest harness for ``quant.strategy.pairs.PairsTrade``.

Why a research-side harness (not the repo's VBT / BT engines)?
--------------------------------------------------------------
Both ``VBTEngine`` and ``BTEngine`` consume a *single-asset* bars frame
and a ``Strategy`` that produces ``Signal`` booleans. A pairs trade is
two-asset by construction (position on ``a`` plus a hedge-sized
position on ``b``), so neither engine fits without distorting the cost
model — the two legs incur transaction costs independently, and the
hedge ratio rebalances inside trades.

We therefore implement a close-to-close, dollar-neutral pair backtester
here, using the same metrics helpers (``compute_metrics``) and cost
discipline (per-leg bps on share-count changes) the repository's engines
use.

Conventions
-----------
- Action timing: at the close of bar ``t`` we observe ``close_a[t]``,
  ``close_b[t]`` and decide the state ``pos_a[t]``, ``pos_b[t]``. We
  enter / exit on the next bar's open (approximated by the prior close);
  this is the same ``shift(1)`` discipline applied throughout the repo.
- Sizing: at each bar the gross notional is normalised to 1.0; the
  per-bar return is
      ret[t+1] = (pos_a[t] · (close_a[t+1] - close_a[t])
                  + pos_b[t] · (close_b[t+1] - close_b[t]))
                 / (|pos_a[t] · close_a[t]| + |pos_b[t] · close_b[t]|)
- Costs: ``bps`` per side per leg, applied on share-count changes
  (entries, exits, hedge rebalances).
- Funding / borrow / margin: not modelled. For a vanilla US ETF pair the
  hard-to-borrow cost is essentially zero; for FX cross-pairs the same
  is approximately true. Documented as a limitation.

Outputs
-------
Tables printed to stdout and persisted as parquet under
``research/data/pairs_results/``. The research note
``research/pairs_trade.md`` cross-references the same files.

Run
---
    uv run python research/pairs_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# Project-local imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs import PairsTrade
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.trend_following import TrendFollowing
from research.pairs_data_loader import (
    align_close_pair,
    fetch_coinmetrics,
    fetch_fred_fx,
    fetch_qc_equity,
    slice_window,
)

RESULTS_DIR = Path(__file__).resolve().parent / "data" / "pairs_results"
RESULTS_DIR.mkdir(exist_ok=True, parents=True)

# Cost model per task brief: 5 bps US, 2 bps forex, 10 bps crypto — per side.
COST_BPS = {"equity": 5.0, "fx": 2.0, "crypto": 10.0}


@dataclass(frozen=True)
class PairResult:
    pair: str
    asset_class: str
    strategy: PairsTrade
    daily_returns: pd.Series  # indexed by ts
    equity: pd.Series  # cumulative, base 1.0
    n_trades: int  # round-trips (entries)
    metrics: BacktestResult


def backtest_pair(
    close_a: pd.Series,
    close_b: pd.Series,
    ts_index: pd.DatetimeIndex,
    strategy: PairsTrade,
    asset_class: str,
    pair_name: str,
) -> PairResult:
    """Close-to-close, gross-normalised pairs backtest.

    Implements the formulas in this module's docstring. The ``pos_a`` /
    ``pos_b`` returned by the strategy are shifted by 1 bar so execution
    happens *after* the decision bar's close — i.e. the position decided
    at bar t earns the t→t+1 return, which is the most pessimistic
    interpretation that's still consistent with how a real trader would
    fill on the next open.
    """
    if asset_class not in COST_BPS:
        raise ValueError(f"unknown asset_class {asset_class!r}")
    bps = COST_BPS[asset_class] / 1e4  # fractional per side

    sig = strategy.signals(close_a, close_b)
    a = close_a.reset_index(drop=True).astype(float)
    b = close_b.reset_index(drop=True).astype(float)

    # Shift positions: decision at end of bar t is executed at end of bar t,
    # so the position EARNED by the t→t+1 return is the value at bar t.
    # We compute returns at bar t as (close[t] - close[t-1]) / close[t-1],
    # weighted by pos.shift(1).
    pa = sig.position_a.shift(1).fillna(0.0)
    pb = sig.position_b.shift(1).fillna(0.0)

    # Per-bar P&L in "notional dollars" assuming 1 share of A at decision time
    # (and ``hedge`` shares of B). Then divide by gross-at-decision to express
    # in fractional return-on-gross terms.
    da = a.diff().fillna(0.0)
    db = b.diff().fillna(0.0)
    raw_pnl = pa * da + pb * db

    a_shift = a.shift(1).bfill()
    b_shift = b.shift(1).bfill()
    gross_prev = pa.abs() * a_shift + pb.abs() * b_shift
    # 0 gross → 0 return (flat day). NaN-divide guard.
    daily_ret = (raw_pnl / gross_prev.replace(0.0, np.nan)).fillna(0.0)

    # ---- Transaction costs: bps per side on |Δposition x price|, divided by
    # the gross at the trade bar so it is consistent with the fractional
    # return computed above.
    d_pa = pa.diff().fillna(pa.iloc[0])
    d_pb = pb.diff().fillna(pb.iloc[0])
    trade_dollars = d_pa.abs() * a + d_pb.abs() * b
    # On a flat→entry bar, gross_at_trade = trade_dollars; on rebalance
    # bars the same denominator applies.
    cost_dollars = trade_dollars * bps
    # Express as a fraction of the post-trade gross notional (same denominator
    # we use for returns)
    new_gross = pa.abs() * a + pb.abs() * b
    cost_fraction = cost_dollars / new_gross.replace(0.0, np.nan)
    cost_fraction = cost_fraction.fillna(0.0)

    net_ret = daily_ret - cost_fraction
    net_ret.index = ts_index
    equity = (1.0 + net_ret).cumprod()

    # Trades = number of distinct state transitions to a non-zero state
    # from a zero or opposite-sign state.
    pos = sig.position_a.reset_index(drop=True)
    prev = pos.shift(1, fill_value=0.0)
    n_trades = int(((pos != 0) & ((prev == 0) | (np.sign(pos) != np.sign(prev)))).sum())

    metrics = compute_metrics(equity)
    return PairResult(
        pair=pair_name,
        asset_class=asset_class,
        strategy=strategy,
        daily_returns=net_ret,
        equity=equity,
        n_trades=n_trades,
        metrics=metrics,
    )


# -----------------------------  Walk-forward  -----------------------------


def split_70_30(ts_index: pd.DatetimeIndex) -> tuple[pd.DatetimeIndex, pd.DatetimeIndex]:
    """Time-ordered 70/30 in-sample / out-of-sample split.

    There is no parameter tuning in this research — defaults are
    literature-set — so the 70/30 split is used purely to report OOS
    numbers separately from the full-sample fit.
    """
    cut = int(len(ts_index) * 0.7)
    return ts_index[:cut], ts_index[cut:]


def expanding_walk_forward(
    ts_index: pd.DatetimeIndex, n_folds: int = 5, min_train_frac: float = 0.3
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Return ``n_folds`` (train, test) DatetimeIndex pairs with expanding
    training windows. The test window is the next contiguous chunk after
    the train end. ``min_train_frac`` reserves the leading slice; remaining
    data is divided into ``n_folds`` equal-size test windows.
    """
    n = len(ts_index)
    start = int(n * min_train_frac)
    chunk = (n - start) // n_folds
    folds: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]] = []
    for i in range(n_folds):
        train_end = start + i * chunk
        test_end = min(start + (i + 1) * chunk, n)
        folds.append((ts_index[:train_end], ts_index[train_end:test_end]))
    return folds


def run_fold(
    close_a: pd.Series,
    close_b: pd.Series,
    ts_index: pd.DatetimeIndex,
    strategy_factory: Callable[[], PairsTrade],
    asset_class: str,
    test_idx: pd.DatetimeIndex,
    pair_name: str,
) -> PairResult:
    """Run the strategy on the *full* series so the rolling stats see the
    history, then slice the per-bar net returns down to ``test_idx``."""
    full = backtest_pair(close_a, close_b, ts_index, strategy_factory(), asset_class, pair_name)
    mask = full.daily_returns.index.isin(test_idx)
    rets = full.daily_returns[mask]
    equity = (1.0 + rets).cumprod()
    metrics = compute_metrics(equity)
    return PairResult(
        pair=pair_name,
        asset_class=asset_class,
        strategy=full.strategy,
        daily_returns=rets,
        equity=equity,
        n_trades=full.n_trades,
        metrics=metrics,
    )


# -----------------------------  Regime tagger  ----------------------------

REGIMES: dict[str, tuple[str, str]] = {
    "2000 dot-com bust": ("2000-01-01", "2002-10-09"),
    "2003-2007 bull": ("2002-10-10", "2007-10-08"),
    "2008 GFC": ("2007-10-09", "2009-03-09"),
    "2010-2019 grind": ("2009-03-10", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear / rate shock": ("2022-01-01", "2022-12-31"),
    "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
}


def regime_table(rets: pd.Series) -> pd.DataFrame:
    """Per-regime summary table from a daily-return series."""
    rows = []
    for label, (lo, hi) in REGIMES.items():
        s = pd.Timestamp(lo, tz="UTC")
        e = pd.Timestamp(hi, tz="UTC")
        mask = (rets.index >= s) & (rets.index <= e)
        slice_rets = rets[mask]
        if slice_rets.empty:
            continue
        equity = (1 + slice_rets).cumprod()
        m = compute_metrics(equity)
        rows.append(
            {
                "regime": label,
                "n_bars": len(slice_rets),
                "sharpe": round(m.sharpe, 2),
                "total_return": round(m.total_return * 100.0, 2),
                "max_dd": round(m.max_drawdown * 100.0, 2),
            }
        )
    return pd.DataFrame(rows)


# -----------------------------  Existing-strategy comparators  ------------


def long_only_returns(
    close: pd.Series, ts_index: pd.DatetimeIndex, strat_fn: Callable[[pd.DataFrame], pd.Series]
) -> pd.Series:
    """Apply a single-asset Strategy producing ``position ∈ {0, 1}`` to
    the close series and return the equity-curve daily returns.

    Used to compute the correlation matrix between PairsTrade and the
    existing trend / mean-reversion strategies on the *same asset class*."""
    bars = pd.DataFrame(
        {
            "ts": ts_index,
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)
    pos = strat_fn(bars)
    pos = pos.shift(1).fillna(0.0)
    bar_rets = close.pct_change().fillna(0.0)
    bar_rets.index = ts_index
    rets = pos.values * bar_rets.values
    return pd.Series(rets, index=ts_index)


def sma_position(bars: pd.DataFrame) -> pd.Series:
    """0/1 long-only state from the SmaCrossover signal."""
    sig = SmaCrossover(fast=20, slow=50).signals(bars)
    state = pd.Series(np.nan, index=range(len(bars)), dtype=float)
    state = state.mask(sig.long_entries.values, 1.0)
    state = state.mask(sig.long_exits.values, 0.0)
    return state.ffill().fillna(0.0)


def bb_position(bars: pd.DataFrame) -> pd.Series:
    """0/1 long-only state from the BBReversion strategy."""
    sig = BBReversion(bb_window=20, trend_window=200, max_hold=10).signals(bars)
    state = pd.Series(np.nan, index=range(len(bars)), dtype=float)
    state = state.mask(sig.long_entries.values, 1.0)
    state = state.mask(sig.long_exits.values, 0.0)
    return state.ffill().fillna(0.0)


def trend_position(bars: pd.DataFrame) -> pd.Series:
    """0/1 long-only state from the TrendFollowing strategy (Donchian)."""
    panel = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    weights = TrendFollowing(entry_lookback=20, exit_lookback=10).target_weights(panel)
    return pd.Series(weights["X"].values, index=range(len(bars)))


def buy_hold_position(bars: pd.DataFrame) -> pd.Series:
    return pd.Series(1.0, index=range(len(bars)))


# -----------------------------  Top-level orchestration  ------------------


def make_pair_panel(
    df_a: pd.DataFrame, df_b: pd.DataFrame, start: str | None = None
) -> tuple[pd.Series, pd.Series, pd.DatetimeIndex]:
    if start is not None:
        df_a = slice_window(df_a, start)
        df_b = slice_window(df_b, start)
    return align_close_pair(df_a, df_b)


def headline_table_for_pair(
    close_a: pd.Series,
    close_b: pd.Series,
    ts_index: pd.DatetimeIndex,
    asset_class: str,
    pair_name: str,
    *,
    factory: Callable[[], PairsTrade] = PairsTrade,
) -> dict[str, object]:
    """Return one row of the headline accept-criteria table."""
    full = backtest_pair(close_a, close_b, ts_index, factory(), asset_class, pair_name)
    _train_idx, test_idx = split_70_30(ts_index)
    oos = run_fold(close_a, close_b, ts_index, factory, asset_class, test_idx, pair_name)
    return {
        "pair": pair_name,
        "class": asset_class,
        "bars": len(ts_index),
        "trades": full.n_trades,
        "full_sharpe": round(full.metrics.sharpe, 2),
        "full_cagr": round(full.metrics.cagr * 100.0, 2),
        "full_maxdd": round(full.metrics.max_drawdown * 100.0, 2),
        "oos_sharpe": round(oos.metrics.sharpe, 2),
        "oos_cagr": round(oos.metrics.cagr * 100.0, 2),
        "oos_maxdd": round(oos.metrics.max_drawdown * 100.0, 2),
    }


def walk_forward_table(
    close_a: pd.Series,
    close_b: pd.Series,
    ts_index: pd.DatetimeIndex,
    asset_class: str,
    pair_name: str,
    *,
    factory: Callable[[], PairsTrade] = PairsTrade,
    n_folds: int = 5,
) -> pd.DataFrame:
    rows = []
    folds = expanding_walk_forward(ts_index, n_folds=n_folds)
    for i, (_train, test_idx) in enumerate(folds, 1):
        if len(test_idx) < 30:
            continue
        r = run_fold(close_a, close_b, ts_index, factory, asset_class, test_idx, pair_name)
        rows.append(
            {
                "fold": i,
                "test_start": str(test_idx.min().date()),
                "test_end": str(test_idx.max().date()),
                "n_bars": len(test_idx),
                "sharpe": round(r.metrics.sharpe, 2),
                "total_return": round(r.metrics.total_return * 100.0, 2),
                "max_dd": round(r.metrics.max_drawdown * 100.0, 2),
            }
        )
    return pd.DataFrame(rows)


def param_grid_table(
    close_a: pd.Series,
    close_b: pd.Series,
    ts_index: pd.DatetimeIndex,
    asset_class: str,
    pair_name: str,
    hedge_lookbacks: tuple[int, ...] = (30, 60, 90, 120),
    z_lookbacks: tuple[int, ...] = (20, 30, 45, 60),
) -> pd.DataFrame:
    """Full-sample Sharpe over a (hedge_lookback, z_lookback) grid."""
    rows = []
    for h in hedge_lookbacks:
        for z in z_lookbacks:
            strat = PairsTrade(hedge_lookback=h, z_lookback=z)
            r = backtest_pair(close_a, close_b, ts_index, strat, asset_class, pair_name)
            rows.append({"hedge": h, "z": z, "sharpe": round(r.metrics.sharpe, 2)})
    df = pd.DataFrame(rows).pivot(index="hedge", columns="z", values="sharpe")
    return df


def correlation_with_existing(
    pair_returns: pd.Series, close_a: pd.Series, ts_index: pd.DatetimeIndex
) -> pd.DataFrame:
    """Daily-return correlation matrix between the pair-trade equity
    and the existing strategies *evaluated on the first leg of the pair*.

    This is the diversification check (criterion 2). We expect very low
    correlation because the pair-trade P&L is driven by the spread, not
    the level of A or B."""
    sma = long_only_returns(close_a, ts_index, sma_position)
    bb = long_only_returns(close_a, ts_index, bb_position)
    trend = long_only_returns(close_a, ts_index, trend_position)
    bh = long_only_returns(close_a, ts_index, buy_hold_position)
    df = pd.DataFrame(
        {
            "PairsTrade": pair_returns,
            "SmaCrossover": sma,
            "BBReversion": bb,
            "Donchian": trend,
            "BuyHold_a": bh,
        }
    ).dropna()
    return df.corr().round(3)


# -----------------------------  Main  -------------------------------------


def main() -> None:
    pd.set_option("display.width", 120)
    pd.set_option("display.max_columns", 12)

    print("Loading data...")
    spy = fetch_qc_equity("SPY")
    qqq = fetch_qc_equity("QQQ")
    iwm = fetch_qc_equity("IWM")
    eur = fetch_fred_fx("Euro")
    gbp = fetch_fred_fx("United Kingdom")
    chf = fetch_fred_fx("Switzerland")
    btc = fetch_coinmetrics("btc")
    eth = fetch_coinmetrics("eth")

    pairs = {
        "SPY-IWM": ("equity", *make_pair_panel(spy, iwm)),
        "SPY-QQQ": ("equity", *make_pair_panel(spy, qqq)),
        "QQQ-IWM": ("equity", *make_pair_panel(qqq, iwm)),
        "EUR-GBP": ("fx", *make_pair_panel(eur, gbp, start="2019-01-01")),
        "EUR-CHF": ("fx", *make_pair_panel(eur, chf, start="2019-01-01")),
        "BTC-ETH": ("crypto", *make_pair_panel(btc, eth, start="2019-01-01")),
    }

    print("\n" + "=" * 78)
    print("HEADLINE (full-sample + OOS 70/30) — defaults: hedge=60, z=30, e/x/s=2/0.5/4")
    print("=" * 78)
    rows = []
    for name, (cls, a, b, ts) in pairs.items():
        rows.append(headline_table_for_pair(a, b, ts, cls, name))
    headline = pd.DataFrame(rows)
    print(headline.to_string(index=False))
    headline.to_parquet(RESULTS_DIR / "headline.parquet")

    print("\n" + "=" * 78)
    print("WALK-FORWARD (5 expanding-train folds, no parameter tuning)")
    print("=" * 78)
    wf_panels = {}
    for name, (cls, a, b, ts) in pairs.items():
        df = walk_forward_table(a, b, ts, cls, name)
        wf_panels[name] = df
        print(f"\n{name} ({cls}):")
        print(df.to_string(index=False))
    pd.concat({k: v for k, v in wf_panels.items()}, names=["pair"]).to_parquet(
        RESULTS_DIR / "walk_forward.parquet"
    )

    print("\n" + "=" * 78)
    print("PARAMETER GRID (full-sample Sharpe over hedge_lookback x z_lookback)")
    print("=" * 78)
    grids = {}
    for name, (cls, a, b, ts) in pairs.items():
        grid = param_grid_table(a, b, ts, cls, name)
        grids[name] = grid
        print(f"\n{name} ({cls}):  default at hedge=60 z=30")
        print(grid.to_string())
    pd.concat({k: v for k, v in grids.items()}, names=["pair"]).to_parquet(
        RESULTS_DIR / "param_grid.parquet"
    )

    print("\n" + "=" * 78)
    print("REGIME BREAKDOWN (default params, full sample)")
    print("=" * 78)
    regime_panels = {}
    for name, (cls, a, b, ts) in pairs.items():
        r = backtest_pair(a, b, ts, PairsTrade(), cls, name)
        rt = regime_table(r.daily_returns)
        regime_panels[name] = rt
        print(f"\n{name} ({cls}):")
        print(rt.to_string(index=False))
    pd.concat({k: v for k, v in regime_panels.items()}, names=["pair"]).to_parquet(
        RESULTS_DIR / "regimes.parquet"
    )

    print("\n" + "=" * 78)
    print("CORRELATION MATRIX (PairsTrade vs existing single-asset strategies on leg A)")
    print("=" * 78)
    corr_panels = {}
    for name, (cls, a, b, ts) in pairs.items():
        if cls == "crypto":  # robustness only
            continue
        r = backtest_pair(a, b, ts, PairsTrade(), cls, name)
        corr = correlation_with_existing(r.daily_returns, a, ts)
        corr_panels[name] = corr
        print(f"\n{name} ({cls}):")
        print(corr.to_string())
    pd.concat({k: v for k, v in corr_panels.items()}, names=["pair"]).to_parquet(
        RESULTS_DIR / "correlations.parquet"
    )

    print("\nDone. Results parquets under research/data/pairs_results/.")


if __name__ == "__main__":
    main()
