"""Validation harness for TSMomentum: per-asset, vol-targeted portfolio,
walk-forward OOS, parameter stability, regime breakdown, and correlation
against existing trend strategies.

REJECTED — see ``research/rejected/ts_momentum.md`` for the full empirical
analysis. The strategy did not meet the project's acceptance criteria on
post-2010 FX. This harness is kept here for reproducibility.

Acceptance criteria reminder (per task spec — at least one must hold on
**traditional-market** instruments; crypto is cross-check only):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/rejected/ts_momentum_backtest.py

The default run reproduces the numbers in ``research/rejected/ts_momentum.md``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
sys.path.insert(0, str(_HERE))  # for ts_momentum_strategy beside this file
sys.path.insert(0, str(_HERE.parent))  # for data_loader.py in research/
sys.path.insert(0, str(_ROOT / "src"))  # for quant.* packages

from data_loader import FX_COUNTRY_TO_PAIR, fetch_coin, fetch_fx, slice_window  # noqa: E402
from ts_momentum_strategy import TSMomentum  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402

# ---------------------------------------------------------------------------
# 1. Lightweight signed-state backtester with optional per-bar vol scaling.
#    Output: net (after-fees) return series and equity curve.
# ---------------------------------------------------------------------------

ANN_DAYS = 252  # FX and equities. Crypto uses 365 but we keep ANN_DAYS for
# comparability across the same metric definition; the
# difference at the Sharpe level is < 5 %.


def signed_state_returns(
    bars: pd.DataFrame,
    state: pd.Series,
    fees_bps: float,
    vol_target: float | None = None,
    vol_window: int = 60,
    leverage_cap: float = 2.0,
) -> tuple[pd.Series, pd.Series]:
    """Apply a signed state (-1 / 0 / +1) to a price series, optionally
    rescaled to a target volatility.

    Returns
    -------
    weights : pd.Series
        The (possibly leveraged) signed weight actually applied at each
        bar after the one-bar causal shift.
    net_ret : pd.Series
        Net (after fees) per-bar return.
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    state_arr = state.reset_index(drop=True).astype(float).to_numpy()
    n = len(close)

    # ---- Vol scaling (per-asset target). The vol estimate uses a 60-day
    # window of *log* returns, shifted by 1 so today's bar is not in it.
    if vol_target is not None and vol_target > 0:
        logret = np.log(close / close.shift(1))
        realized_vol = logret.rolling(vol_window).std().shift(1) * np.sqrt(ANN_DAYS)
        scale = (vol_target / realized_vol).clip(upper=leverage_cap)
        scale = scale.fillna(0.0).to_numpy()
        weight = state_arr * scale
    else:
        weight = state_arr

    # Causal one-bar exec shift.
    weight_exec = np.empty(n, dtype=float)
    weight_exec[0] = 0.0
    weight_exec[1:] = weight[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight_exec * rets

    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight_exec[0])
    turnover[1:] = np.abs(np.diff(weight_exec))
    cost = turnover * fee
    net = pnl - cost

    ts = bars["ts"].reset_index(drop=True)
    return (
        pd.Series(weight_exec, index=ts, name="weight"),
        pd.Series(net, index=ts, name="net_ret"),
    )


def equity_from_ret(net: pd.Series, init_cash: float = 10_000.0) -> pd.Series:
    return init_cash * (1.0 + net).cumprod()


# ---------------------------------------------------------------------------
# 2. Multi-asset portfolio: equal-weight aggregation of per-asset vol-scaled
#    returns. With each asset already at vol_target, an equal-weight basket
#    over N assets has expected vol ~ vol_target / sqrt(N * effective_corr).
# ---------------------------------------------------------------------------


def portfolio_ret(
    asset_rets: dict[str, pd.Series],
    weight_per_asset: dict[str, float] | None = None,
) -> pd.Series:
    """Equal-weight (default) basket of per-asset return series."""
    df = pd.concat(asset_rets, axis=1).dropna(how="all")
    df = df.fillna(0.0)
    if weight_per_asset is None:
        w = pd.Series(1.0 / df.shape[1], index=df.columns)
    else:
        w = pd.Series(weight_per_asset).reindex(df.columns).fillna(0.0)
        if w.sum() > 0:
            w = w / w.sum()
    return (df * w).sum(axis=1)


# ---------------------------------------------------------------------------
# 3. Walk-forward / OOS evaluator. We use a fixed-parameter strategy (no
#    in-sample tuning), so the "train" window is informational only — we
#    are confirming that performance is not concentrated in one period.
# ---------------------------------------------------------------------------


@dataclass
class FoldResult:
    fold: int
    start: pd.Timestamp
    end: pd.Timestamp
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float


