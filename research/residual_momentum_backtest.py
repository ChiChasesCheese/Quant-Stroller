"""Validation harness for ResidualMomentum (Blitz-Huij-Martens 2011).

US-equity anchor, ~74 liquid large/mid-caps + SPY as the market factor, daily
2004-2026 from the committed ``market_data/`` baseline (CsvBarStore, cache-first).

Runs the full routine.md battery:
  * audit_bars on every series + audit_universe on the basket (JSON receipt)
  * long-only top-fraction tilt on PortfolioEngine (US 5bps) + 2x cost
  * 70/30 IS/OOS and 5-fold expanding walk-forward, per-fold Sharpe + worst fold
  * neighbouring-parameter stability sweep
  * regime decomposition (2008 GFC, 2020 COVID, 2022 hikes, 2023-25)
  * correlation vs plain cs_momentum (the headline diversification claim) and SPY
  * long-short residual spread (the cleaner academic object) computed here

Usage::

    uv run python research/residual_momentum_backtest.py
"""

from __future__ import annotations

import json
import sys
import warnings
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.backtest.portfolio_engine import PortfolioEngine
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.quality import audit_universe
from quant.data.storage.csv_store import CsvBarStore
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.residual_momentum import ResidualMomentum

warnings.filterwarnings("ignore")

MARKET = "SPY"
UNIVERSE = [
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "META",
    "NVDA",
    "ORCL",
    "IBM",
    "CSCO",
    "INTC",
    "QCOM",
    "TXN",
    "ADBE",
    "CRM",
    "AMD",
    "ACN",
    "JPM",
    "BAC",
    "WFC",
    "C",
    "GS",
    "MS",
    "AXP",
    "USB",
    "PNC",
    "SCHW",
    "BLK",
    "SPGI",
    "V",
    "MA",
    "JNJ",
    "PFE",
    "MRK",
    "ABT",
    "BMY",
    "AMGN",
    "GILD",
    "TMO",
    "DHR",
    "MDT",
    "UNH",
    "LLY",
    "PG",
    "KO",
    "PEP",
    "WMT",
    "COST",
    "CL",
    "MO",
    "HD",
    "LOW",
    "MCD",
    "SBUX",
    "NKE",
    "DIS",
    "NFLX",
    "CAT",
    "BA",
    "HON",
    "UPS",
    "LMT",
    "RTX",
    "DE",
    "UNP",
    "XOM",
    "CVX",
    "COP",
    "SLB",
    "VZ",
    "T",
    "CMCSA",
    "DUK",
    "SO",
    "NEE",
]
START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 25, tzinfo=UTC)
PPY = 252
COST_BPS = 5.0


def header(t: str) -> None:
    print(f"\n{'=' * 80}\n{t}\n{'=' * 80}")


def sharpe(rets: pd.Series, ppy: int = PPY) -> float:
    r = rets.dropna()
    if len(r) < 5 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def maxdd(equity: pd.Series) -> float:
    eq = equity.dropna()
    if eq.empty:
        return 0.0
    return float(((eq / eq.cummax()) - 1.0).min())


# --------------------------------------------------------------------------- data


def load_panel() -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    store = CsvBarStore()
    frames: dict[str, pd.DataFrame] = {}
    for code in [MARKET, *UNIVERSE]:
        sym = Symbol.parse(f"us.stock.{code}")
        df = load_bars(sym, START, END, store=store)
        frames[str(sym)] = df
    closes = {c: frames[f"us.stock.{c}"].set_index("ts")["close"] for c in [MARKET, *UNIVERSE]}
    panel = pd.DataFrame(closes).sort_index()
    return panel, frames


