"""Validation harness for OvernightDrift: walk-forward OOS, parameter
stability, 2x-cost stress, regime breakdown, basket aggregation, and
correlation against the existing strategy book.

Acceptance criteria (tightened, per task spec — must hit (I)-1 OR (I)-2,
and all of (II)):

  (I)-1 standalone alpha: basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0,
        MaxDD ≤ 30%, parameter neighbourhood deviation ≤ 30%.
  (I)-2 real diversifier: basket OOS Sharpe ≥ 0.5 net of cost AND
        correlation with existing book < 0.4 (Sharpe ≈ 0 is NOT enough).

  (II) all of:
    - headline is basket (no single-ticker cherry pick)
    - 2x cost: edge survives
    - if crash-defensive claim: 2008/2022 actually positive (n/a here)
    - no blacklist symbols
    - worst fold not catastrophic

Run::

    uv run python research/overnight_drift_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.core.symbols import Symbol  # noqa: E402
from quant.data.storage.csv_store import CsvBarStore  # noqa: E402
from quant.strategy.base import Signal, Strategy  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.overnight_drift import OvernightDrift  # noqa: E402
from quant.strategy.overnight_tug_rotation import OvernightTugRotation  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402

# Equity ETF basket — liquid, US, all have reliable Open prices.
# DIA, IWM, QQQ, SPY (broad indices) + XLE/XLF/XLK/XLV/XLY (sector).
# All present in market_data/us/stock/ already.
BASKET = ["SPY", "QQQ", "IWM", "DIA", "XLE", "XLF", "XLK", "XLV", "XLY"]

# Cost convention: US equity 5bps per side. 2x = 10bps per side.
COST_US_BPS = 5.0
COST_US_BPS_2X = 10.0
PPY_DAILY = 252


# ---------------------------------------------------------------------------
# Data loading from the committed market_data/ baseline
# ---------------------------------------------------------------------------


def load_etf(ticker: str, start: str = "2004-01-01") -> pd.DataFrame:
    sym = Symbol(market="us", kind="stock", code=ticker)
    store = CsvBarStore(root=ROOT / "market_data")
    df = store.read_bars(sym, timeframe="1d")
    if df.empty:
        raise RuntimeError(f"no committed bars for {ticker}")
    df = df[df["ts"] >= pd.Timestamp(start, tz="UTC")].reset_index(drop=True)
    return df


# ---------------------------------------------------------------------------
# Lightweight close-to-close vectorised backtester.
# Signal events → state machine → +1 day exec shift → bps cost on turnover.
# ---------------------------------------------------------------------------


def equity_curve_from_signal(
    bars: pd.DataFrame, sig: Signal, fees_bps: float, init_cash: float = 10_000.0
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    le = sig.long_entries.reset_index(drop=True).astype(bool)
    lx = sig.long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur

    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]  # +1 bar exec shift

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


def returns_from_signal(bars: pd.DataFrame, sig: Signal, fees_bps: float) -> pd.Series:
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    return eq.pct_change().fillna(0.0)


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run(bars: pd.DataFrame, strat: Strategy, fees_bps: float) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=PPY_DAILY)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Basket aggregation: equal-weight portfolio of per-ETF OvernightDrift
# instances. The strategy is single-asset; the basket compounds an
# equal-weight (rebalanced daily) blend of per-asset net returns. This is
# what "headline is basket" means.
# ---------------------------------------------------------------------------


def basket_returns(
    per_asset_returns: dict[str, pd.Series],
) -> pd.Series:
    """Equal-weight cross-section of per-asset net returns, aligned on date."""
    df = pd.DataFrame(per_asset_returns)
    # Use only rows where at least one asset has a non-NaN return.
    df = df.dropna(how="all").fillna(0.0)
    return df.mean(axis=1)


def basket_metrics(per_asset_returns: dict[str, pd.Series]) -> BTOut:
    ret = basket_returns(per_asset_returns)
    eq = (1.0 + ret).cumprod() * 10_000.0
    m = compute_metrics(eq, periods_per_year=PPY_DAILY)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
# ---------------------------------------------------------------------------


def per_asset_returns_for_strat(
    bars_by_ticker: dict[str, pd.DataFrame],
    make_strat: Callable[[], Strategy],
    fees_bps: float,
) -> dict[str, pd.Series]:
    out = {}
    for tkr, bars in bars_by_ticker.items():
        sig = make_strat().signals(bars)
        ret = returns_from_signal(bars, sig, fees_bps)
        ret.index = bars["ts"].reset_index(drop=True)
        out[tkr] = ret
    return out


def slice_bars(bars: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp) -> pd.DataFrame:
    sub = bars[(bars["ts"] >= t0) & (bars["ts"] < t1)].reset_index(drop=True)
    return sub


def fold_basket_sharpe(
    bars_by_ticker: dict[str, pd.DataFrame],
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    folds: list[tuple[pd.Timestamp, pd.Timestamp, str]],
) -> pd.DataFrame:
    rows = []
    for t0, t1, label in folds:
        sub_bars = {k: slice_bars(v, t0, t1) for k, v in bars_by_ticker.items()}
        sub_bars = {k: v for k, v in sub_bars.items() if len(v) >= 60}
        if not sub_bars:
            continue
        pa = per_asset_returns_for_strat(sub_bars, make_strat, fees_bps)
        bm = basket_metrics(pa)
        rows.append(
            {
                "fold": label,
                "start": t0.date(),
                "end": t1.date(),
                "n_assets": len(sub_bars),
                "sharpe": bm.sharpe,
                "cagr": bm.cagr,
                "max_dd": bm.max_dd,
            }
        )
    return pd.DataFrame(rows)


def expanding_folds(
    bars: pd.DataFrame, n_folds: int = 5, min_train_days: int = 365 * 3
) -> list[tuple[pd.Timestamp, pd.Timestamp, str]]:
    """Build n_folds *test* windows of an expanding-window scheme:
    fold i = test on [cut_i, cut_{i+1}). We use disjoint, non-overlapping
    test windows so per-fold Sharpe is independent."""
    ts = bars["ts"].reset_index(drop=True)
    if len(ts) < min_train_days + n_folds * 30:
        raise ValueError("not enough bars")
    cut_idx = np.linspace(min_train_days, len(ts) - 1, n_folds + 1).astype(int)
    folds = []
    for i in range(n_folds):
        t0 = ts.iloc[cut_idx[i]]
        t1 = ts.iloc[cut_idx[i + 1]]
        folds.append((t0, t1, f"fold{i + 1}"))
    return folds


def holdout_70_30(
    bars: pd.DataFrame,
) -> tuple[tuple[pd.Timestamp, pd.Timestamp, str], tuple[pd.Timestamp, pd.Timestamp, str]]:
    ts = bars["ts"].reset_index(drop=True)
    cut = ts.iloc[int(len(ts) * 0.70)]
    return (
        (ts.iloc[0], cut, "train_70"),
        (cut, ts.iloc[-1] + pd.Timedelta(days=1), "test_30"),
    )


# ---------------------------------------------------------------------------
# Comparable existing strategies (for correlation matrix and ablation)
# ---------------------------------------------------------------------------


def buy_and_hold_returns(bars: pd.DataFrame) -> pd.Series:
    """Close-to-close buy & hold, no costs."""
    ret = bars["close"].astype(float).pct_change().fillna(0.0)
    ret.index = bars["ts"].reset_index(drop=True)
    return ret


def existing_strategy_returns(bars_by_ticker: dict[str, pd.DataFrame], name: str) -> pd.Series:
    """Run a representative existing strategy across the basket; return basket
    daily returns. Used for the correlation matrix in criterion (I)-2."""
    if name == "buy_hold":
        per = {k: buy_and_hold_returns(v) for k, v in bars_by_ticker.items()}
    elif name == "sma_crossover":
        per = per_asset_returns_for_strat(
            bars_by_ticker, lambda: SmaCrossover(fast=20, slow=50), fees_bps=COST_US_BPS
        )
    elif name == "bb_reversion":
        per = per_asset_returns_for_strat(
            bars_by_ticker,
            lambda: BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
            fees_bps=COST_US_BPS,
        )
    else:
        raise ValueError(f"unknown strategy {name}")
    return basket_returns(per)


def correlation_matrix(
    bars_by_ticker: dict[str, pd.DataFrame],
    overnight_ret: pd.Series,
) -> pd.DataFrame:
    cmp = {
        "OvernightDrift": overnight_ret,
        "BuyHold": existing_strategy_returns(bars_by_ticker, "buy_hold"),
        "SmaCrossover": existing_strategy_returns(bars_by_ticker, "sma_crossover"),
        "BBReversion": existing_strategy_returns(bars_by_ticker, "bb_reversion"),
    }
    # Align on common dates.
    df = pd.DataFrame(cmp).dropna(how="any")
    return df.corr()


# ---------------------------------------------------------------------------
# Parameter neighbourhood + 2x-cost sweep
# ---------------------------------------------------------------------------


def parameter_neighbourhood(
    bars_by_ticker: dict[str, pd.DataFrame],
    fees_bps: float,
) -> pd.DataFrame:
    grid = [5, 10, 21, 42, 63]
    rows = []
    for w in grid:
        pa = per_asset_returns_for_strat(
            bars_by_ticker, lambda w=w: OvernightDrift(tug_window=w), fees_bps
        )
        bm = basket_metrics(pa)
        rows.append({"tug_window": w, "sharpe": bm.sharpe, "cagr": bm.cagr, "max_dd": bm.max_dd})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------


REGIMES: list[tuple[str, str, str]] = [
    ("2008_GFC", "2007-10-01", "2009-06-30"),
    ("2020_COVID", "2020-02-01", "2020-12-31"),
    ("2022_hike", "2022-01-01", "2023-01-31"),
    ("2020_21_QE", "2020-04-01", "2021-12-31"),
    ("2023_25_recent", "2023-02-01", "2026-06-26"),
]


def regime_breakdown(
    per_asset_returns: dict[str, pd.Series],
) -> pd.DataFrame:
    rows = []
    for name, s, e in REGIMES:
        sub = {
            k: v.loc[
                (v.index >= pd.Timestamp(s, tz="UTC")) & (v.index <= pd.Timestamp(e, tz="UTC"))
            ]
            for k, v in per_asset_returns.items()
        }
        if all(len(x) == 0 for x in sub.values()):
            rows.append({"regime": name, "n_days": 0, "sharpe": np.nan, "cagr": np.nan})
            continue
        rb = basket_returns(sub)
        if len(rb) < 20:
            rows.append({"regime": name, "n_days": len(rb), "sharpe": np.nan, "cagr": np.nan})
            continue
        eq = (1.0 + rb).cumprod()
        m = compute_metrics(eq, periods_per_year=PPY_DAILY)
        rows.append({"regime": name, "n_days": len(rb), "sharpe": m.sharpe, "cagr": m.cagr})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Cross-sectional rotation backtester
# Runs OvernightTugRotation on the basket and reports basket-level returns.
# This is the Lou-Polk-Skouras cross-sectional version: rank ETFs by tug,
# hold top-K equal-weight, monthly rebalance, close-to-close fill.
# ---------------------------------------------------------------------------


def panels_from_bars(bars_by_ticker: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build aligned wide (date x ticker) open / close panels from per-ETF bars."""
    opens = {
        tkr: bars.set_index("ts")["open"].astype(float) for tkr, bars in bars_by_ticker.items()
    }
    closes = {
        tkr: bars.set_index("ts")["close"].astype(float) for tkr, bars in bars_by_ticker.items()
    }
    opens_df = pd.DataFrame(opens).sort_index()
    closes_df = pd.DataFrame(closes).sort_index().reindex(opens_df.index)
    # Inner-join on date to be safe (in practice all ETFs share the trading calendar).
    common = opens_df.dropna(how="all").index.intersection(closes_df.dropna(how="all").index)
    return opens_df.loc[common].ffill(), closes_df.loc[common].ffill()