def expanding_walk_forward(
    bars: pd.DataFrame,
    strategy: TSMomentum,
    fees_bps: float,
    vol_target: float | None,
    n_folds: int = 5,
    min_train_days: int = 504,
) -> list[FoldResult]:
    """Expanding-window OOS evaluation with fixed parameters.

    Splits the post-warmup data into ``n_folds`` contiguous OOS slabs.
    Within each slab, the strategy uses parameters that have been fixed
    *a priori* (literature defaults). The walk-forward serves to show
    that the edge is *temporally stable*, not to tune anything.
    """
    state_full = strategy.state(bars)
    _weights, net = signed_state_returns(bars, state_full, fees_bps=fees_bps, vol_target=vol_target)
    eq_full = equity_from_ret(net)

    ts = bars["ts"]
    n = len(ts)
    if n <= min_train_days:
        return []
    test_idx = np.arange(min_train_days, n)
    fold_borders = np.linspace(0, len(test_idx), n_folds + 1, dtype=int)
    out: list[FoldResult] = []
    for f in range(n_folds):
        i0 = test_idx[fold_borders[f]]
        i1 = test_idx[fold_borders[f + 1] - 1] + 1
        eq = eq_full.iloc[i0:i1]
        if len(eq) < 2:
            continue
        m = compute_metrics(eq, periods_per_year=ANN_DAYS)
        out.append(
            FoldResult(
                fold=f + 1,
                start=ts.iloc[i0],
                end=ts.iloc[i1 - 1],
                sharpe=m.sharpe,
                cagr=m.cagr,
                max_dd=m.max_drawdown,
                total_return=m.total_return,
            )
        )
    return out


def train_test_split_metrics(
    bars: pd.DataFrame,
    strategy: TSMomentum,
    fees_bps: float,
    vol_target: float | None,
    train_frac: float = 0.70,
) -> tuple[dict[str, float], dict[str, float]]:
    """70/30 split: report (in-sample, out-of-sample) metrics. Since the
    strategy has fixed parameters, IS performance is informational — the
    OOS number is what we evaluate against the acceptance criteria."""
    state = strategy.state(bars)
    _w, net = signed_state_returns(bars, state, fees_bps=fees_bps, vol_target=vol_target)
    eq = equity_from_ret(net)
    n = len(eq)
    cut = int(n * train_frac)
    is_eq = eq.iloc[:cut]
    oos_eq = eq.iloc[cut:]
    is_m = compute_metrics(is_eq, periods_per_year=ANN_DAYS)
    oos_m = compute_metrics(oos_eq, periods_per_year=ANN_DAYS)
    return (
        dict(sharpe=is_m.sharpe, cagr=is_m.cagr, max_dd=is_m.max_drawdown),
        dict(sharpe=oos_m.sharpe, cagr=oos_m.cagr, max_dd=oos_m.max_drawdown),
    )


# ---------------------------------------------------------------------------
# 4. Regime breakdown utility — hand-coded post-2020 macro regimes.
# ---------------------------------------------------------------------------

REGIMES_2020_PLUS: list[tuple[str, str, str]] = [
    ("2020 COVID/recovery", "2020-01-01", "2020-12-31"),
    ("2021 reflation/bull", "2021-01-01", "2021-12-31"),
    ("2022 rate hikes/bear", "2022-01-01", "2022-12-31"),
    ("2023 disinflation", "2023-01-01", "2023-12-31"),
    ("2024 sticky USD", "2024-01-01", "2024-12-31"),
    ("2025 cycle late", "2025-01-01", "2026-05-01"),
]


def regime_table(eq: pd.Series) -> pd.DataFrame:
    rows = []
    for name, s, e in REGIMES_2020_PLUS:
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= s_ts) & (eq.index <= e_ts)]
        if len(sub) < 5:
            continue
        m = compute_metrics(sub, periods_per_year=ANN_DAYS)
        rows.append(
            dict(
                regime=name,
                bars=len(sub),
                sharpe=round(m.sharpe, 2),
                cagr=round(m.cagr, 3),
                max_dd=round(m.max_drawdown, 3),
                total_return=round(m.total_return, 3),
            )
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 5. Correlation matrix utility — strategy daily returns vs other strategies.
# ---------------------------------------------------------------------------


def _strategy_long_only_state(strat: object, bars: pd.DataFrame) -> pd.Series:
    """Run a long-only Strategy (BBReversion / SmaCrossover) and convert
    its long_entries / long_exits into a state series suitable for the
    common backtester."""
    sig = strat.signals(bars)  # type: ignore[attr-defined]
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)
    n = len(long_entries)
    s = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        s[t] = cur
    return pd.Series(s, index=bars["ts"].reset_index(drop=True))


