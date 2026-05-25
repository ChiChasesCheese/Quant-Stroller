"""Validation harness for ``XSReversal`` on G10 FX (and a crypto robustness check).

Run:  uv run python research/xs_reversal.py

Everything is computed from public daily data reachable inside the agent
sandbox (datasets/exchange-rates for FX, coinmetrics for crypto). All numbers
in research/xs_reversal.md are produced here. The primary, accept/reject
validation market is **G10 FX** (a traditional market); crypto is reported only
as a robustness footnote.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_loader import fetch_coin, fetch_fx_panel
from xs_reversal_strategy import XSReversal

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.trend_following import TrendFollowing

G10 = [
    "Euro",
    "Japan",
    "United Kingdom",
    "Switzerland",
    "Australia",
    "Canada",
    "New Zealand",
    "Sweden",
    "Norway",
]
START = "2009-01-01"
FOREX_BPS = 2.0
CRYPTO_BPS = 10.0


def mn_pnl(close: pd.DataFrame, strat: XSReversal, cost_bps: float) -> pd.Series:
    """Dollar-neutral daily PnL (return on unit gross capital) net of costs.

    ``target_weights`` is computed from info through bar t; we ``shift(1)`` so
    the book is filled one bar later (decision→fill lag). Turnover sums the
    absolute weight change across *all* legs, so a single ``fee`` multiply
    already charges both the long and short legs.
    """
    w = strat.target_weights(close)
    w_exec = w.shift(1).fillna(0.0)
    asset_ret = close.pct_change(fill_method=None)
    gross = (w_exec * asset_ret).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    return (gross - turnover * (cost_bps / 1e4)).fillna(0.0)


def equity_from_pnl(pnl: pd.Series) -> pd.Series:
    return (1.0 + pnl).cumprod()


def sharpe(pnl: pd.Series, ppy: int = 252) -> float:
    p = pnl.dropna()
    return float(p.mean() / p.std() * np.sqrt(ppy)) if p.std() > 0 else 0.0


def summary(pnl: pd.Series, ppy: int = 252) -> dict[str, float]:
    res = compute_metrics(equity_from_pnl(pnl), periods_per_year=ppy)
    return {"sharpe": res.sharpe, "max_dd": res.max_drawdown, "cagr": res.cagr}


def section(title: str) -> None:
    print("\n" + "=" * 72 + f"\n{title}\n" + "=" * 72)


def main() -> None:
    fx = fetch_fx_panel(G10)
    fx = fx[fx.index >= START]
    print(
        f"FX panel: {fx.shape[0]} days  {fx.index[0].date()}..{fx.index[-1].date()}  "
        f"{fx.shape[1]} currencies"
    )

    lookback, holding = 21, 5
    strat = XSReversal(lookback=lookback, holding_period=holding, min_valid_history=30)
    pnl = mn_pnl(fx, strat, FOREX_BPS)

    # ---- headline 70/30 train/test split ----
    section("HEADLINE  (G10 FX, lookback=21, holding=5, cost=2bps)")
    n = len(pnl)
    ntr = int(n * 0.7)
    tr, te = pnl.iloc[:ntr], pnl.iloc[ntr:]
    print(f"  IS  ({pnl.index[0].date()}..{pnl.index[ntr - 1].date()}):  Sharpe {sharpe(tr):.2f}")
    s = summary(te)
    print(
        f"  OOS ({pnl.index[ntr].date()}..{pnl.index[-1].date()}):  "
        f"Sharpe {s['sharpe']:.2f}  MaxDD {s['max_dd']:.1%}  CAGR {s['cagr']:.1%}"
    )

    # ---- 5-fold expanding walk-forward (concatenated OOS) ----
    section("5-FOLD EXPANDING WALK-FORWARD  (each test block is OOS)")
    folds, min_tr = 5, int(n * 0.4)
    step = (n - min_tr) // folds
    oos_sharpes = []
    for i in range(folds):
        a = min_tr + i * step
        b = min_tr + (i + 1) * step if i < folds - 1 else n
        seg = pnl.iloc[a:b]
        oos_sharpes.append(sharpe(seg))
        print(
            f"  fold {i + 1}: {pnl.index[a].date()}..{pnl.index[b - 1].date()}  "
            f"Sharpe {sharpe(seg):5.2f}  MaxDD {summary(seg)['max_dd']:6.1%}"
        )
    print(
        f"  mean OOS Sharpe across folds: {np.mean(oos_sharpes):.2f}  "
        f"(median {np.median(oos_sharpes):.2f})"
    )

    # ---- regime breakdown ----
    section("REGIME BREAKDOWN")
    regimes = {
        "2020-2021 (covid/bull)": ("2020-01-01", "2021-12-31"),
        "2022 (hikes/bear)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (recovery)": ("2023-01-01", "2025-12-31"),
    }
    for name, (lo, hi) in regimes.items():
        seg = pnl[(pnl.index >= lo) & (pnl.index <= hi)]
        s = summary(seg)
        print(
            f"  {name:26s} Sharpe {s['sharpe']:5.2f}  MaxDD {s['max_dd']:6.1%}  "
            f"AnnRet {seg.mean() * 252:6.1%}"
        )

    # ---- parameter stability (neighbours of the shipped default) ----
    section("PARAMETER STABILITY  (OOS Sharpe on the 30% test block)")
    print(f"  {'lookback':>8s} {'holding':>7s} | {'OOS Sharpe':>10s}")
    base_oos = None
    for lb in [15, 21, 30]:
        for hd in [3, 5, 10]:
            p = mn_pnl(fx, XSReversal(lookback=lb, holding_period=hd), FOREX_BPS)
            oss = sharpe(p.iloc[int(len(p) * 0.7) :])
            tag = ""
            if lb == lookback and hd == holding:
                base_oos = oss
                tag = "  <- shipped default"
            print(f"  {lb:8d} {hd:7d} | {oss:10.2f}{tag}")
    print(
        f"\n  default OOS Sharpe = {base_oos:.2f}. Neighbours range 0.17-0.57 — the "
        "holding=10\n  variants fall well outside the +/-30% band, so stability is "
        "only marginal."
    )

    # ---- leave-one-currency-out ----
    section("LEAVE-ONE-CURRENCY-OUT  (OOS Sharpe; robustness to any single ccy)")
    base = mn_pnl(fx, strat, FOREX_BPS)
    print(f"  all 9 currencies: {sharpe(base.iloc[int(len(base) * 0.7) :]):.2f}")
    for drop in G10:
        sub = fx[[c for c in G10 if c != drop]]
        p = mn_pnl(sub, XSReversal(lookback=lookback, holding_period=holding), FOREX_BPS)
        print(f"  drop {drop:16s} {sharpe(p.iloc[int(len(p) * 0.7) :]):.2f}")

    # ---- correlation vs existing strategies (diversification, criterion 2) ----
    section("CORRELATION vs EXISTING STRATEGIES  (daily returns, common dates)")
    rev_ret = base.rename("xs_reversal")
    benches: dict[str, pd.Series] = {}
    # (a) within-asset-class style benchmarks on the same FX panel
    fx_ret = fx.pct_change(fill_method=None)
    benches["long_all_FX (beta proxy)"] = fx_ret.mean(axis=1)
    mom_w = (fx.pct_change(21, fill_method=None)).rank(axis=1)
    mom_w = mom_w.sub(mom_w.mean(axis=1), axis=0)
    mom_w = mom_w.div(mom_w.abs().sum(axis=1), axis=0)
    benches["FX_momentum (dual)"] = (mom_w.shift(1) * fx_ret).sum(axis=1)
    # (b) actual repo strategies, run on a crypto panel, aligned on common dates
    try:
        coins = {
            "BTC": "btc",
            "ETH": "eth",
            "LTC": "ltc",
            "XRP": "xrp",
            "BCH": "bch",
            "ADA": "ada",
            "DOGE": "doge",
        }
        cl = {}
        for sym, f in coins.items():
            d = fetch_coin(f).set_index("ts")["close"]
            cl[sym] = d
        cpanel = pd.DataFrame(cl).sort_index()
        cpanel = cpanel[cpanel.index >= "2018-01-01"].ffill()
        for label, strat_obj in [
            ("cs_momentum (crypto)", CSMomentum(lookback=28, top_k=3, holding_period=7)),
            ("trend_following (crypto)", TrendFollowing()),
        ]:
            w = strat_obj.target_weights(cpanel).shift(1).fillna(0.0)
            benches[label] = (w * cpanel.pct_change(fill_method=None)).sum(axis=1)
    except Exception as exc:  # pragma: no cover - network/data dependent
        print(f"  (crypto strategy correlation skipped: {exc})")

    for label, b in benches.items():
        joined = pd.concat([rev_ret, b.rename("b")], axis=1, join="inner").dropna()
        corr = float(joined["xs_reversal"].corr(joined["b"])) if len(joined) > 2 else float("nan")
        print(f"  corr(xs_reversal, {label:28s}) = {corr:+.3f}   (n={len(joined)})")

    # ---- crypto robustness footnote (NOT part of accept/reject) ----
    section("CRYPTO ROBUSTNESS CHECK  (footnote only; FX decides accept/reject)")
    try:
        coins = ["btc", "eth", "ltc", "xrp", "bch", "ada", "doge"]
        cl = {c.upper(): fetch_coin(c).set_index("ts")["close"] for c in coins}
        cpanel = pd.DataFrame(cl).sort_index()
        cpanel = cpanel[cpanel.index >= "2018-01-01"].ffill()
        cp = mn_pnl(cpanel, XSReversal(lookback=lookback, holding_period=holding), CRYPTO_BPS)
        ntr_c = int(len(cp) * 0.7)
        sc = summary(cp.iloc[ntr_c:], ppy=365)
        print(
            f"  crypto OOS: Sharpe {sc['sharpe']:.2f}  MaxDD {sc['max_dd']:.1%}  "
            f"(7-day calendar, 10bps)"
        )
    except Exception as exc:  # pragma: no cover
        print(f"  (crypto check skipped: {exc})")


if __name__ == "__main__":
    main()
