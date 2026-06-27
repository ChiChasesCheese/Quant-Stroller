"""Research harness for cross-sectional 52-week-high momentum (George-Hwang 2004).

Run:  uv run python research/high52w_research.py

Does the full validation per routine.md:
  - cache-first load of a ~60-name liquid US large/mid-cap universe (market_data/)
  - audit_bars per symbol + audit_universe (JSON receipts)
  - long-only top-K tilt on PortfolioEngine (headline, shippable)
  - 70/30 split + 5-fold expanding walk-forward, per-fold Sharpe + worst fold
  - 1x and 2x transaction cost
  - >=3 neighbouring params (drift check)
  - regime decomposition (2008 / 2020-21 / 2022 / 2023-25)
  - correlation vs cs_momentum and a plain 12-1 momentum baseline
  - market-neutral long-short spread (isolates the anchor alpha, beta-removed)

Prints a report and dumps audit JSON. Pure read on market_data after first fetch.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.portfolio_engine import PortfolioEngine
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.quality import audit_bars, audit_universe
from quant.data.storage.csv_store import CsvBarStore
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.high52w import High52WMomentum

START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 26, tzinfo=UTC)
TD = 252  # trading days / year

# ~60 liquid US large/mid-cap single names, sector-diversified. Single stocks only
# (no ETFs) — a cross-sectional stock factor needs single-name dispersion. Many
# predate 2004; later listings (META'12, AVGO'09, MA'06) come in as leading NaN and
# are handled by the strategy's eligibility gate.
UNIVERSE = [
    # tech / comm
    "AAPL",
    "MSFT",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "ORCL",
    "CSCO",
    "INTC",
    "IBM",
    "QCOM",
    "TXN",
    "ADBE",
    "CRM",
    "AMD",
    "AVGO",
    # financials
    "JPM",
    "BAC",
    "WFC",
    "C",
    "GS",
    "MS",
    "AXP",
    "BLK",
    "USB",
    "SCHW",
    "MA",
    "V",
    # healthcare
    "JNJ",
    "PFE",
    "MRK",
    "ABT",
    "TMO",
    "UNH",
    "LLY",
    "BMY",
    "AMGN",
    "GILD",
    "MDT",
    # consumer
    "PG",
    "KO",
    "PEP",
    "WMT",
    "COST",
    "MO",
    "HD",
    "MCD",
    "NKE",
    "SBUX",
    "LOW",
    "TGT",
    "DIS",
    # industrials / energy
    "BA",
    "CAT",
    "HON",
    "UPS",
    "LMT",
    "DE",
    "XOM",
    "CVX",
]


def load_panel() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """Return (close, high) wide panels and the raw per-symbol frames."""
    store = CsvBarStore()
    frames: dict[str, pd.DataFrame] = {}
    for code in UNIVERSE:
        sym = Symbol.parse(f"us.stock.{code}")
        df = load_bars(sym, START, END, store=store)
        if df.empty:
            print(f"  !! empty: {code}")
            continue
        df = df.set_index(pd.to_datetime(df["ts"], utc=True)).sort_index()
        frames[f"us.stock.{code}"] = df.reset_index(drop=True).assign(ts=df.index)
    closes = {c.split(".")[-1]: f.set_index("ts")["close"] for c, f in frames.items()}
    highs = {c.split(".")[-1]: f.set_index("ts")["high"] for c, f in frames.items()}
    close = pd.DataFrame(closes).sort_index()
    high = pd.DataFrame(highs).sort_index()
    # Keep US trading days only (union of all assets' dates).
    return close, high, frames


def run_audit(frames: dict[str, pd.DataFrame]) -> dict[str, object]:
    receipts = {}
    fails = []
    for sym, df in frames.items():
        rep = audit_bars(
            df[["ts", "open", "high", "low", "close", "volume"]], symbol=Symbol.parse(sym)
        )
        receipts[sym] = rep.to_dict()
        if not rep.ok:
            fails.append(sym)
    _reps, uni = audit_universe(
        {s: df[["ts", "open", "high", "low", "close", "volume"]] for s, df in frames.items()}
    )
    universe_checks = [
        {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
        for c in uni
    ]
    return {"per_symbol_fails": fails, "universe_checks": universe_checks, "receipts": receipts}


def sharpe(returns: pd.Series, ppy: int = TD) -> float:
    r = returns.dropna()
    if r.std() == 0 or len(r) < 2:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def max_dd(returns: pd.Series) -> float:
    eq = (1 + returns.fillna(0)).cumprod()
    return float((eq / eq.cummax() - 1).min())


def strat_returns(
    strat: High52WMomentum | CSMomentum,
    close: pd.DataFrame,
    high: pd.DataFrame | None,
    fees_bps: float,
    use_high: bool,
) -> pd.Series:
    """Daily return series of the long-only top-K tilt via PortfolioEngine."""
    if use_high and high is not None and isinstance(strat, High52WMomentum):
        w = strat.weights_from_high(high, close)
    else:
        w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=1_000_000.0, fees_bps=fees_bps, periods_per_year=TD)
    res = eng.run(close, w)
    return res.returns


def plain_momentum_weights(
    close: pd.DataFrame,
    top_k: int,
    hold: int,
    lookback: int = 252,
    skip: int = 21,
    min_hist: int = 252,
) -> pd.DataFrame:
    """Plain Jegadeesh-Titman 12-1 momentum: rank by close[t-skip]/close[t-lookback]-1."""
    mom = close.shift(skip) / close.shift(lookback) - 1.0
    count = close.notna().astype(int).cumsum()
    eligible = (count >= min_hist) & mom.notna()
    mom = mom.where(eligible, other=np.nan)
    ranks = mom.rank(axis=1, ascending=False, method="first", numeric_only=True)
    chosen = (ranks <= top_k).astype(float)
    row_sum = chosen.sum(axis=1).replace(0, np.nan)
    w = chosen.div(row_sum, axis=0).fillna(0.0)
    if hold > 1:
        mask = np.arange(len(w)) % hold == 0
        w = w.where(pd.Series(mask, index=w.index), other=np.nan).ffill().fillna(0.0)
    return w


def long_short_spread(
    ratio: pd.DataFrame,
    close: pd.DataFrame,
    q: float,
    hold: int,
    fees_bps: float,
    min_hist: int = 252,
) -> pd.Series:
    """Beta-neutral long-short: +1 on top quantile, -1 on bottom, daily net return."""
    count = close.notna().astype(int).cumsum()
    eligible = (count >= min_hist) & ratio.notna()
    r = ratio.where(eligible, other=np.nan)
    n_elig = r.notna().sum(axis=1)
    # rank ascending percentile per row
    pct = r.rank(axis=1, ascending=True, pct=True, method="first")
    long = (pct >= 1 - q).astype(float)
    short = (pct <= q).astype(float)
    long_w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    short_w = short.div(short.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = long_w - short_w
    w = w.where(n_elig.reindex(w.index) >= 10, other=0.0)  # need a real cross-section
    if hold > 1:
        mask = np.arange(len(w)) % hold == 0
        w = w.where(pd.Series(mask, index=w.index), other=np.nan).ffill().fillna(0.0)
    rets = close.ffill().pct_change().fillna(0.0)
    w_exec = w.shift(1).fillna(0.0)
    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fees_bps / 10_000.0)
    return (gross - cost).rename("ls_spread")


def folds(index: pd.DatetimeIndex, k: int = 5) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Expanding-window OOS test slices: split the timeline into k equal blocks,
    fold i tests on block i (i>=1), trained on blocks 0..i-1 (params are fixed, so
    'train' just means we never peek; the test windows are disjoint)."""
    n = len(index)
    bounds = [index[min(int(n * j / k), n - 1)] for j in range(k + 1)]
    return [(bounds[i], bounds[i + 1]) for i in range(1, k)]