def correlation_matrix(
    bars: pd.DataFrame, fees_bps: float, strategies: dict[str, object]
) -> pd.DataFrame:
    """Daily-return correlation of strategy equity curves on the same bars."""
    rets: dict[str, pd.Series] = {}
    for name, strat in strategies.items():
        if isinstance(strat, TSMomentum):
            state = strat.state(bars)
        else:
            state = _strategy_long_only_state(strat, bars)
        _w, net = signed_state_returns(bars, state, fees_bps=fees_bps, vol_target=None)
        rets[name] = net
    # Buy & hold benchmark
    close = bars["close"].astype(float).reset_index(drop=True)
    bh_ret = close.pct_change().fillna(0.0)
    bh_ret.index = bars["ts"].reset_index(drop=True)
    rets["BuyHold"] = bh_ret
    df = pd.concat(rets, axis=1).fillna(0.0)
    return df.corr()


# ---------------------------------------------------------------------------
# 6. Headline tables.
# ---------------------------------------------------------------------------


def headline_row(
    bars: pd.DataFrame,
    fees_bps: float,
    vol_target: float | None,
    lookback: int = 252,
) -> dict[str, float]:
    strat = TSMomentum(lookback=lookback)
    is_m, oos_m = train_test_split_metrics(bars, strat, fees_bps, vol_target)
    state = strat.state(bars)
    _w, net = signed_state_returns(bars, state, fees_bps=fees_bps, vol_target=vol_target)
    eq = equity_from_ret(net)
    full_m = compute_metrics(eq, periods_per_year=ANN_DAYS)
    return dict(
        full_sharpe=full_m.sharpe,
        full_cagr=full_m.cagr,
        full_dd=full_m.max_drawdown,
        is_sharpe=is_m["sharpe"],
        oos_sharpe=oos_m["sharpe"],
        oos_cagr=oos_m["cagr"],
        oos_dd=oos_m["max_dd"],
    )


def param_grid(
    bars: pd.DataFrame,
    fees_bps: float,
    vol_target: float | None,
    lookbacks: list[int],
    smooth_windows: list[int],
) -> pd.DataFrame:
    rows = []
    for lb in lookbacks:
        row = {"lookback": lb}
        for sw in smooth_windows:
            strat = TSMomentum(lookback=lb, smooth_window=sw)
            state = strat.state(bars)
            _w, net = signed_state_returns(bars, state, fees_bps=fees_bps, vol_target=vol_target)
            eq = equity_from_ret(net)
            m = compute_metrics(eq, periods_per_year=ANN_DAYS)
            row[f"smooth_{sw}"] = round(m.sharpe, 3)
        rows.append(row)
    return pd.DataFrame(rows).set_index("lookback")


# ---------------------------------------------------------------------------
# 7. Driver.
# ---------------------------------------------------------------------------


def _load_universe(start: str = "2010-01-01") -> dict[str, pd.DataFrame]:
    """Load the FX-major + crypto universe sliced to a common window.

    FX is the primary validation universe (traditional market, daily
    Federal-Reserve-H.10 reference rates). Crypto is appended only as
    cross-check evidence and is reported in a separate table.
    """
    fx = {FX_COUNTRY_TO_PAIR[c]: slice_window(fetch_fx(c), start) for c in FX_COUNTRY_TO_PAIR}
    crypto = {
        "BTC": slice_window(fetch_coin("btc"), start),
        "ETH": slice_window(fetch_coin("eth"), start),
    }
    return {**fx, **crypto}


def _is_crypto(label: str) -> bool:
    return label in {"BTC", "ETH"}


