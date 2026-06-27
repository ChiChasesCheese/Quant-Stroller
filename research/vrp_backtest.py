"""VRP-timing research harness — basket OOS gates + robustness.

Reproduces every number cited in ``research/vrp_timing.md`` so a reviewer can
re-run end-to-end. Expects the cached CSVs in
``scratchpad/data/{SPY,QQQ,IWM,DIA,EFA}.csv`` and ``vix-daily.csv`` — re-fetch
with:

    quant ingest -s us.stock.SPY --start 1995-01-01    # etc.
    curl -o vix-daily.csv https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv

Note: this is research-only and intentionally not unit-tested. It is a
report generator that drives the production strategy / factor (which IS
unit-tested) through realistic data and prints a summary.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from quant.strategy.vrp_timing import VRPTiming

# --------------------------------------------------------------------------- IO


DATA_DIR = Path(
    "/tmp/claude-0/-home-user-Quant-Stroller/82d79740-449a-5365-9a13-527c949e5651/scratchpad/data"
)


def _load_equity(ticker: str) -> pd.DataFrame:
    df = pd.read_csv(DATA_DIR / f"{ticker}.csv")
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.sort_values("ts").reset_index(drop=True)
    return df[["ts", "open", "high", "low", "close", "volume"]]


def _load_vix() -> pd.Series:
    df = pd.read_csv(DATA_DIR / "vix-daily.csv")
    df["DATE"] = pd.to_datetime(df["DATE"], utc=True)
    return pd.Series(df["CLOSE"].astype(float).to_numpy(), index=df["DATE"])


# --------------------------------------------------------------------------- engine


def _strategy_returns(
    bars: pd.DataFrame,
    vix: pd.Series,
    *,
    rv_window: int,
    threshold: float,
    lag: int,
    cost_bps: float,
) -> pd.Series:
    """Run the VRPTiming strategy and return its per-bar net returns.

    Long-only binary state on a single ticker. Costs charged on each side of
    every state flip. Returns are aligned to ``bars["ts"]``.
    """
    strat = VRPTiming(vix_close=vix, rv_window=rv_window, threshold=threshold, lag=lag)
    sig = strat.signals(bars)
    # Reconstruct the held-state from the entry/exit booleans the strategy emits.
    entries = sig.long_entries.to_numpy()
    exits = sig.long_exits.to_numpy()
    state = np.zeros(len(bars), dtype=float)
    held = 0.0
    for i in range(len(bars)):
        if entries[i]:
            held = 1.0
        elif exits[i]:
            held = 0.0
        state[i] = held

    # Execution convention: signal[t] means "hold this position over [t, t+1]".
    # Return at bar t+1 is realized return * state at t. Use simple returns;
    # the VRP timing decision is already made and lagged inside the strategy.
    close = bars["close"].astype(float).to_numpy()
    px_ret = np.zeros(len(bars), dtype=float)
    px_ret[1:] = close[1:] / close[:-1] - 1.0
    pos_prev = np.r_[0.0, state[:-1]]
    gross = pos_prev * px_ret

    # Costs: charged on each state change (entry -> 1x cost; exit -> 1x cost).
    flips = np.abs(np.diff(np.r_[0.0, state]))
    cost = flips * (cost_bps / 10_000.0)

    net = gross - cost
    return pd.Series(net, index=pd.DatetimeIndex(bars["ts"]))


def _equity_curve(net_ret: pd.Series) -> pd.Series:
    return (1.0 + net_ret.fillna(0.0)).cumprod()


def _metrics(net_ret: pd.Series, periods_per_year: int = 252) -> dict[str, float]:
    r = net_ret.dropna()
    if len(r) < 2:
        return {"sharpe": 0.0, "cagr": 0.0, "max_dd": 0.0, "calmar": 0.0, "vol": 0.0}
    sharpe = float(r.mean() / r.std() * np.sqrt(periods_per_year)) if r.std() > 0 else 0.0
    eq = _equity_curve(r)
    years = len(r) / periods_per_year
    cagr = float(eq.iloc[-1] ** (1 / years) - 1.0) if years > 0 else 0.0
    dd = (eq / eq.cummax() - 1.0).min()
    max_dd = float(dd)
    vol = float(r.std() * np.sqrt(periods_per_year))
    calmar = cagr / abs(max_dd) if max_dd < 0 else 0.0
    return {"sharpe": sharpe, "cagr": cagr, "max_dd": max_dd, "calmar": calmar, "vol": vol}


def _buy_and_hold(bars: pd.DataFrame) -> pd.Series:
    close = bars["close"].astype(float).to_numpy()
    ret = np.zeros(len(bars), dtype=float)
    ret[1:] = close[1:] / close[:-1] - 1.0
    return pd.Series(ret, index=pd.DatetimeIndex(bars["ts"]))


# --------------------------------------------------------------------------- basket


def _basket_returns(per_ticker: dict[str, pd.Series]) -> pd.Series:
    """Equal-weight cross-sectional average of per-ticker net returns.

    This is the standard "rebalance-to-equal-weight-daily" basket return: every
    day, each ticker contributes 1/N of its return. NaNs treated as 0.
    """
    df = pd.concat(per_ticker, axis=1).fillna(0.0)
    return df.mean(axis=1)


# --------------------------------------------------------------------------- folds


@dataclass(frozen=True)
class Fold:
    name: str
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp


def _expanding_5fold(net_ret: pd.Series, *, warmup_frac: float = 0.4) -> list[Fold]:
    """5 expanding folds. First fold uses 40 % of data as train; thereafter
    each fold expands train by ~12 % and uses the next 12 % as test.
    Last fold's test ends at the last observation."""
    idx = net_ret.dropna().index
    if len(idx) == 0:
        return []
    n = len(idx)
    warm = int(n * warmup_frac)
    rest = n - warm
    fold_size = rest // 5
    folds: list[Fold] = []
    for i in range(5):
        train_end_i = warm + i * fold_size
        test_start_i = train_end_i
        test_end_i = warm + (i + 1) * fold_size if i < 4 else n
        folds.append(
            Fold(
                name=f"fold{i + 1}",
                train_start=idx[0],
                train_end=idx[train_end_i - 1],
                test_start=idx[test_start_i],
                test_end=idx[test_end_i - 1],
            )
        )
    return folds