def main() -> None:
    print("=" * 78)
    print("CROSS-SECTIONAL 52-WEEK-HIGH MOMENTUM — George-Hwang (2004)")
    print("=" * 78)
    close, high, frames = load_panel()
    print(
        f"\nUniverse: {close.shape[1]} names, {close.shape[0]} bars, "
        f"{close.index.min().date()} -> {close.index.max().date()}"
    )

    # ---- DATA AUDIT ----
    audit = run_audit(frames)
    print(f"\n[AUDIT] per-symbol FAILs: {audit['per_symbol_fails'] or 'none'}")
    for c in audit["universe_checks"]:  # type: ignore[union-attr]
        print(f"  universe.{c['name']}: {c['severity'].upper()} — {c['message']}")
    with open("research/high52w_audit.json", "w") as fh:
        json.dump(audit, fh, indent=2, default=str)
    print("  (full audit JSON -> research/high52w_audit.json)")
    if audit["per_symbol_fails"]:
        print("ABORT: data FAILs present.")
        return

    # ---- HEADLINE strategy (high-based, default params) ----
    base = High52WMomentum(window=252, top_k=10, holding_period=21)
    ret_1x = strat_returns(base, close, high, fees_bps=5.0, use_high=True)
    ret_2x = strat_returns(base, close, high, fees_bps=10.0, use_high=True)
    print("\n[HEADLINE long-only top-10, monthly, high-based ratio]")
    print(
        f"  full-sample 5bps : Sharpe {sharpe(ret_1x):.2f}  MaxDD {max_dd(ret_1x):.1%}  "
        f"CAGR {((1 + ret_1x).prod() ** (TD / len(ret_1x)) - 1):.1%}"
    )
    print(f"  full-sample 10bps: Sharpe {sharpe(ret_2x):.2f}  MaxDD {max_dd(ret_2x):.1%}")

    # close-based equivalence check
    ret_close = strat_returns(base, close, high, fees_bps=5.0, use_high=False)
    rho_hc = ret_1x.corr(ret_close)
    print(f"  high-based vs close-based daily-return corr: {rho_hc:.4f}")

    # ---- 70/30 SPLIT ----
    n = len(ret_1x)
    split = ret_1x.index[int(n * 0.7)]
    tr, te = ret_1x[ret_1x.index < split], ret_1x[ret_1x.index >= split]
    print(
        f"\n[70/30] train Sharpe {sharpe(tr):.2f} (->{split.date()}) | "
        f"test OOS Sharpe {sharpe(te):.2f}  MaxDD {max_dd(te):.1%}"
    )

    # ---- 5-FOLD EXPANDING WALK-FORWARD ----
    fold_sharpes = []
    print("\n[5-fold expanding WF — OOS Sharpe per fold]")
    for i, (lo, hi) in enumerate(folds(ret_1x.index, k=5), 1):
        seg = ret_1x[(ret_1x.index >= lo) & (ret_1x.index < hi)]
        s = sharpe(seg)
        fold_sharpes.append(s)
        print(f"  fold {i}: {lo.date()}->{hi.date()}  Sharpe {s:.2f}  MaxDD {max_dd(seg):.1%}")
    worst = min(fold_sharpes)
    print(f"  mean {np.mean(fold_sharpes):.2f} | WORST fold {worst:.2f}")

    # 2x cost folds
    fold_sharpes_2x = [
        sharpe(ret_2x[(ret_2x.index >= lo) & (ret_2x.index < hi)])
        for lo, hi in folds(ret_2x.index, k=5)
    ]
    print(
        f"  2x-cost folds: {[f'{s:.2f}' for s in fold_sharpes_2x]} | "
        f"worst {min(fold_sharpes_2x):.2f}"
    )

    # ---- PARAM STABILITY ----
    print("\n[Param stability — full-sample Sharpe, high-based, 5bps]")
    grid = [
        ("base k10 h21 w252", 252, 10, 21),
        ("k5  h21 w252", 252, 5, 21),
        ("k15 h21 w252", 252, 15, 21),
        ("k10 h21 w200", 200, 10, 21),
        ("k10 h21 w300", 300, 10, 21),
        ("k10 h63 w252", 252, 10, 63),
        ("k10 h5  w252", 252, 10, 5),
    ]
    base_sh = None
    for label, w, k, h in grid:
        s = sharpe(
            strat_returns(
                High52WMomentum(window=w, top_k=k, holding_period=h), close, high, 5.0, True
            )
        )
        if base_sh is None:
            base_sh = s
        drift = abs(s - base_sh) / abs(base_sh) if base_sh else 0
        print(f"  {label:18s} Sharpe {s:.2f}   drift {drift:+.0%}")

    # ---- REGIME DECOMPOSITION ----
    print("\n[Regime decomposition — high-based, 5bps]")
    regimes = {
        "GFC 2008-09": ("2007-10-01", "2009-06-30"),
        "Bull 2020-21": ("2020-01-01", "2021-12-31"),
        "Hike 2022": ("2022-01-01", "2022-12-31"),
        "2023-25": ("2023-01-01", "2026-06-26"),
    }
    for name, (s0, s1) in regimes.items():
        seg = ret_1x[
            (ret_1x.index >= pd.Timestamp(s0, tz="UTC"))
            & (ret_1x.index <= pd.Timestamp(s1, tz="UTC"))
        ]
        print(
            f"  {name:14s} Sharpe {sharpe(seg):+.2f}  MaxDD {max_dd(seg):.1%}  "
            f"ret {(1 + seg).prod() - 1:+.1%}"
        )

    # ---- BENCHMARKS + CORRELATION ----
    spy = load_bars(Symbol.parse("us.stock.SPY"), START, END, store=CsvBarStore())
    spy_ret = spy.set_index(pd.to_datetime(spy["ts"], utc=True))["close"].pct_change()
    spy_ret = spy_ret.reindex(ret_1x.index).fillna(0.0)

    # plain 12-1 momentum (long-only top-10 monthly) on same universe/engine
    pm_w = plain_momentum_weights(close, top_k=10, hold=21)
    pm_ret = PortfolioEngine(1_000_000.0, 5.0, TD).run(close, pm_w).returns
    # cs_momentum (existing strategy, its native 28d/top3/weekly) on same universe
    cs_ret = strat_returns(
        CSMomentum(lookback=28, top_k=10, holding_period=21), close, None, 5.0, False
    )

    print("\n[Benchmarks — full-sample, 5bps]")
    print(f"  high52w long-only : Sharpe {sharpe(ret_1x):.2f}")
    print(f"  plain 12-1 mom    : Sharpe {sharpe(pm_ret):.2f}")
    print(f"  cs_momentum(28d)  : Sharpe {sharpe(cs_ret):.2f}")
    print(f"  SPY buy&hold      : Sharpe {sharpe(spy_ret):.2f}")

    corr = pd.DataFrame(
        {"high52w": ret_1x, "plain_mom": pm_ret, "cs_momentum": cs_ret, "SPY": spy_ret}
    ).corr()
    print("\n[Correlation matrix — daily returns]")
    print(corr.round(3).to_string())
    print(f"\n  >>> high52w vs plain_mom corr  = {corr.loc['high52w', 'plain_mom']:.3f}")
    print(f"  >>> high52w vs cs_momentum corr = {corr.loc['high52w', 'cs_momentum']:.3f}")
    print(f"  >>> high52w vs SPY corr         = {corr.loc['high52w', 'SPY']:.3f}")

    # ---- LONG-SHORT SPREAD (beta-neutral anchor alpha) ----
    print("\n[Market-neutral long-short spread (top/bottom 30%, monthly)]")
    h52_ratio = base.ratio_from_high(high, close)
    ls_52 = long_short_spread(h52_ratio, close, q=0.3, hold=21, fees_bps=5.0)
    pm_signal = close.shift(21) / close.shift(252) - 1.0
    ls_pm = long_short_spread(pm_signal, close, q=0.3, hold=21, fees_bps=5.0)
    print(
        f"  52wh L/S   : Sharpe {sharpe(ls_52):.2f}  MaxDD {max_dd(ls_52):.1%}  "
        f"CAGR {((1 + ls_52).prod() ** (TD / len(ls_52)) - 1):+.1%}"
    )
    print(f"  plain L/S  : Sharpe {sharpe(ls_pm):.2f}  MaxDD {max_dd(ls_pm):.1%}")
    print(f"  L/S corr 52wh vs plain : {ls_52.corr(ls_pm):.3f}")
    print(f"  L/S 52wh vs SPY corr   : {ls_52.corr(spy_ret):.3f}")
    # LS folds
    ls_folds = [
        sharpe(ls_52[(ls_52.index >= lo) & (ls_52.index < hi)])
        for lo, hi in folds(ls_52.index, k=5)
    ]
    print(
        f"  52wh L/S 5-fold Sharpe : {[f'{s:.2f}' for s in ls_folds]} | worst {min(ls_folds):.2f}"
    )
    for name, (s0, s1) in regimes.items():
        seg = ls_52[
            (ls_52.index >= pd.Timestamp(s0, tz="UTC"))
            & (ls_52.index <= pd.Timestamp(s1, tz="UTC"))
        ]
        print(f"    L/S {name:14s} Sharpe {sharpe(seg):+.2f}")

    print("\n" + "=" * 78)
    print("DONE")


if __name__ == "__main__":
    main()