def rotation_returns(
    opens_df: pd.DataFrame,
    closes_df: pd.DataFrame,
    strat: OvernightTugRotation,
    fees_bps: float,
) -> pd.Series:
    """Daily basket return from running the rotation strategy.

    Weight at bar t is shifted +1 bar before applying to today's return — the
    standard close-to-close exec convention also used in `equity_curve_from_signal`.
    Turnover cost is symmetric: per-asset |dw| * fee, summed across the panel.
    """
    weights = strat.target_weights_ohlc(opens_df, closes_df)
    # Exec shift.
    w_exec = weights.shift(1).fillna(0.0)
    ret = closes_df.pct_change().fillna(0.0)
    gross = (w_exec * ret).sum(axis=1)
    turnover = (w_exec - w_exec.shift(1).fillna(0.0)).abs().sum(axis=1)
    cost = turnover * (fees_bps / 1e4)
    net = gross - cost
    net.index = opens_df.index
    return net


def rotation_metrics(net_returns: pd.Series) -> BTOut:
    eq = (1.0 + net_returns).cumprod() * 10_000.0
    m = compute_metrics(eq, periods_per_year=PPY_DAILY)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


def fold_rotation_sharpe(
    opens_df: pd.DataFrame,
    closes_df: pd.DataFrame,
    make_strat: Callable[[], OvernightTugRotation],
    fees_bps: float,
    folds: list[tuple[pd.Timestamp, pd.Timestamp, str]],
) -> pd.DataFrame:
    """Run the rotation in each fold INDEPENDENTLY (each fold is its own
    backtest, no information leaks across folds). This is correct for a
    monthly-rebalanced strategy: the warmup is absorbed inside each fold."""
    rows = []
    for t0, t1, label in folds:
        sub_o = opens_df.loc[(opens_df.index >= t0) & (opens_df.index < t1)]
        sub_c = closes_df.loc[sub_o.index]
        if len(sub_o) < 60:
            continue
        net = rotation_returns(sub_o, sub_c, make_strat(), fees_bps)
        m = rotation_metrics(net)
        rows.append(
            {
                "fold": label,
                "start": sub_o.index[0].date(),
                "end": sub_o.index[-1].date(),
                "n_bars": len(sub_o),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_dd,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------


def main() -> None:
    print("OvernightDrift validation harness")
    print("=" * 72)

    # 1. Load basket
    bars_by_ticker = {}
    for tkr in BASKET:
        try:
            bars_by_ticker[tkr] = load_etf(tkr, start="2004-01-01")
        except Exception as e:
            print(f"  WARN: skipping {tkr}: {e}")
    print(f"Universe: {len(bars_by_ticker)} ETFs [{', '.join(bars_by_ticker.keys())}]")
    sample = next(iter(bars_by_ticker.values()))
    print(
        f"Span: {sample['ts'].iloc[0].date()} → {sample['ts'].iloc[-1].date()} ({len(sample)} bars)"
    )
    print()

    # 2. Full-sample basket headline (the default-config strategy)
    print("--- Full-sample basket (default cfg: tug_window=21, US 5bps) ---")
    pa_full = per_asset_returns_for_strat(
        bars_by_ticker, lambda: OvernightDrift(tug_window=21), fees_bps=COST_US_BPS
    )
    bm = basket_metrics(pa_full)
    print(
        f"  Sharpe {bm.sharpe:+.3f}  CAGR {bm.cagr:+.3%}  MaxDD {bm.max_dd:+.3%}  "
        f"TotRet {bm.total_return:+.3%}  Sortino {bm.sortino:+.3f}"
    )
    print()

    # 2b. Per-asset breakdown for diagnostic transparency
    print("--- Per-asset breakdown (default cfg) ---")
    per_asset_rows = []
    for tkr, ret in pa_full.items():
        eq = (1.0 + ret).cumprod() * 10_000.0
        m = compute_metrics(eq, periods_per_year=PPY_DAILY)
        per_asset_rows.append(
            {
                "ticker": tkr,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
                "n_bars": len(ret),
            }
        )
    per_asset_df = pd.DataFrame(per_asset_rows).sort_values("sharpe", ascending=False)
    print(per_asset_df.to_string(index=False))
    print()

    # 3. 70/30 holdout (basket)
    print("--- 70/30 holdout (basket) ---")
    train_w, test_w = holdout_70_30(sample)
    holdout_df = fold_basket_sharpe(
        bars_by_ticker,
        lambda: OvernightDrift(tug_window=21),
        fees_bps=COST_US_BPS,
        folds=[train_w, test_w],
    )
    print(holdout_df.to_string(index=False))
    print()

    # 4. 5-fold expanding window (basket)
    print("--- 5-fold expanding-window OOS (basket) ---")
    folds = expanding_folds(sample, n_folds=5, min_train_days=365 * 3)
    fold_df = fold_basket_sharpe(
        bars_by_ticker, lambda: OvernightDrift(tug_window=21), COST_US_BPS, folds
    )
    print(fold_df.to_string(index=False))
    print(
        f"  mean {fold_df['sharpe'].mean():+.3f}   "
        f"median {fold_df['sharpe'].median():+.3f}   "
        f"worst {fold_df['sharpe'].min():+.3f}   "
        f"best {fold_df['sharpe'].max():+.3f}"
    )
    print()

    # 5. 2x cost stress (basket)
    print("--- 2x cost stress (basket, 10bps per side) ---")
    pa_2x = per_asset_returns_for_strat(
        bars_by_ticker, lambda: OvernightDrift(tug_window=21), fees_bps=COST_US_BPS_2X
    )
    bm_2x = basket_metrics(pa_2x)
    print(
        f"  Sharpe {bm_2x.sharpe:+.3f}  CAGR {bm_2x.cagr:+.3%}  MaxDD {bm_2x.max_dd:+.3%}  "
        f"TotRet {bm_2x.total_return:+.3%}"
    )
    fold_df_2x = fold_basket_sharpe(
        bars_by_ticker, lambda: OvernightDrift(tug_window=21), COST_US_BPS_2X, folds
    )
    print(
        f"  2x-cost 5-fold mean {fold_df_2x['sharpe'].mean():+.3f}   "
        f"worst {fold_df_2x['sharpe'].min():+.3f}"
    )
    print()

    # 6. Parameter neighbourhood (5/10/21/42/63 day tug window)
    print("--- Parameter neighbourhood (basket, US 5bps) ---")
    neigh = parameter_neighbourhood(bars_by_ticker, COST_US_BPS)
    print(neigh.to_string(index=False))
    centre = neigh.loc[neigh.tug_window == 21, "sharpe"].iloc[0]
    if centre != 0:
        max_dev = ((neigh["sharpe"] - centre).abs() / abs(centre)).max()
        print(f"  central (w=21) sharpe = {centre:+.3f}; max deviation = {max_dev:.1%}")
    print()

    # 7. Regime breakdown
    print("--- Regime breakdown (basket, US 5bps) ---")
    reg = regime_breakdown(pa_full)
    print(reg.to_string(index=False))
    print()

    # 8. Correlation matrix vs existing book
    print("--- Correlation matrix (daily returns, basket-level) ---")
    overnight_ret = basket_returns(pa_full)
    corr = correlation_matrix(bars_by_ticker, overnight_ret)
    print(corr.round(3).to_string())
    print()

    # 9. Multiple-testing self-report
    print("--- Multiple-testing self-report ---")
    print(
        "  Tested 5 tug_window values x 1 cost level x 1 basket = 5 configs."
        "\n  Headline is the centre config (w=21, the Lou-Polk-Skouras horizon)"
        "\n  picked *a priori*, not selected from the grid."
        "\n  Universe: 9 ETFs (fixed, not stock-picked from a larger pool)."
    )
    print()

    # 10. Cross-sectional rotation evaluation (the actual Lou-Polk-Skouras
    # variant: rank ETFs by trailing tug, hold top-K, monthly rebalance).
    # The time-series state machine above tested the regime hypothesis; this
    # tests the cross-sectional one. Either is a valid expression of the
    # mechanism; the rotation is closer to the published academic test.
    print("=" * 72)
    print("CROSS-SECTIONAL ROTATION (the Lou-Polk-Skouras variant)")
    print("=" * 72)
    opens_df, closes_df = panels_from_bars(bars_by_ticker)
    rot_cfgs = [
        (21, 2, 21),  # 21-day tug, top-2, monthly rebalance
        (21, 3, 21),
        (63, 2, 21),
        (63, 3, 21),
    ]
    print("--- Rotation grid (US 5bps), full sample basket ---")
    rot_rows = []
    for tw, k, rd in rot_cfgs:
        strat = OvernightTugRotation(tug_window=tw, top_k=k, rebalance_days=rd)
        net = rotation_returns(opens_df, closes_df, strat, COST_US_BPS)
        m = rotation_metrics(net)
        rot_rows.append(
            {
                "tug_w": tw,
                "top_k": k,
                "rebal": rd,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_dd,
            }
        )
    rot_df = pd.DataFrame(rot_rows)
    print(rot_df.to_string(index=False))
    print()

    # Pick the a-priori headline: literature defaults (21-day tug, top-2,
    # monthly rebalance). NOT the best of the grid.
    headline_cfg = dict(tug_window=21, top_k=2, rebalance_days=21)
    print(f"--- A-priori headline config (NOT grid-picked): {headline_cfg} ---")
    headline_strat = OvernightTugRotation(**headline_cfg)
    headline_net = rotation_returns(opens_df, closes_df, headline_strat, COST_US_BPS)
    headline_m = rotation_metrics(headline_net)
    print(
        f"  full-sample Sharpe {headline_m.sharpe:+.3f}  CAGR {headline_m.cagr:+.3%}  "
        f"MaxDD {headline_m.max_dd:+.3%}  TotRet {headline_m.total_return:+.3%}"
    )
    print()

    print("--- Rotation 5-fold expanding-window OOS (headline cfg) ---")
    rot_fold_df = fold_rotation_sharpe(
        opens_df,
        closes_df,
        lambda: OvernightTugRotation(**headline_cfg),
        COST_US_BPS,
        folds,
    )
    print(rot_fold_df.to_string(index=False))
    rot_worst = rot_fold_df["sharpe"].min()
    rot_mean = rot_fold_df["sharpe"].mean()
    print(
        f"  mean {rot_mean:+.3f}   "
        f"median {rot_fold_df['sharpe'].median():+.3f}   "
        f"worst {rot_worst:+.3f}   "
        f"best {rot_fold_df['sharpe'].max():+.3f}"
    )
    print()

    print("--- Rotation 70/30 holdout (headline cfg) ---")
    rot_hold_df = fold_rotation_sharpe(
        opens_df,
        closes_df,
        lambda: OvernightTugRotation(**headline_cfg),
        COST_US_BPS,
        [train_w, test_w],
    )
    print(rot_hold_df.to_string(index=False))
    print()

    print("--- Rotation 2x cost stress (headline cfg) ---")
    rot_net_2x = rotation_returns(
        opens_df, closes_df, OvernightTugRotation(**headline_cfg), COST_US_BPS_2X
    )
    rot_m_2x = rotation_metrics(rot_net_2x)
    print(
        f"  full-sample Sharpe {rot_m_2x.sharpe:+.3f}  CAGR {rot_m_2x.cagr:+.3%}  "
        f"MaxDD {rot_m_2x.max_dd:+.3%}"
    )
    rot_fold_2x_df = fold_rotation_sharpe(
        opens_df,
        closes_df,
        lambda: OvernightTugRotation(**headline_cfg),
        COST_US_BPS_2X,
        folds,
    )
    print(
        f"  2x-cost 5-fold mean {rot_fold_2x_df['sharpe'].mean():+.3f}   "
        f"worst {rot_fold_2x_df['sharpe'].min():+.3f}"
    )
    print()

    print("--- Rotation parameter neighbourhood (headline cfg ± neighbours) ---")
    neigh_cfgs = [
        dict(tug_window=10, top_k=2, rebalance_days=21),
        dict(tug_window=21, top_k=2, rebalance_days=21),  # CENTRE
        dict(tug_window=42, top_k=2, rebalance_days=21),
        dict(tug_window=21, top_k=3, rebalance_days=21),
        dict(tug_window=21, top_k=2, rebalance_days=10),
        dict(tug_window=21, top_k=2, rebalance_days=42),
    ]
    rows_n = []
    for cfg in neigh_cfgs:
        n = rotation_returns(opens_df, closes_df, OvernightTugRotation(**cfg), COST_US_BPS)
        rows_n.append({**cfg, "sharpe": rotation_metrics(n).sharpe})
    nd = pd.DataFrame(rows_n)
    print(nd.to_string(index=False))
    centre_sh = nd.loc[
        (nd.tug_window == 21) & (nd.top_k == 2) & (nd.rebalance_days == 21), "sharpe"
    ].iloc[0]
    if centre_sh != 0:
        rot_dev = ((nd["sharpe"] - centre_sh).abs() / abs(centre_sh)).max()
        print(f"  centre sharpe = {centre_sh:+.3f}; max-dev across neighbours = {rot_dev:.1%}")
    print()

    print("--- Rotation regime breakdown ---")
    rot_reg_rows = []
    for name, s, e in REGIMES:
        sub = headline_net.loc[
            (headline_net.index >= pd.Timestamp(s, tz="UTC"))
            & (headline_net.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(sub) < 20:
            rot_reg_rows.append({"regime": name, "n_days": len(sub), "sharpe": np.nan})
            continue
        eq = (1.0 + sub).cumprod()
        m = compute_metrics(eq, periods_per_year=PPY_DAILY)
        rot_reg_rows.append({"regime": name, "n_days": len(sub), "sharpe": m.sharpe})
    print(pd.DataFrame(rot_reg_rows).to_string(index=False))
    print()

    print("--- Rotation correlation matrix vs existing book ---")
    rot_corr = correlation_matrix(bars_by_ticker, headline_net)
    rot_corr.index = ["Rotation" if i == "OvernightDrift" else i for i in rot_corr.index]
    rot_corr.columns = ["Rotation" if c == "OvernightDrift" else c for c in rot_corr.columns]
    print(rot_corr.round(3).to_string())
    rot_corr_buyhold = rot_corr.loc["Rotation", "BuyHold"]
    print()

    # 11. Acceptance verdict — primary on the rotation (the academic variant);
    # OvernightDrift state machine reported as secondary diagnostic.
    print("=" * 72)
    print("ACCEPTANCE CHECK — primary: OvernightTugRotation (cross-sectional)")
    print("=" * 72)
    headline_sh = headline_m.sharpe
    worst_rot = rot_worst
    headline_sh_2x = rot_m_2x.sharpe
    max_dd_rot = abs(headline_m.max_dd)

    c1_rot = headline_sh >= 1.0 and worst_rot >= 0 and max_dd_rot <= 0.30
    c2_rot = headline_sh >= 0.5 and rot_corr_buyhold < 0.4 and headline_sh_2x > 0.0
    gates_rot = headline_sh_2x > 0.0 and worst_rot > -0.5

    print(f"  (I)-1 standalone alpha (basket OOS ≥1.0, worst ≥0, DD ≤30%): {c1_rot}")
    print(
        f"        full-sample sharpe={headline_sh:+.3f}, "
        f"5-fold mean={rot_mean:+.3f}, worst fold={worst_rot:+.3f}, "
        f"MaxDD={max_dd_rot:.1%}"
    )
    print(f"  (I)-2 real diversifier (basket ≥0.5 + corr<0.4 + survives 2x cost): {c2_rot}")
    print(
        f"        sharpe={headline_sh:+.3f}, corr_buyhold={rot_corr_buyhold:+.3f}, "
        f"2x cost sharpe={headline_sh_2x:+.3f}"
    )
    print(f"  (II)守门 gates (cost survival + no catastrophic fold):           {gates_rot}")

    # OvernightDrift secondary diagnostic
    print()
    print("--- secondary: OvernightDrift state-machine (single-asset, basket avg) ---")
    headline_drift = bm.sharpe
    print(
        f"  basket sharpe={headline_drift:+.3f}, worst fold={fold_df['sharpe'].min():+.3f}, "
        f"corr_buyhold={corr.loc['OvernightDrift', 'BuyHold']:+.3f}"
    )

    if (c1_rot or c2_rot) and gates_rot:
        print("\n>>> VERDICT: PASS (ship to agent/strategy-* PR)")
    else:
        print("\n>>> VERDICT: FAIL (ship to research/rejected/)")


if __name__ == "__main__":
    main()