def run_audit(frames: dict[str, pd.DataFrame]) -> bool:
    header("DATA QUALITY AUDIT (receipt for PR)")
    reports, universe = audit_universe(frames)
    any_fail = False
    worst_rows = []
    for rep in reports:
        worst_rows.append((rep.symbol, rep.worst.value, rep.n_bars, round(rep.span_years, 1)))
        if not rep.ok:
            any_fail = True
            print(f"FAIL {rep.symbol}:")
            print(rep.format())
    print(f"per-symbol audit: {len(reports)} series, any FAIL = {any_fail}")
    worst_counts = pd.Series([w for _, w, _, _ in worst_rows]).value_counts().to_dict()
    print(f"worst-severity tally across universe: {worst_counts}")
    print("universe-level checks:")
    for c in universe:
        print(f"  [{c.severity.value.upper()}] {c.name}: {c.message}")
    # JSON receipts for a representative spread (market + 3 names with varied history)
    print("\n--- audit_bars(...).to_dict() receipts (representative) ---")
    sample = {r.symbol: r for r in reports}
    for s in ["us.stock.SPY", "us.stock.AAPL", "us.stock.META", "us.stock.V"]:
        if s in sample:
            print(json.dumps(sample[s].to_dict(), indent=2, default=str))
    return not any_fail


# ------------------------------------------------------------------- equity curves


def strat_equity(close: pd.DataFrame, strat: object, fees_bps: float) -> pd.Series:
    eng = PortfolioEngine(fees_bps=fees_bps, periods_per_year=PPY)
    w = strat.target_weights(close)  # type: ignore[attr-defined]
    res = eng.run(close, w)
    return res.equity


def long_short_residual(close: pd.DataFrame, strat: ResidualMomentum) -> pd.Series:
    """Daily long-short residual-momentum spread return (top-frac minus bottom-frac).

    Beta-neutral academic object that the long-only PortfolioEngine can't express.
    Equal-weight long top quantile, short bottom quantile of the standardized
    residual score; hold over ``holding_period`` (forward fill weights); next-day
    asset returns; costs applied on weight turnover.
    """
    assets = [c for c in close.columns if c != strat.market_col]
    score = strat.signal(close)
    count = close[assets].notna().astype(int).cumsum()
    eligible = (count >= strat.min_history) & score.notna()
    score = score.where(eligible, other=np.nan)

    n_elig = eligible.sum(axis=1)
    k = np.maximum(1, np.floor(n_elig * strat.top_frac).astype(int))
    rank_hi = score.rank(axis=1, ascending=False, method="first", numeric_only=True)
    rank_lo = score.rank(axis=1, ascending=True, method="first", numeric_only=True)
    longs = rank_hi.le(k, axis=0).where(eligible, False)
    shorts = rank_lo.le(k, axis=0).where(eligible, False)

    lw = longs.astype(float).div(longs.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    sw = shorts.astype(float).div(shorts.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = lw - sw  # +1 gross long, -1 gross short, dollar-neutral

    if strat.holding_period > 1:
        reb = np.arange(len(w)) % strat.holding_period == 0
        w = w.where(pd.Series(reb, index=w.index), other=np.nan).ffill().fillna(0.0)

    rets = close[assets].pct_change().fillna(0.0)
    w_exec = w.shift(1).fillna(0.0)
    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (COST_BPS / 1e4)
    return (gross - cost).rename("ls_residual")


# ----------------------------------------------------------------------- reporting


def folds_report(rets: pd.Series, label: str) -> tuple[float, float]:
    """5-fold expanding-window per-fold Sharpe on a realized return series.

    ResidualMomentum fits *no* parameters in-sample (Blitz literature defaults),
    so weights are computed once on the full causal panel and the realized OOS
    return stream is partitioned into time folds — this measures time-period
    robustness, not overfit. Returns (mean_fold_sharpe, worst_fold_sharpe).
    """
    r = rets.dropna()
    r = r[r.ne(0).cumsum() > 0]  # drop the all-cash warmup head
    n = len(r)
    edges = np.linspace(0, n, 6).astype(int)
    rows, sharpes = [], []
    for i in range(5):
        a, b = edges[i], edges[i + 1]
        sub = r.iloc[a:b]
        s = sharpe(sub)
        sharpes.append(s)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": round(s, 2),
                "ann_ret": round(float(sub.mean() * PPY), 4),
            }
        )
    df = pd.DataFrame(rows).set_index("fold")
    worst = min(sharpes)
    print(f"\n[{label}] 5-fold expanding walk-forward:")
    print(df.to_string())
    print(
        f"  mean fold Sharpe={np.mean(sharpes):+.2f}  WORST fold={worst:+.2f}  "
        f"positive folds={sum(s > 0 for s in sharpes)}/5"
    )
    return float(np.mean(sharpes)), worst