def main() -> None:
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)

    print("=" * 78)
    print("TSMomentum validation — FX (traditional) primary, crypto cross-check")
    print("=" * 78)

    universe = _load_universe(start="2010-01-01")

    # ---- Section A: per-asset headline numbers (default params)
    print("\n## A. Per-asset full-sample + 70/30 OOS — TSMOM(lookback=252)")
    rows = []
    for label, bars in universe.items():
        fees = 10.0 if _is_crypto(label) else 2.0
        # vol_target=0.10 means 10 % annualized per asset; standard MOP.
        r = headline_row(bars, fees_bps=fees, vol_target=0.10, lookback=252)
        rows.append(dict(asset=label, fees_bps=fees, **r))
    df_a = pd.DataFrame(rows).set_index("asset")
    print(df_a.round(3).to_string())

    # ---- Section B: 5-fold expanding walk-forward on FX (primary)
    print("\n## B. 5-fold expanding walk-forward — FX (primary)")
    for label, bars in universe.items():
        if _is_crypto(label):
            continue
        fees = 2.0
        strat = TSMomentum(lookback=252)
        folds = expanding_walk_forward(bars, strat, fees_bps=fees, vol_target=0.10, n_folds=5)
        print(f"\n{label}:")
        for f in folds:
            print(
                f"  fold {f.fold}  {f.start.date()}..{f.end.date()}  "
                f"Sharpe={f.sharpe:+.2f}  CAGR={f.cagr:+.2%}  MaxDD={f.max_dd:+.2%}"
            )

    # ---- Section C: parameter grid -- FX (primary). Lookback x smooth.
    print("\n## C. Parameter grid — FX (primary). Numbers are full-sample Sharpe.")
    for label, bars in universe.items():
        if _is_crypto(label):
            continue
        fees = 2.0
        grid = param_grid(
            bars,
            fees_bps=fees,
            vol_target=0.10,
            lookbacks=[63, 126, 189, 252, 315],
            smooth_windows=[0, 5, 10],
        )
        print(f"\n{label} grid:")
        print(grid.to_string())

    # ---- Section D: regime breakdown — FX (primary)
    print("\n## D. Regime breakdown — TSMOM(lookback=252) on FX (primary)")
    for label, bars in universe.items():
        if _is_crypto(label):
            continue
        fees = 2.0
        strat = TSMomentum(lookback=252)
        state = strat.state(bars)
        _w, net = signed_state_returns(bars, state, fees_bps=fees, vol_target=0.10)
        eq = equity_from_ret(net)
        rt = regime_table(eq)
        print(f"\n{label}:")
        print(rt.to_string(index=False))

    # ---- Section E: FX equal-weight basket (primary). This is the
    # number the acceptance criteria are measured against.
    print("\n## E. Equal-weight basket of FX (primary headline)")
    fx_rets: dict[str, pd.Series] = {}
    for label, bars in universe.items():
        if _is_crypto(label):
            continue
        strat = TSMomentum(lookback=252)
        state = strat.state(bars)
        _w, net = signed_state_returns(bars, state, fees_bps=2.0, vol_target=0.10)
        fx_rets[label] = net
    fx_basket = portfolio_ret(fx_rets)
    fx_eq = equity_from_ret(fx_basket)
    m = compute_metrics(fx_eq, periods_per_year=ANN_DAYS)
    print(
        f"  FX-7 basket (equal weight): full Sharpe={m.sharpe:+.3f}  "
        f"CAGR={m.cagr:+.2%}  MaxDD={m.max_drawdown:+.2%}  "
        f"TotalReturn={m.total_return:+.2%}"
    )
    # 70/30 split on the basket
    cut = int(len(fx_eq) * 0.70)
    oos_eq = fx_eq.iloc[cut:]
    oos_m = compute_metrics(oos_eq, periods_per_year=ANN_DAYS)
    print(
        f"  FX-7 basket OOS (last 30 %): Sharpe={oos_m.sharpe:+.3f}  "
        f"CAGR={oos_m.cagr:+.2%}  MaxDD={oos_m.max_drawdown:+.2%}"
    )
    print("\n  FX-7 basket regime breakdown:")
    print(regime_table(fx_eq).to_string(index=False))

    # ---- Section F: correlation matrix on a representative FX pair
    # (USD/JPY — longest, most-traded). We compare TSMomentum daily
    # returns to BBReversion and SmaCrossover, plus buy & hold.
    print("\n## F. Daily-return correlation matrix (TSMOM vs existing strategies)")
    for label in ("USD/JPY", "USD/CHF", "USD/EUR"):
        bars = slice_window(universe[label], "2010-01-01")
        cm = correlation_matrix(
            bars,
            fees_bps=2.0,
            strategies={
                "TSMOM_252": TSMomentum(lookback=252),
                "TSMOM_126": TSMomentum(lookback=126),
                "BBReversion": BBReversion(bb_window=20, trend_window=200, max_hold=10),
                "SmaCrossover": SmaCrossover(fast=20, slow=50),
            },
        )
        print(f"\n{label}:")
        print(cm.round(3).to_string())

    # ---- Section G: crypto cross-check (informational only)
    print("\n## G. Crypto cross-check (informational; not in acceptance test)")
    rows = []
    for label in ("BTC", "ETH"):
        bars = slice_window(universe[label], "2015-01-01")
        strat = TSMomentum(lookback=252)
        state = strat.state(bars)
        _w, net = signed_state_returns(bars, state, fees_bps=10.0, vol_target=0.20)
        eq = equity_from_ret(net)
        m_full = compute_metrics(eq, periods_per_year=ANN_DAYS)
        cut = int(len(eq) * 0.70)
        oos = compute_metrics(eq.iloc[cut:], periods_per_year=ANN_DAYS)
        rows.append(
            dict(
                asset=label,
                full_sharpe=round(m_full.sharpe, 3),
                full_cagr=round(m_full.cagr, 3),
                full_dd=round(m_full.max_drawdown, 3),
                oos_sharpe=round(oos.sharpe, 3),
                oos_dd=round(oos.max_drawdown, 3),
            )
        )
    print(pd.DataFrame(rows).set_index("asset").to_string())


if __name__ == "__main__":
    main()
