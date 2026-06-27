"""Validation harness for ResidualMomentum on the PIT S&P 500 panel.

This is the *real* test of Blitz-Huij-Martens residual momentum: a
survivorship-free, point-in-time S&P 500 close panel (~400 members/day,
delistings included), not the mega-cap survivor universe on which it was first
rejected (branch agent/strategy-2026-06-26-residual-momentum).

Data: prebuilt PIT panel read directly from ``data/pit/close.parquet`` (close,
NaN-masked to index members) and ``membership.parquet``. The panel is NOT
committed (gitignored, ~13MB binary); it is reproducible via
``quant.data.universe.sp500_close_panel``. ``missing.txt`` lists 252 members
with no price (purged bankruptcies) — the panel covers ~80% of true historical
membership; names exiting the index are liquidated by the mask (NaN after exit)
at last price.

Market proxy = the panel's own equal-weight cross-sectional return (self-contained).

Runs the full routine.md battery:
  * audit_universe on the basket (survivorship WARN should now be ABSENT)
  * long-only top-fraction tilt on PortfolioEngine (US 5bps) + 2x cost
  * 70/30 IS/OOS and 5-fold expanding walk-forward, per-fold + worst fold
  * neighbouring-parameter stability sweep
  * regime decomposition (2008 GFC, 2020 COVID, 2022 hikes, 2023-25)
  * correlation vs cs_momentum AND vs plain 12-1 price momentum on the same panel
  * long-short residual spread (the cleaner beta-neutral academic object)

Usage::  uv run python research/residual_momentum_pit.py
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.backtest.portfolio_engine import PortfolioEngine
from quant.data.quality import audit_universe
from quant.strategy.residual_momentum import (
    ResidualMomentum,
    equal_weight_market_return,
)

warnings.filterwarnings("ignore")

# The PIT parquet lives in the main checkout (gitignored, not in the worktree).
PIT_DIR = Path("/Users/chizhang/Code/quant/data/pit")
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


def load_pit() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    close = pd.read_parquet(PIT_DIR / "close.parquet")
    membership = pd.read_parquet(PIT_DIR / "membership.parquet")
    missing = [x.strip() for x in (PIT_DIR / "missing.txt").read_text().splitlines() if x.strip()]
    # Normalize index to UTC daily timestamps (parquet carried a local tz).
    close.index = pd.to_datetime(close.index, utc=True)
    membership.index = pd.to_datetime(membership.index, utc=True)
    close = close.sort_index()
    membership = membership.reindex(index=close.index, columns=close.columns).fillna(False)
    return close, membership, missing


def clean_panel(close: pd.DataFrame, max_ret: float = 0.5) -> tuple[pd.DataFrame, int]:
    """Clip glitch daily returns and rebuild prices (preserving the NaN mask).

    The free PIT panel carries unadjusted-data artifacts on a handful of name-days
    (e.g. TIE +721229%/day, CFC +449900%/day — split/denominator glitches, not real
    S&P 500 moves). They corrupt both the rolling regression and the realized
    long-short PnL. We flag every name-day whose |daily simple return| exceeds
    ``max_ret`` (0.5 = the ``audit_bars`` bad-tick threshold), mask that close, and
    carry the last good price forward — anchoring to real price levels (so the
    realized return on that day is ~0 instead of a spurious +7000x/-99.99% round
    trip). The point-in-time NaN mask is preserved exactly. Returns
    ``(clean_close, n_clipped)``.
    """
    r = close.pct_change(fill_method=None)
    glitch = r.abs() > max_ret
    n_clipped = int(glitch.to_numpy().sum())
    clean = close.mask(glitch).ffill().where(close.notna())
    return clean, n_clipped


def run_audit(close: pd.DataFrame) -> None:
    """audit_universe on the PIT basket — survivorship WARN should be absent."""
    header("DATA QUALITY AUDIT (PIT basket — survivorship receipt)")
    # Build minimal OHLCV frames from each name's valid (non-NaN) closes. Keys
    # have no '.' so the per-symbol calendar check is skipped (733 names).
    frames: dict[str, pd.DataFrame] = {}
    for col in close.columns:
        s = close[col].dropna()
        if s.empty:
            continue
        # Keys must not contain '.' (audit_universe would try Symbol.parse).
        frames[str(col).replace(".", "_")] = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.to_numpy(),
                "high": s.to_numpy(),
                "low": s.to_numpy(),
                "close": s.to_numpy(),
                "volume": np.ones(len(s)),
            }
        )
    reports, universe = audit_universe(frames)
    worst = pd.Series([r.worst.value for r in reports]).value_counts().to_dict()
    print(f"per-symbol audit: {len(reports)} live names, worst-severity tally = {worst}")
    n_fail = sum(not r.ok for r in reports)
    print(f"FAIL series: {n_fail}")
    print("universe-level checks:")
    for c in universe:
        print(f"  [{c.severity.value.upper()}] {c.name}: {c.message}")
        if c.name == "survivorship":
            n_early = len(c.detail.get("early_enders", []))
            print(f"      -> {n_early} names terminate early (delistings present)")
    # JSON receipt for the basket-level survivorship + universe-size checks.
    print("\n--- universe checks to_dict() receipt ---")
    print(
        json.dumps(
            [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in universe
            ],
            indent=2,
        )
    )


# ------------------------------------------------------------------- equity / spread


def strat_equity(close: pd.DataFrame, strat: ResidualMomentum, fees_bps: float) -> pd.Series:
    eng = PortfolioEngine(fees_bps=fees_bps, periods_per_year=PPY)
    w = strat.target_weights(close)
    return eng.run(close, w).equity


def cs_momentum_equity(close: pd.DataFrame, fees_bps: float = COST_BPS) -> pd.Series:
    """Plain cross-sectional (price) momentum, top-frac long-only, same panel.

    Mirrors ResidualMomentum's ranking/holding machinery but on raw 12-1 price
    return instead of residual momentum — the head-to-head 'closet beta cousin'.
    """
    ret = close.pct_change(231, fill_method=None).shift(21)  # 12-1 month price momentum, causal
    count = close.notna().astype(int).cumsum()
    eligible = (count >= 300) & ret.notna() & close.notna()
    score = ret.where(eligible, np.nan)
    n_elig = eligible.sum(axis=1)
    k = np.maximum(1, np.floor(n_elig * 0.2).astype(int))
    ranks = score.rank(axis=1, ascending=False, method="first", numeric_only=True)
    chosen = ranks.le(k, axis=0).astype(float).where(eligible, 0.0)
    w = chosen.div(chosen.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    reb = np.arange(len(w)) % 21 == 0
    w = w.where(pd.Series(reb, index=w.index), np.nan).ffill().fillna(0.0)
    w = w.where(close.notna(), 0.0)
    eng = PortfolioEngine(fees_bps=fees_bps, periods_per_year=PPY)
    return eng.run(close, w).equity


def long_short_residual(close: pd.DataFrame, strat: ResidualMomentum) -> pd.Series:
    """Daily beta-neutral long-short residual-momentum spread (top minus bottom)."""
    score = strat.signal(close)
    count = close.notna().astype(int).cumsum()
    eligible = (count >= strat.min_history) & score.notna() & close.notna()
    score = score.where(eligible, np.nan)
    n_elig = eligible.sum(axis=1)
    k = np.maximum(1, np.floor(n_elig * strat.top_frac).astype(int))
    rank_hi = score.rank(axis=1, ascending=False, method="first", numeric_only=True)
    rank_lo = score.rank(axis=1, ascending=True, method="first", numeric_only=True)
    longs = rank_hi.le(k, axis=0).where(eligible, False)
    shorts = rank_lo.le(k, axis=0).where(eligible, False)
    lw = longs.astype(float).div(longs.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    sw = shorts.astype(float).div(shorts.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = lw - sw
    reb = np.arange(len(w)) % strat.holding_period == 0
    w = w.where(pd.Series(reb, index=w.index), np.nan).ffill().fillna(0.0)
    w = w.where(close.notna(), 0.0)
    rets = (
        close.pct_change(fill_method=None).clip(-0.5, 0.5).fillna(0.0)
    )  # clip residual data glitches
    w_exec = w.shift(1).fillna(0.0)
    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (COST_BPS / 1e4)
    return (gross - cost).rename("ls_residual")


def long_short_price_momentum(close: pd.DataFrame) -> pd.Series:
    """Beta-neutral long-short PLAIN 12-1 price-momentum spread (for correlation)."""
    ret = close.pct_change(231, fill_method=None).shift(21)
    count = close.notna().astype(int).cumsum()
    eligible = (count >= 300) & ret.notna() & close.notna()
    score = ret.where(eligible, np.nan)
    n_elig = eligible.sum(axis=1)
    k = np.maximum(1, np.floor(n_elig * 0.2).astype(int))
    rank_hi = score.rank(axis=1, ascending=False, method="first", numeric_only=True)
    rank_lo = score.rank(axis=1, ascending=True, method="first", numeric_only=True)
    longs = rank_hi.le(k, axis=0).where(eligible, False)
    shorts = rank_lo.le(k, axis=0).where(eligible, False)
    lw = longs.astype(float).div(longs.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    sw = shorts.astype(float).div(shorts.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = lw - sw
    reb = np.arange(len(w)) % 21 == 0
    w = w.where(pd.Series(reb, index=w.index), np.nan).ffill().fillna(0.0)
    w = w.where(close.notna(), 0.0)
    rets = (
        close.pct_change(fill_method=None).clip(-0.5, 0.5).fillna(0.0)
    )  # clip residual data glitches
    w_exec = w.shift(1).fillna(0.0)
    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    return (gross - turnover * (COST_BPS / 1e4)).rename("ls_price_mom")


# ----------------------------------------------------------------------- reporting


def live(rets: pd.Series) -> pd.Series:
    r = rets.dropna()
    return r[r.ne(0).cumsum() > 0]


def folds_report(rets: pd.Series, label: str) -> tuple[float, float]:
    r = live(rets)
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
    header("LOAD PIT S&P 500 PANEL")
    close, _membership, missing = load_pit()
    valid_per_day = close.notna().sum(axis=1)
    print(
        f"panel: {close.shape[0]} bars x {close.shape[1]} tickers "
        f"({close.index[0].date()} → {close.index[-1].date()})"
    )
    print(
        f"valid members/day: mean={valid_per_day.mean():.0f} "
        f"min={valid_per_day.min()} max={valid_per_day.max()}"
    )
    print(f"purged (no price) members: {len(missing)} (panel ≈ 80% of true membership)")
    last_valid = close.apply(lambda s: s.last_valid_index())
    n_exit = int((last_valid < close.index.max() - pd.Timedelta(days=365)).sum())
    print(f"names terminating >1y before panel end (delistings): {n_exit}")

    close, n_clipped = clean_panel(close, max_ret=0.5)
    print(
        f"data hygiene: clipped {n_clipped} name-days with |daily return|>50% "
        f"(unadjusted-data glitches) and rebuilt prices"
    )

    run_audit(close)

    # The market we residualize on = equal-weight panel return (closet-beta benchmark).
    mkt_ret = equal_weight_market_return(close)

    base = ResidualMomentum(
        reg_window=252, formation=252, skip=21, top_frac=0.2, holding_period=21, min_history=300
    )

    # ---- headline long-only tilt --------------------------------------------
    header("HEADLINE — long-only residual-momentum tilt (PIT basket, US 5bps)")
    eq = strat_equity(close, base, COST_BPS)
    rets = eq.pct_change().fillna(0.0)
    rl = live(rets)
    print(
        f"full-sample: Sharpe={sharpe(rl):.2f}  "
        f"CAGR={(eq.dropna().iloc[-1] / eq.dropna().iloc[0]) ** (PPY / len(rl)) - 1:.2%}  "
        f"MaxDD={maxdd(eq):.2%}"
    )
    cut = int(len(rl) * 0.7)
    print(
        f"70/30 split: IS Sharpe={sharpe(rl.iloc[:cut]):.2f}  "
        f"OOS Sharpe={sharpe(rl.iloc[cut:]):.2f}  "
        f"(OOS {rl.index[cut].date()}→{rl.index[-1].date()})"
    )
    folds_report(rets, "long-only 5bps")

    eq2 = strat_equity(close, base, COST_BPS * 2)
    r2 = live(eq2.pct_change().fillna(0.0))
    print(f"\n2x cost (10bps): full Sharpe={sharpe(r2):.2f}  (vs {sharpe(rl):.2f} at 5bps)")
    folds_report(eq2.pct_change().fillna(0.0), "long-only 10bps (2x)")
    regimes(eq, rets, "long-only 5bps")

    # ---- long-short residual spread -----------------------------------------
    header("LONG-SHORT residual spread (beta-neutral academic object)")
    ls = long_short_residual(close, base)
    ls_l = live(ls)
    ls_eq = (1 + ls_l).cumprod()
    print(
        f"full-sample: Sharpe={sharpe(ls_l):.2f}  ann_ret={ls_l.mean() * PPY:.2%}  "
        f"MaxDD={maxdd(ls_eq):.2%}"
    )
    cut = int(len(ls_l) * 0.7)
    print(f"70/30 split: IS={sharpe(ls_l.iloc[:cut]):.2f}  OOS={sharpe(ls_l.iloc[cut:]):.2f}")
    folds_report(ls, "long-short 5bps")
    regimes(ls_eq, ls_l, "long-short 5bps")

    # ---- parameter stability ------------------------------------------------
    header("PARAMETER STABILITY (neighbouring configs)")
    # LS spread is fully vectorized (no vectorbt) so the full neighbour grid is cheap.
    grid = []
    for rw in (189, 252, 315):
        for fm in (189, 252, 315):
            for tf in (0.1, 0.2, 0.3):
                s = ResidualMomentum(
                    reg_window=rw,
                    formation=fm,
                    skip=21,
                    top_frac=tf,
                    holding_period=21,
                    min_history=300,
                )
                lsr = live(long_short_residual(close, s))
                cls = int(len(lsr) * 0.7)
                n = len(lsr)
                edges = np.linspace(0, n, 6).astype(int)
                worst = min(sharpe(lsr.iloc[edges[i] : edges[i + 1]]) for i in range(5))
                grid.append(
                    {
                        "reg_w": rw,
                        "form": fm,
                        "top_f": tf,
                        "LS_full": round(sharpe(lsr), 2),
                        "LS_oos": round(sharpe(lsr.iloc[cls:]), 2),
                        "LS_worst_fold": round(worst, 2),
                    }
                )
    gdf = pd.DataFrame(grid)
    print(gdf.to_string(index=False))
    print(
        f"\nLS_full Sharpe across {len(gdf)} configs: "
        f"min={gdf.LS_full.min():.2f} max={gdf.LS_full.max():.2f} "
        f"mean={gdf.LS_full.mean():.2f}  (worst-fold min={gdf.LS_worst_fold.min():.2f})"
    )

    # ---- correlations -------------------------------------------------------
    header("CORRELATION vs cs_momentum, plain price momentum, and market")
    cs_eq = cs_momentum_equity(close, COST_BPS)
    cs_ret = cs_eq.pct_change().fillna(0.0)
    ls_pm = long_short_price_momentum(close)

    # long-only book correlations
    book = pd.DataFrame(
        {
            "resid_mom_LO": rets,
            "cs_momentum_LO": cs_ret,
            "equal_wt_market": mkt_ret.fillna(0.0),
        }
    ).dropna()
    book = book[book.ne(0).any(axis=1).cumsum() > 0]
    print("\nLong-only daily-return correlation matrix:")
    print(book.corr().round(3).to_string())

    # the headline diversification claim: residual LS vs plain price-mom LS
    ls_book = pd.DataFrame({"resid_LS": ls, "price_mom_LS": ls_pm}).dropna()
    ls_book = ls_book[ls_book.ne(0).any(axis=1).cumsum() > 0]
    corr_ls = float(ls_book.corr().iloc[0, 1])
    print(f"\nLong-short residual vs plain price-momentum spread corr: {corr_ls:.3f}")
    print(
        f"plain price-mom LS full Sharpe: {sharpe(live(ls_pm)):.2f}  "
        f"(residual LS: {sharpe(ls_l):.2f})"
    )

    # correlation of LO book vs cs_momentum specifically
    corr_cs = float(book[["resid_mom_LO", "cs_momentum_LO"]].corr().iloc[0, 1])
    corr_mkt = float(book[["resid_mom_LO", "equal_wt_market"]].corr().iloc[0, 1])
    print(f"\nresid_mom_LO corr vs cs_momentum_LO: {corr_cs:.3f}")
    print(f"resid_mom_LO corr vs market (closet-beta test): {corr_mkt:.3f}")

    header("VERDICT INPUTS")
    print(f"LO full Sharpe={sharpe(rl):.2f}  LO MaxDD={maxdd(eq):.2%}  LO corr_mkt={corr_mkt:.2f}")
    print(f"LS full Sharpe={sharpe(ls_l):.2f}  LS corr vs price-mom={corr_ls:.2f}")


if __name__ == "__main__":
    main()