def regimes(eq: pd.Series, rets: pd.Series, label: str) -> None:
    windows = {
        "2008 GFC": ("2008-01-01", "2009-06-30"),
        "2020 COVID": ("2020-01-01", "2020-12-31"),
        "2021 bull": ("2021-01-01", "2021-12-31"),
        "2022 hikes": ("2022-01-01", "2022-12-31"),
        "2023-25 recovery": ("2023-01-01", "2025-12-31"),
    }
    print(f"\n[{label}] regime decomposition:")
    rows = []
    for name, (s, e) in windows.items():
        ss, ee = pd.Timestamp(s, tz="UTC"), pd.Timestamp(e, tz="UTC")
        sub = rets[(rets.index >= ss) & (rets.index <= ee)]
        subeq = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            continue
        rows.append(
            {
                "regime": name,
                "sharpe": round(sharpe(sub), 2),
                "ann_ret": round(float(sub.mean() * PPY), 4),
                "max_dd": round(maxdd(subeq), 4),
            }
        )
    print(pd.DataFrame(rows).set_index("regime").to_string())


def main() -> None:
    header("LOAD UNIVERSE (CsvBarStore, cache-first)")
    panel, frames = load_panel()
    print(
        f"panel: {panel.shape[0]} bars x {panel.shape[1]} cols "
        f"({panel.index[0].date()} → {panel.index[-1].date()})"
    )
    print(f"universe: {len(UNIVERSE)} tradeable stocks + {MARKET} as market factor")

    if not run_audit(frames):
        print("\n*** DATA FAIL — aborting (see above) ***")
        return

    # ---- headline long-only tilt --------------------------------------------
    base = ResidualMomentum(
        market_col=MARKET,
        reg_window=252,
        formation=252,
        skip=21,
        top_frac=0.2,
        holding_period=21,
        min_history=300,
    )
    eq = strat_equity(panel, base, COST_BPS)
    rets = eq.pct_change().fillna(0.0)
    rets_live = rets[rets.ne(0).cumsum() > 0]

    header("HEADLINE — long-only residual-momentum tilt (basket, US 5bps)")
    print(
        f"full-sample: Sharpe={sharpe(rets_live):.2f}  CAGR="
        f"{(eq.dropna().iloc[-1] / eq.dropna().iloc[0]) ** (PPY / len(rets_live)) - 1:.2%}  "
        f"MaxDD={maxdd(eq):.2%}"
    )

    # 70/30 IS/OOS (no params fit in-sample → robustness, not selection)
    cut = int(len(rets_live) * 0.7)
    is_r, oos_r = rets_live.iloc[:cut], rets_live.iloc[cut:]
    print(
        f"70/30 split: IS Sharpe={sharpe(is_r):.2f}  OOS Sharpe={sharpe(oos_r):.2f}  "
        f"(OOS {oos_r.index[0].date()}→{oos_r.index[-1].date()})"
    )
    _mean_fold, worst_fold = folds_report(rets, "long-only 5bps")

    # 2x cost robustness
    eq2 = strat_equity(panel, base, COST_BPS * 2)
    r2 = eq2.pct_change().fillna(0.0)
    r2 = r2[r2.ne(0).cumsum() > 0]
    print(f"\n2x cost (10bps): full Sharpe={sharpe(r2):.2f}  (vs {sharpe(rets_live):.2f} at 5bps)")
    _, worst2 = folds_report(r2, "long-only 10bps (2x)")

    regimes(eq, rets, "long-only 5bps")

    # ---- long-short residual spread (academic object) -----------------------
    header("LONG-SHORT residual spread (beta-neutral, computed in harness)")
    ls = long_short_residual(panel, base)
    ls_live = ls[ls.ne(0).cumsum() > 0]
    ls_eq = (1 + ls_live).cumprod()
    print(
        f"full-sample: Sharpe={sharpe(ls_live):.2f}  ann_ret={ls_live.mean() * PPY:.2%}  "
        f"MaxDD={maxdd(ls_eq):.2%}"
    )
    folds_report(ls, "long-short 5bps")
    regimes(ls_eq, ls_live, "long-short 5bps")

    # ---- parameter stability ------------------------------------------------
    header("PARAMETER STABILITY (neighbouring configs, OOS-30% Sharpe)")
    grid = []
    for rw in (189, 252, 315):
        for fm in (189, 252, 315):
            for tf in (0.15, 0.2, 0.3):
                s = ResidualMomentum(
                    MARKET,
                    reg_window=rw,
                    formation=fm,
                    skip=21,
                    top_frac=tf,
                    holding_period=21,
                    min_history=300,
                )
                e = strat_equity(panel, s, COST_BPS)
                rr = e.pct_change().fillna(0.0)
                rr = rr[rr.ne(0).cumsum() > 0]
                c = int(len(rr) * 0.7)
                grid.append(
                    {
                        "reg_w": rw,
                        "form": fm,
                        "top_f": tf,
                        "oos_sharpe": round(sharpe(rr.iloc[c:]), 2),
                        "full_sharpe": round(sharpe(rr), 2),
                    }
                )
    gdf = pd.DataFrame(grid)
    print(gdf.to_string(index=False))
    oos_vals = gdf["oos_sharpe"]
    base_oos = float(
        gdf[(gdf.reg_w == 252) & (gdf.form == 252) & (gdf.top_f == 0.2)]["oos_sharpe"].iloc[0]
    )
    drift = (
        (oos_vals.max() - oos_vals.min()) / abs(oos_vals.mean())
        if oos_vals.mean()
        else float("inf")
    )
    print(
        f"\nbase(252/252/0.2) OOS Sharpe={base_oos:.2f}  grid OOS "
        f"min={oos_vals.min():.2f} mean={oos_vals.mean():.2f} max={oos_vals.max():.2f}  "
        f"spread={drift:.0%} of mean"
    )

    # ---- correlation vs the existing book -----------------------------------
    header("CORRELATION vs existing book (daily returns)")
    # plain cross-sectional PRICE momentum on the SAME universe (the whole point:
    # residual momentum should be the lower-correlation cousin of this).
    stock_panel = panel[UNIVERSE]
    csm = CSMomentum(lookback=231, top_k=15, holding_period=21, min_valid_history=300)
    csm_eq = strat_equity(stock_panel, csm, COST_BPS)
    spy_eq = panel[MARKET] / panel[MARKET].iloc[0]
    curves = {
        "residual_mom_LO": eq,
        "ls_residual": ls_eq.reindex(eq.index).ffill(),
        "cs_momentum": csm_eq,
        "SPY_bh": spy_eq,
    }
    cr = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).corr()
    print(cr.round(3).to_string())
    print(
        f"\n>>> corr(residual_mom_LO, cs_momentum) = {cr.loc['residual_mom_LO', 'cs_momentum']:.3f}"
    )
    print(f">>> corr(residual_mom_LO, SPY)         = {cr.loc['residual_mom_LO', 'SPY_bh']:.3f}")
    print(f">>> cs_momentum standalone Sharpe      = {sharpe(csm_eq.pct_change().fillna(0)):.2f}")

    header("VERDICT INPUTS")
    print(
        f"basket long-only: full Sharpe={sharpe(rets_live):.2f}  "
        f"OOS(30%)={sharpe(oos_r):.2f}  5-fold worst={worst_fold:+.2f}  "
        f"MaxDD={maxdd(eq):.2%}"
    )
    print(f"2x-cost worst fold={worst2:+.2f}")
    print(f"long-short: full Sharpe={sharpe(ls_live):.2f}")
    print(f"corr vs cs_momentum={cr.loc['residual_mom_LO', 'cs_momentum']:.3f}")


if __name__ == "__main__":
    main()