def _7030_split(
    net_ret: pd.Series,
) -> tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]:
    idx = net_ret.dropna().index
    n = len(idx)
    cut = int(n * 0.7)
    return idx[0], idx[cut - 1], idx[cut], idx[-1]


# --------------------------------------------------------------------------- regimes

_REGIMES: dict[str, tuple[str, str]] = {
    "2008_GFC": ("2008-01-01", "2009-06-30"),
    "2020_COVID": ("2020-02-01", "2021-12-31"),
    "2022_rate_hike": ("2022-01-01", "2022-12-31"),
    "2023-25_calm": ("2023-01-01", "2025-12-31"),
}


def _regime_metrics(net_ret: pd.Series) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for name, (lo, hi) in _REGIMES.items():
        sl = net_ret.loc[
            (net_ret.index >= pd.Timestamp(lo, tz="UTC"))
            & (net_ret.index <= pd.Timestamp(hi, tz="UTC"))
        ]
        if len(sl) < 20:
            out[name] = {"sharpe": float("nan"), "n_days": float(len(sl))}
        else:
            m = _metrics(sl)
            m["n_days"] = float(len(sl))
            out[name] = m
    return out


# --------------------------------------------------------------------------- run


def main() -> None:
    vix = _load_vix()
    print(f"VIX loaded: {len(vix)} obs, {vix.index.min().date()} -> {vix.index.max().date()}")

    headline_tickers = ["SPY", "QQQ", "IWM"]  # US equity basket
    bench_tickers = ["DIA"]  # extra US equity for robustness
    control_tickers = ["EFA"]  # non-US ETF — VIX is SPX-specific so this should not work as well

    universe = headline_tickers + bench_tickers + control_tickers
    bars_by_t = {t: _load_equity(t) for t in universe}
    for t, b in bars_by_t.items():
        print(f"  {t}: {len(b)} bars  {b['ts'].min().date()} -> {b['ts'].max().date()}")

    print("\n" + "=" * 78)
    print("HEADLINE RUN (literature parameters: rv_window=21, threshold=0.0, lag=1)")
    print(f"Headline basket: {headline_tickers}  cost=5bps US equity")
    print("=" * 78)

    headline_cost_bps = 5.0

    per_ticker_net = {
        t: _strategy_returns(
            bars_by_t[t],
            vix,
            rv_window=21,
            threshold=0.0,
            lag=1,
            cost_bps=headline_cost_bps,
        )
        for t in headline_tickers
    }
    per_ticker_bh = {t: _buy_and_hold(bars_by_t[t]) for t in headline_tickers}

    basket_net = _basket_returns(per_ticker_net)
    basket_bh = _basket_returns(per_ticker_bh)

    # -------- per-ticker disclosure --------
    print("\nPer-ticker full-sample (1995/1999/2000 start -> 2026-06):")
    print(
        f"{'ticker':>8} | {'sharpe_VRP':>11} {'sharpe_BH':>10} | {'cagr_VRP':>9} {'cagr_BH':>8} | {'maxDD':>7}"
    )
    for t in headline_tickers:
        m = _metrics(per_ticker_net[t])
        b = _metrics(per_ticker_bh[t])
        print(
            f"{t:>8} | {m['sharpe']:>11.3f} {b['sharpe']:>10.3f} | "
            f"{m['cagr']:>9.3f} {b['cagr']:>8.3f} | {m['max_dd']:>7.3f}"
        )

    print("\nBasket (equal-weight SPY/QQQ/IWM) full-sample:")
    print(f"  VRP-timed:  {_metrics(basket_net)}")
    print(f"  Buy & hold: {_metrics(basket_bh)}")

    # -------- 70/30 OOS --------
    print("\n" + "-" * 78)
    print("70/30 OOS split (basket)")
    print("-" * 78)
    t0, t1, t2, t3 = _7030_split(basket_net)
    train = basket_net.loc[t0:t1]
    test = basket_net.loc[t2:t3]
    bh_train = basket_bh.loc[t0:t1]
    bh_test = basket_bh.loc[t2:t3]
    print(f"  train: {t0.date()} -> {t1.date()}  ({len(train)} bars)")
    print(f"  test : {t2.date()} -> {t3.date()}  ({len(test)} bars)")
    print(f"  train  VRP={_metrics(train)['sharpe']:.3f}   BH={_metrics(bh_train)['sharpe']:.3f}")
    print(f"  test   VRP={_metrics(test)['sharpe']:.3f}    BH={_metrics(bh_test)['sharpe']:.3f}")

    # -------- 5-fold expanding --------
    print("\n" + "-" * 78)
    print("5-fold expanding OOS (basket) — Sharpe and CAGR each fold")
    print("-" * 78)
    folds = _expanding_5fold(basket_net)
    fold_results: list[dict[str, float]] = []
    print(
        f"{'fold':<7} {'test_start':<13} {'test_end':<13} {'days':>5} "
        f"{'shrp_VRP':>9} {'shrp_BH':>8} {'cagr_VRP':>9} {'maxDD':>7}"
    )
    for f in folds:
        net_te = basket_net.loc[f.test_start : f.test_end]
        bh_te = basket_bh.loc[f.test_start : f.test_end]
        m = _metrics(net_te)
        m_bh = _metrics(bh_te)
        m["shrp_BH"] = m_bh["sharpe"]
        m["test_start"] = f.test_start.isoformat()
        m["test_end"] = f.test_end.isoformat()
        m["n_days"] = float(len(net_te))
        fold_results.append(m)
        print(
            f"{f.name:<7} {f.test_start.date()!s:<13} {f.test_end.date()!s:<13} "
            f"{len(net_te):>5} {m['sharpe']:>9.3f} {m_bh['sharpe']:>8.3f} "
            f"{m['cagr']:>9.3f} {m['max_dd']:>7.3f}"
        )
    worst_fold = min(f["sharpe"] for f in fold_results)
    mean_fold = float(np.mean([f["sharpe"] for f in fold_results]))
    print(f"\n  *** WORST FOLD Sharpe = {worst_fold:.3f} ***   mean = {mean_fold:.3f}")

    # -------- 2x cost --------
    print("\n" + "-" * 78)
    print("2x cost sensitivity — same basket, cost = 10 bps per side")
    print("-" * 78)
    per_ticker_2x = {
        t: _strategy_returns(
            bars_by_t[t],
            vix,
            rv_window=21,
            threshold=0.0,
            lag=1,
            cost_bps=2 * headline_cost_bps,
        )
        for t in headline_tickers
    }
    basket_2x = _basket_returns(per_ticker_2x)
    print(f"  full-sample: {_metrics(basket_2x)}")
    folds_2x = _expanding_5fold(basket_2x)
    sharpes_2x = [_metrics(basket_2x.loc[f.test_start : f.test_end])["sharpe"] for f in folds_2x]
    print(f"  per-fold OOS Sharpe (2x cost): {[round(s, 3) for s in sharpes_2x]}")
    print(f"  worst fold @ 2x cost: {min(sharpes_2x):.3f}")

    # -------- parameter stability --------
    print("\n" + "-" * 78)
    print("Parameter stability — rv_window grid {15, 21, 30, 42}, full-sample basket")
    print("-" * 78)
    grid_results = []
    for w in [15, 21, 30, 42]:
        ptn = {
            t: _strategy_returns(
                bars_by_t[t],
                vix,
                rv_window=w,
                threshold=0.0,
                lag=1,
                cost_bps=headline_cost_bps,
            )
            for t in headline_tickers
        }
        b = _basket_returns(ptn)
        m = _metrics(b)
        folds_g = _expanding_5fold(b)
        oos_sharpes = [_metrics(b.loc[f.test_start : f.test_end])["sharpe"] for f in folds_g]
        grid_results.append((w, m["sharpe"], min(oos_sharpes), float(np.mean(oos_sharpes))))
        print(
            f"  rv_window={w:>3}  full={m['sharpe']:.3f}  "
            f"5-fold worst={min(oos_sharpes):.3f}  mean={np.mean(oos_sharpes):.3f}"
        )

    # -------- regime decomposition --------
    print("\n" + "-" * 78)
    print("Regime decomposition (basket headline VRP run)")
    print("-" * 78)
    regs = _regime_metrics(basket_net)
    regs_bh = _regime_metrics(basket_bh)
    print(
        f"{'regime':<18} {'days':>5} {'shrp_VRP':>9} {'shrp_BH':>8} {'cagr_VRP':>9} {'cagr_BH':>8}"
    )
    for name in _REGIMES:
        v = regs[name]
        b = regs_bh[name]
        print(
            f"{name:<18} {int(v.get('n_days', 0)):>5} "
            f"{v.get('sharpe', float('nan')):>9.3f} {b.get('sharpe', float('nan')):>8.3f} "
            f"{v.get('cagr', float('nan')):>9.3f} {b.get('cagr', float('nan')):>8.3f}"
        )

    # -------- correlation matrix with existing strategies --------
    print("\n" + "-" * 78)
    print("Correlation matrix vs incumbents (daily returns on SPY, 2000-01 -> 2026-06)")
    print("-" * 78)
    from quant.strategy.bb_reversion import BBReversion
    from quant.strategy.sma_crossover import SmaCrossover

    spy = bars_by_t["SPY"]
    corr_window = spy["ts"] >= pd.Timestamp("2000-01-01", tz="UTC")
    spy_w = spy.loc[corr_window].reset_index(drop=True)

    # NB: TrendFollowing is a PortfolioStrategy (multi-asset target-weight),
    # so its equity curve on a single ticker is not directly comparable.
    # SmaCrossover (single-asset trend proxy) + BBReversion (counter-trend)
    # + buy_and_hold cover the main behavioural axes already in main.
    incumbents: dict[str, pd.Series] = {}
    for name, strat in [
        ("vrp_timing", VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)),
        ("sma_crossover_20_50", SmaCrossover(fast=20, slow=50)),
        ("sma_crossover_50_200", SmaCrossover(fast=50, slow=200)),
        ("bb_reversion", BBReversion(bb_window=20, trend_window=200, max_hold=10)),
        ("buy_and_hold", None),
    ]:
        if strat is None:
            r = _buy_and_hold(spy_w)
        else:
            sig = strat.signals(spy_w)
            ent = sig.long_entries.to_numpy()
            exi = sig.long_exits.to_numpy()
            state = np.zeros(len(spy_w))
            held = 0.0
            for i in range(len(spy_w)):
                if ent[i]:
                    held = 1.0
                elif exi[i]:
                    held = 0.0
                state[i] = held
            close = spy_w["close"].astype(float).to_numpy()
            px_ret = np.zeros(len(spy_w))
            px_ret[1:] = close[1:] / close[:-1] - 1.0
            pos_prev = np.r_[0.0, state[:-1]]
            r = pd.Series(pos_prev * px_ret, index=pd.DatetimeIndex(spy_w["ts"]))
        incumbents[name] = r

    corr_df = pd.concat(incumbents, axis=1).fillna(0.0)
    corr = corr_df.corr()
    print(corr.round(3).to_string())

    # -------- robustness: extra US ticker and non-US control --------
    print("\n" + "-" * 78)
    print("Robustness: VRP timing on DIA (extra US) and EFA (non-US control — should be weak)")
    print("-" * 78)
    for t in ["DIA", "EFA"]:
        r = _strategy_returns(
            bars_by_t[t],
            vix,
            rv_window=21,
            threshold=0.0,
            lag=1,
            cost_bps=headline_cost_bps,
        )
        bh = _buy_and_hold(bars_by_t[t])
        m, mb = _metrics(r), _metrics(bh)
        print(
            f"  {t:>5}: VRP Sharpe={m['sharpe']:.3f}  BH Sharpe={mb['sharpe']:.3f}  "
            f"VRP CAGR={m['cagr']:.3f}  BH CAGR={mb['cagr']:.3f}"
        )

    # -------- exposure fraction (frac of bars the underlying state is long) --
    spy_state_frac = []
    for t in headline_tickers:
        strat = VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)
        sig = strat.signals(bars_by_t[t])
        ent = sig.long_entries.to_numpy()
        exi = sig.long_exits.to_numpy()
        state = np.zeros(len(bars_by_t[t]))
        held = 0.0
        for i in range(len(bars_by_t[t])):
            if ent[i]:
                held = 1.0
            elif exi[i]:
                held = 0.0
            state[i] = held
        spy_state_frac.append(float(state.mean()))
    print("\nExposure fraction (frac of bars long):")
    for t, f in zip(headline_tickers, spy_state_frac, strict=True):
        print(f"  {t}: {f:.3f}")

    # -------- write structured JSON for the research note --------
    output = {
        "headline": {
            "cost_bps": headline_cost_bps,
            "rv_window": 21,
            "threshold": 0.0,
            "lag": 1,
            "basket": headline_tickers,
            "full_sample": _metrics(basket_net),
            "bh_full_sample": _metrics(basket_bh),
            "per_ticker": {t: _metrics(per_ticker_net[t]) for t in headline_tickers},
            "exposure_fraction": dict(zip(headline_tickers, spy_state_frac, strict=True)),
        },
        "split_70_30": {
            "train": {
                "range": [str(t0.date()), str(t1.date())],
                "vrp_sharpe": _metrics(train)["sharpe"],
                "bh_sharpe": _metrics(bh_train)["sharpe"],
            },
            "test": {
                "range": [str(t2.date()), str(t3.date())],
                "vrp_sharpe": _metrics(test)["sharpe"],
                "bh_sharpe": _metrics(bh_test)["sharpe"],
            },
        },
        "5_fold_expanding": {
            "folds": fold_results,
            "worst_fold_sharpe": worst_fold,
            "mean_fold_sharpe": mean_fold,
        },
        "cost_sensitivity_2x": {
            "cost_bps": 2 * headline_cost_bps,
            "full_sample": _metrics(basket_2x),
            "fold_sharpes": sharpes_2x,
            "worst_fold_sharpe": min(sharpes_2x),
        },
        "param_grid": [
            {"rv_window": w, "full_sharpe": fs, "worst_fold": wf, "mean_fold": mf}
            for w, fs, wf, mf in grid_results
        ],
        "regimes": {"vrp": regs, "buy_and_hold": regs_bh},
        "correlation": corr.round(3).to_dict(),
        "robustness": {
            "DIA": _metrics(
                _strategy_returns(
                    bars_by_t["DIA"],
                    vix,
                    rv_window=21,
                    threshold=0.0,
                    lag=1,
                    cost_bps=headline_cost_bps,
                )
            ),
            "EFA": _metrics(
                _strategy_returns(
                    bars_by_t["EFA"],
                    vix,
                    rv_window=21,
                    threshold=0.0,
                    lag=1,
                    cost_bps=headline_cost_bps,
                )
            ),
        },
    }
    out_path = DATA_DIR / "vrp_backtest_report.json"
    with out_path.open("w") as fh:
        json.dump(output, fh, default=str, indent=2)
    print(f"\n[wrote {out_path}]")


if __name__ == "__main__":
    main()
    sys.exit(0)
