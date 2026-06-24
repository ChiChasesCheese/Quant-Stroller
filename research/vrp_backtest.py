"""VRP timing — strict OOS validation harness.

Acceptance discipline (matches research/BACKLOG.md tightened bar):

 (I) at least one of:
     1. basket 5-fold OOS Sharpe >= 1.0, worst-fold Sharpe >= 0,
        MaxDD <= 30%, parameter-stable.
     2. basket OOS Sharpe >= 0.5 net-of-cost AND corr vs existing book
        < 0.4. Pure low-corr-with-zero-alpha no longer earns a pass.

 (II) all gates:
     - headline is basket, not single-asset cherry pick.
     - margin survives at 2x cost.
     - if pitch is "defensive", 2008 GFC realised positive contribution.
     - no blacklist instruments / blacklist windows used as anchors.
     - worst fold not catastrophically negative.

The harness reports:
  - 70/30 train/test split per asset and per basket.
  - 5-fold expanding window per asset and per basket, full per-fold table.
  - 1x and 2x cost rows for every Sharpe.
  - Parameter neighborhood (rv_window, quantile threshold, threshold_window)
    with %-deviation flag.
  - Regime decomposition: 1990s / 2000-02 dotcom / 2003-07 / 2008-09 GFC /
    2010-2015 / 2016-2018.
  - Correlation matrix vs buy-and-hold and vs SMA(200) trend-following on
    the same equity-curve daily return basis.
  - Crypto cross-validation as robustness only (post-2018).
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from quant.strategy.vrp_timing import VRPTimingStrategy  # noqa: E402
from research.data_loader import (  # noqa: E402
    fetch_coin,
    fetch_fx,
    fetch_sp500,
    fetch_vix,
    merge_with_vix,
)

# ----------------------------------------------------------------------
# Cost model in basis points (double-sided implied).
# ----------------------------------------------------------------------
COST_BPS = {
    "us_equity": 5.0,
    "fx": 2.0,
    "crypto": 10.0,
}


@dataclass
class Run:
    label: str
    asset_class: str
    bars: pd.DataFrame  # merged with vix_close
    strategy_returns: pd.Series  # daily, net of cost
    buy_and_hold_returns: pd.Series  # daily


# ----------------------------------------------------------------------
# Core simulator: signal -> long/flat state -> daily PnL with turnover cost
# ----------------------------------------------------------------------


def simulate(
    bars: pd.DataFrame,
    strategy: VRPTimingStrategy,
    cost_bps: float,
) -> tuple[pd.Series, pd.Series]:
    """Return (strategy_returns, position) — both indexed by ts.

    Discipline:
      - Position decision based on VRP through t-1 (the Strategy
        already lags), opened at t open ≈ t close (we approximate one
        bar of slippage by realising the return on t+1 close given a
        position chosen at t).
      - Per-turnover cost = abs(pos_t - pos_{t-1}) * cost_bps / 1e4.
    """
    sig = strategy.signals(bars)
    n = len(bars)

    state = np.zeros(n, dtype=float)
    holding = 0.0
    entries = sig.long_entries.to_numpy()
    exits = sig.long_exits.to_numpy()
    for t in range(n):
        if entries[t]:
            holding = 1.0
        elif exits[t]:
            holding = 0.0
        state[t] = holding

    close = bars["close"].astype(float).to_numpy()
    raw_ret = np.zeros(n)
    raw_ret[1:] = close[1:] / close[:-1] - 1.0

    # Position chosen at t-1 earns return at t.
    pos_for_today = np.concatenate([[0.0], state[:-1]])
    gross = pos_for_today * raw_ret

    turnover = np.zeros(n)
    turnover[1:] = np.abs(state[1:] - state[:-1])
    cost = turnover * (cost_bps / 1e4)

    net = gross - cost
    ts = pd.DatetimeIndex(bars["ts"])
    return pd.Series(net, index=ts, name="ret"), pd.Series(state, index=ts, name="pos")


def buy_hold_returns(bars: pd.DataFrame) -> pd.Series:
    close = bars["close"].astype(float).to_numpy()
    n = len(bars)
    ret = np.zeros(n)
    ret[1:] = close[1:] / close[:-1] - 1.0
    return pd.Series(ret, index=pd.DatetimeIndex(bars["ts"]), name="bh")


def sma_trend_returns(bars: pd.DataFrame, window: int = 200) -> pd.Series:
    """Reference 'existing book' proxy: long when close > SMA(window)."""
    close = bars["close"].astype(float).reset_index(drop=True)
    sma = close.rolling(window).mean().shift(1)
    state = (close > sma).fillna(False).astype(float)
    raw = close.pct_change().fillna(0.0).to_numpy()
    pos = np.concatenate([[0.0], state.to_numpy()[:-1]])
    ret = pos * raw
    return pd.Series(ret, index=pd.DatetimeIndex(bars["ts"]), name="sma200")


# ----------------------------------------------------------------------
# Metrics
# ----------------------------------------------------------------------


def sharpe(ret: pd.Series, ppy: int = 252) -> float:
    r = ret.dropna()
    if r.std(ddof=0) == 0 or len(r) < 30:
        return 0.0
    return float(r.mean() / r.std(ddof=0) * math.sqrt(ppy))


def max_drawdown(ret: pd.Series) -> float:
    r = ret.dropna()
    if r.empty:
        return 0.0
    eq = (1.0 + r).cumprod()
    peak = eq.cummax()
    return float(((eq / peak) - 1.0).min())


def cagr(ret: pd.Series, ppy: int = 252) -> float:
    r = ret.dropna()
    if r.empty:
        return 0.0
    eq = (1.0 + r).prod()
    years = len(r) / ppy
    return float(eq ** (1.0 / years) - 1.0) if years > 0 else 0.0


# ----------------------------------------------------------------------
# Splits
# ----------------------------------------------------------------------


def split_70_30(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(bars)
    cut = int(n * 0.70)
    return bars.iloc[:cut].copy(), bars.iloc[cut:].copy()


def expanding_folds(bars: pd.DataFrame, k: int = 5) -> list[tuple[int, int]]:
    """Return (train_end, test_end) idx pairs for an expanding-window split.

    Test windows are equal-sized non-overlapping at the tail; train
    expands. fold i: train = [0, train_end_i), test = [train_end_i, test_end_i).
    """
    n = len(bars)
    # Reserve first 30% as initial training; split the remaining 70% into k.
    initial_train = int(n * 0.30)
    remainder = n - initial_train
    test_size = remainder // k
    folds = []
    for i in range(k):
        train_end = initial_train + i * test_size
        test_end = train_end + test_size if i < k - 1 else n
        folds.append((train_end, test_end))
    return folds


# ----------------------------------------------------------------------
# Asset prep
# ----------------------------------------------------------------------


def prepare_sp500() -> pd.DataFrame:
    """S&P 500 merged with VIX. Intersection window ≈ 1990-01-02 → 2018-12-21."""
    spx = fetch_sp500()
    vix = fetch_vix()
    merged = merge_with_vix(spx, vix)
    # VIX starts 1990; SPX ends 2018-12.
    return merged.reset_index(drop=True)


def prepare_fx(country: str) -> pd.DataFrame:
    """FX close-only series + US VIX, treating VIX as global-risk-aversion gauge.

    For Euro the dataset gives EUR-per-USD. We FLIP it so 'close' is in
    USD-per-quote (i.e. EUR/USD as quoted on the screen) — that way
    'long' (state = 1) means long the foreign currency vs USD, which is
    consistent with risk-on (high VRP ≈ low realised stress, capital
    leaves USD safe-haven).
    """
    fx = fetch_fx(country)
    fx = fx.copy()
    for col in ("open", "high", "low", "close"):
        fx[col] = 1.0 / fx[col]
    vix = fetch_vix()
    merged = merge_with_vix(fx, vix)
    return merged.reset_index(drop=True)


def prepare_crypto(symbol: str) -> pd.DataFrame:
    """Crypto (close-only) merged with VIX — cross-validation only."""
    coin = fetch_coin(symbol)
    vix = fetch_vix()
    merged = merge_with_vix(coin, vix)
    return merged.reset_index(drop=True)


# ----------------------------------------------------------------------
# Backtest one asset
# ----------------------------------------------------------------------


def run_one_asset(
    label: str,
    bars: pd.DataFrame,
    asset_class: str,
    strategy: VRPTimingStrategy,
    cost_bps: float | None = None,
) -> dict[str, float | str]:
    if cost_bps is None:
        cost_bps = COST_BPS[asset_class]

    train, test = split_70_30(bars)
    train_ret, _ = simulate(train, strategy, cost_bps)
    test_ret, _ = simulate(test, strategy, cost_bps)
    full_ret, _ = simulate(bars, strategy, cost_bps)
    bh_full = buy_hold_returns(bars)

    folds = expanding_folds(bars, k=5)
    fold_rows = []
    for i, (train_end, test_end) in enumerate(folds):
        sub = bars.iloc[:test_end].copy()
        ret, _ = simulate(sub, strategy, cost_bps)
        # OOS portion = ret indexed after train_end (Drop initial NaN warm-up).
        oos = ret.iloc[train_end:]
        fold_rows.append(
            {
                "fold": i + 1,
                "oos_sharpe": sharpe(oos),
                "oos_cagr": cagr(oos),
                "oos_maxdd": max_drawdown(oos),
                "oos_bars": len(oos),
            }
        )

    return {
        "label": label,
        "asset_class": asset_class,
        "cost_bps": cost_bps,
        "n_bars": len(bars),
        "first_ts": str(bars["ts"].iloc[0].date()),
        "last_ts": str(bars["ts"].iloc[-1].date()),
        "train_sharpe": sharpe(train_ret),
        "test_sharpe": sharpe(test_ret),
        "full_sharpe": sharpe(full_ret),
        "full_cagr": cagr(full_ret),
        "full_maxdd": max_drawdown(full_ret),
        "bh_sharpe": sharpe(bh_full),
        "bh_cagr": cagr(bh_full),
        "bh_maxdd": max_drawdown(bh_full),
        "fold_table": fold_rows,
        "fold_mean_oos_sharpe": float(np.mean([f["oos_sharpe"] for f in fold_rows])),
        "fold_min_oos_sharpe": float(min(f["oos_sharpe"] for f in fold_rows)),
    }


# ----------------------------------------------------------------------
# Param neighborhood
# ----------------------------------------------------------------------


def param_neighborhood(
    bars: pd.DataFrame,
    asset_class: str,
    base: dict,
    grid: list[dict],
) -> list[dict]:
    out = []
    for over in grid:
        params = {**base, **over}
        strat = VRPTimingStrategy(**params)
        r = run_one_asset(
            label=f"{params}",
            bars=bars,
            asset_class=asset_class,
            strategy=strat,
        )
        out.append(
            {
                "params": params,
                "fold_mean_oos_sharpe": r["fold_mean_oos_sharpe"],
                "fold_min_oos_sharpe": r["fold_min_oos_sharpe"],
                "full_sharpe": r["full_sharpe"],
                "full_maxdd": r["full_maxdd"],
            }
        )
    return out


# ----------------------------------------------------------------------
# Regime decomposition
# ----------------------------------------------------------------------


REGIMES = [
    ("1990-1999 (pre-dotcom)", "1990-01-01", "1999-12-31"),
    ("2000-2002 dot-com bust", "2000-01-01", "2002-12-31"),
    ("2003-2007 recovery", "2003-01-01", "2007-12-31"),
    ("2008-2009 GFC", "2008-01-01", "2009-12-31"),
    ("2010-2015", "2010-01-01", "2015-12-31"),
    ("2016-2018", "2016-01-01", "2018-12-31"),
]


def regime_breakdown(ret: pd.Series, bh: pd.Series) -> list[dict]:
    out = []
    for name, s, e in REGIMES:
        sl = ret.loc[
            (ret.index >= pd.Timestamp(s, tz="UTC")) & (ret.index <= pd.Timestamp(e, tz="UTC"))
        ]
        bh_sl = bh.loc[
            (bh.index >= pd.Timestamp(s, tz="UTC")) & (bh.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(sl) < 30:
            continue
        out.append(
            {
                "regime": name,
                "vrp_sharpe": sharpe(sl),
                "vrp_cagr": cagr(sl),
                "vrp_maxdd": max_drawdown(sl),
                "bh_sharpe": sharpe(bh_sl),
                "bh_cagr": cagr(bh_sl),
                "bh_maxdd": max_drawdown(bh_sl),
                "n_bars": len(sl),
            }
        )
    return out


# ----------------------------------------------------------------------
# Basket aggregation (equal-weighted across the traditional underlyings)
# ----------------------------------------------------------------------


def basket_returns(runs: list[Run]) -> pd.Series:
    """Equal-weighted basket of strategy daily returns, aligned on date."""
    series = [r.strategy_returns.rename(r.label) for r in runs]
    aligned = pd.concat(series, axis=1).dropna(how="all").fillna(0.0)
    return aligned.mean(axis=1)


def basket_buy_hold(runs: list[Run]) -> pd.Series:
    series = [r.buy_and_hold_returns.rename(r.label) for r in runs]
    aligned = pd.concat(series, axis=1).dropna(how="all").fillna(0.0)
    return aligned.mean(axis=1)


def basket_folds(runs: list[Run], k: int = 5) -> list[dict]:
    """5-fold expanding split applied to the basket return series."""
    basket = basket_returns(runs)
    n = len(basket)
    initial_train = int(n * 0.30)
    remainder = n - initial_train
    test_size = remainder // k
    out = []
    for i in range(k):
        train_end = initial_train + i * test_size
        test_end = train_end + test_size if i < k - 1 else n
        oos = basket.iloc[train_end:test_end]
        out.append(
            {
                "fold": i + 1,
                "first_ts": str(basket.index[train_end].date()),
                "last_ts": str(basket.index[test_end - 1].date()),
                "oos_sharpe": sharpe(oos),
                "oos_cagr": cagr(oos),
                "oos_maxdd": max_drawdown(oos),
                "n_bars": len(oos),
            }
        )
    return out


# ----------------------------------------------------------------------
# Main report
# ----------------------------------------------------------------------


def main() -> dict:
    print("Loading S&P 500 + VIX merged frame...")
    spx_bars = prepare_sp500()
    print(
        f"  SPX bars: {len(spx_bars)} ({spx_bars['ts'].iloc[0].date()} → {spx_bars['ts'].iloc[-1].date()})"
    )

    print("Loading FX (EUR vs USD, JPY vs USD, GBP vs USD) + VIX...")
    eur_bars = prepare_fx("Euro")
    jpy_bars = prepare_fx("Japan")
    gbp_bars = prepare_fx("United Kingdom")
    print(
        f"  EUR/USD bars: {len(eur_bars)} ({eur_bars['ts'].iloc[0].date()} → {eur_bars['ts'].iloc[-1].date()})"
    )

    # Default headline configuration — defensive setting (long in upper 3
    # quartiles of trailing-1y VRP, flat in the bottom).
    base_params = dict(
        rv_window=21,
        threshold_mode="quantile",
        quantile_threshold=0.25,
        threshold_window=252,
    )
    print(f"Base parameters: {base_params}")
    strat = VRPTimingStrategy(**base_params)

    # ---- single-asset runs at 1x cost ----
    spx_run_1x = run_one_asset("SPX", spx_bars, "us_equity", strat)
    eur_run_1x = run_one_asset("EUR/USD", eur_bars, "fx", strat)
    jpy_run_1x = run_one_asset("JPY/USD (inv)", jpy_bars, "fx", strat)
    gbp_run_1x = run_one_asset("GBP/USD", gbp_bars, "fx", strat)

    # ---- single-asset runs at 2x cost ----
    spx_run_2x = run_one_asset(
        "SPX(2x cost)", spx_bars, "us_equity", strat, cost_bps=2 * COST_BPS["us_equity"]
    )
    eur_run_2x = run_one_asset("EUR(2x cost)", eur_bars, "fx", strat, cost_bps=2 * COST_BPS["fx"])
    jpy_run_2x = run_one_asset("JPY(2x cost)", jpy_bars, "fx", strat, cost_bps=2 * COST_BPS["fx"])
    gbp_run_2x = run_one_asset("GBP(2x cost)", gbp_bars, "fx", strat, cost_bps=2 * COST_BPS["fx"])

    # ---- build Run objects for basket / correlation work ----
    def to_run(bars: pd.DataFrame, label: str, klass: str, cost: float) -> Run:
        ret, _ = simulate(bars, strat, cost)
        bh = buy_hold_returns(bars)
        return Run(label, klass, bars, ret, bh)

    spx_run = to_run(spx_bars, "SPX", "us_equity", COST_BPS["us_equity"])
    eur_run = to_run(eur_bars, "EUR/USD", "fx", COST_BPS["fx"])
    jpy_run = to_run(jpy_bars, "JPY/USD", "fx", COST_BPS["fx"])
    gbp_run = to_run(gbp_bars, "GBP/USD", "fx", COST_BPS["fx"])

    runs_traditional = [spx_run, eur_run, jpy_run, gbp_run]

    # ---- basket headline ----
    basket_ret = basket_returns(runs_traditional)
    basket_bh = basket_buy_hold(runs_traditional)
    basket_fold_table = basket_folds(runs_traditional, k=5)

    basket_2x_runs = [
        to_run(spx_bars, "SPX", "us_equity", 2 * COST_BPS["us_equity"]),
        to_run(eur_bars, "EUR/USD", "fx", 2 * COST_BPS["fx"]),
        to_run(jpy_bars, "JPY/USD", "fx", 2 * COST_BPS["fx"]),
        to_run(gbp_bars, "GBP/USD", "fx", 2 * COST_BPS["fx"]),
    ]
    basket_2x_ret = basket_returns(basket_2x_runs)
    basket_2x_folds = basket_folds(basket_2x_runs, k=5)

    # ---- correlation matrix on equity-curve daily returns ----
    bh_spx = buy_hold_returns(spx_bars).rename("SPX_bh")
    sma_spx = sma_trend_returns(spx_bars, 200).rename("SPX_sma200")
    bh_eur = buy_hold_returns(eur_bars).rename("EUR_bh")
    bh_basket = basket_bh.rename("Basket_bh")
    corr_df = pd.concat(
        [
            basket_ret.rename("VRP_basket"),
            bh_basket,
            bh_spx,
            sma_spx,
            bh_eur,
        ],
        axis=1,
    ).dropna()
    corr = corr_df.corr()

    # ---- parameter neighborhood (basket-level on SPX only — that's the
    # core asset; FX shares the same param) ----
    neighborhood = param_neighborhood(
        spx_bars,
        "us_equity",
        base=base_params,
        grid=[
            {"rv_window": 10},
            {"rv_window": 21},
            {"rv_window": 42},
            {"quantile_threshold": 0.10},
            {"quantile_threshold": 0.25},
            {"quantile_threshold": 0.40},
            {"threshold_window": 126},
            {"threshold_window": 252},
            {"threshold_window": 504},
        ],
    )
    base_q_sharpe = run_one_asset("base", spx_bars, "us_equity", strat)["fold_mean_oos_sharpe"]
    worst_dev = 0.0
    for n in neighborhood:
        dev = abs(n["fold_mean_oos_sharpe"] - base_q_sharpe) / max(abs(base_q_sharpe), 1e-9)
        worst_dev = max(worst_dev, dev)

    # ---- regime decomposition on SPX (the only series with full window) ----
    spx_strat_ret, _ = simulate(spx_bars, strat, COST_BPS["us_equity"])
    regime_spx = regime_breakdown(spx_strat_ret, buy_hold_returns(spx_bars))

    # ---- crypto cross-validation (post-2018, robustness only) ----
    crypto_results = []
    try:
        btc = prepare_crypto("btc")
        crypto_results.append(run_one_asset("BTC (crypto cross-val)", btc, "crypto", strat))
    except Exception as e:
        crypto_results.append({"label": "BTC", "error": str(e)})
    try:
        eth = prepare_crypto("eth")
        crypto_results.append(run_one_asset("ETH (crypto cross-val)", eth, "crypto", strat))
    except Exception as e:
        crypto_results.append({"label": "ETH", "error": str(e)})

    report = {
        "base_params": base_params,
        "single_asset_1x": [spx_run_1x, eur_run_1x, jpy_run_1x, gbp_run_1x],
        "single_asset_2x": [spx_run_2x, eur_run_2x, jpy_run_2x, gbp_run_2x],
        "basket_5fold_1x": basket_fold_table,
        "basket_5fold_2x": basket_2x_folds,
        "basket_full_sharpe_1x": sharpe(basket_ret),
        "basket_full_sharpe_2x": sharpe(basket_2x_ret),
        "basket_full_maxdd_1x": max_drawdown(basket_ret),
        "basket_full_cagr_1x": cagr(basket_ret),
        "basket_bh_sharpe": sharpe(basket_bh),
        "basket_bh_maxdd": max_drawdown(basket_bh),
        "corr_matrix": corr.round(3).to_dict(),
        "parameter_neighborhood": neighborhood,
        "parameter_max_deviation_pct": worst_dev * 100,
        "regime_decomp_spx": regime_spx,
        "crypto_robustness": crypto_results,
    }

    return report


if __name__ == "__main__":
    rpt = main()
    out_path = REPO_ROOT / "research" / "vrp_report.json"
    out_path.write_text(json.dumps(rpt, indent=2, default=str))
    print(f"\nReport written to {out_path}")

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print("\nBasket 5-fold OOS Sharpe (1x cost):")
    for f in rpt["basket_5fold_1x"]:
        print(
            f"  fold {f['fold']} [{f['first_ts']}..{f['last_ts']}]: "
            f"Sharpe={f['oos_sharpe']:+.2f}  CAGR={f['oos_cagr']:+.1%}  MaxDD={f['oos_maxdd']:+.1%}"
        )
    print(f"  mean = {np.mean([f['oos_sharpe'] for f in rpt['basket_5fold_1x']]):+.2f}")
    print(f"  worst = {min(f['oos_sharpe'] for f in rpt['basket_5fold_1x']):+.2f}")

    print("\nBasket 5-fold OOS Sharpe (2x cost):")
    for f in rpt["basket_5fold_2x"]:
        print(f"  fold {f['fold']}: Sharpe={f['oos_sharpe']:+.2f}")

    print(
        f"\nFull-sample basket: Sharpe={rpt['basket_full_sharpe_1x']:+.2f}  "
        f"CAGR={rpt['basket_full_cagr_1x']:+.1%}  MaxDD={rpt['basket_full_maxdd_1x']:+.1%}"
    )
    print(
        f"Buy-and-hold basket: Sharpe={rpt['basket_bh_sharpe']:+.2f}  MaxDD={rpt['basket_bh_maxdd']:+.1%}"
    )

    print(
        f"\nParameter neighborhood max deviation vs base: {rpt['parameter_max_deviation_pct']:.1f}%"
    )
    print("Correlation matrix:")
    print(json.dumps(rpt["corr_matrix"], indent=2))

    print("\nRegime decomposition (SPX VRP strategy vs buy-and-hold):")
    for r in rpt["regime_decomp_spx"]:
        print(
            f"  {r['regime']:30s}  VRP S={r['vrp_sharpe']:+.2f} CAGR={r['vrp_cagr']:+.1%} DD={r['vrp_maxdd']:+.1%}  "
            f"BH S={r['bh_sharpe']:+.2f} CAGR={r['bh_cagr']:+.1%} DD={r['bh_maxdd']:+.1%}"
        )
