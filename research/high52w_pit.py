"""PIT re-run: cross-sectional 52-week-high momentum (George & Hwang 2004).

This is the SURVIVORSHIP-FREE verdict. The narrow current-survivor run
(branch ``agent/strategy-2026-06-26-high52w``) rejected 52wh as "momentum in
disguise" (long-only Sharpe 0.59, 0.82 corr with plain momentum). George-Hwang's
claim is that the 52wh anchor *dominates* plain momentum precisely on a BROAD
universe — so the narrow run did not actually test the thesis. This harness
re-runs on the de-biased point-in-time S&P 500 panel.

Data: a prebuilt PIT-masked CLOSE panel (dates x 733 tickers), NaN when a name is
not an index member that day (~400-450 valid names/day). Index exits are already
liquidated by the mask (NaN after exit at last price). 252 true members have no
price (purged) -> panel covers ~80% of true membership (disclosed honestly).

Run:  uv run python research/high52w_pit.py

Reports: data audit (survivorship flag should now show delistings present),
long-only top-K tilt headline on PortfolioEngine, 70/30 + 5-fold WF (per-fold +
worst), 1x/2x cost, >=3 neighbouring params, regime decomposition (2008/2020/2022/
2023-25), correlation vs plain 12-1 momentum and cs_momentum on the SAME panel,
and the beta-neutral long-short spread (the GH anchor alpha). The gate: 52wh must
show INCREMENTAL value over plain momentum, else reject honestly.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.portfolio_engine import PortfolioEngine
from quant.data.quality import audit_universe
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.high52w import High52WMomentum

TD = 252  # trading days / year
PIT_DIR = Path("/Users/chizhang/Code/quant/data/pit")


# --------------------------------------------------------------------------- io
def load_pit() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Return (close, membership) UTC-indexed panels and the purged-name list."""
    close = pd.read_parquet(PIT_DIR / "close.parquet")
    member = pd.read_parquet(PIT_DIR / "membership.parquet")
    # Normalise the index to a UTC, midnight-floored DatetimeIndex.
    close.index = pd.to_datetime(close.index, utc=True).normalize()
    member.index = pd.to_datetime(member.index, utc=True).normalize()
    close = close.sort_index()
    member = member.reindex(close.index)[close.columns]
    missing_txt = (PIT_DIR / "missing.txt").read_text().split()
    return close, member, missing_txt


# ----------------------------------------------------------------------- audit
def run_audit(close: pd.DataFrame, member: pd.DataFrame) -> dict[str, object]:
    """audit_universe on per-name OHLCV frames synthesised from the close panel.

    The panel is close-only, so open/high/low are set to close and volume to a
    constant — that legitimately trips per-symbol OHLC/constant/staleness WARN/
    FAILs (artifact of close-only data, disclosed). The check we care about is
    the *universe-level* survivorship flag, which depends only on each frame's
    last valid ``ts`` — names that exit the index terminate early, so the flag
    should flip from WARN ("no series ends early") to OK ("delistings present").
    """
    # Sample 60 names to keep the audit fast; survivorship is a basket property.
    cols = list(close.columns[:60])
    frames: dict[str, pd.DataFrame] = {}
    for c in cols:
        s = close[c].dropna()
        if len(s) < 10:
            continue
        df = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.to_numpy(),
                "high": s.to_numpy(),
                "low": s.to_numpy(),
                "close": s.to_numpy(),
                "volume": 1.0,
            }
        ).reset_index(drop=True)
        frames[f"us.stock.{c}"] = df
    _reps, uni = audit_universe(frames)
    checks = [
        {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
        for c in uni
    ]
    # Whole-universe stats receipt.
    valid_per_day = close.notna().sum(axis=1)
    member_per_day = member.sum(axis=1)
    n_terminate_early = int(
        (close.notna().cumsum().iloc[-1] > 0).sum()  # ever present
        - close.notna().iloc[-50:].any().sum()
    )  # still present at end
    receipt = {
        "n_tickers_panel": int(close.shape[1]),
        "n_bars": int(close.shape[0]),
        "date_start": str(close.index.min().date()),
        "date_end": str(close.index.max().date()),
        "valid_names_per_day_mean": round(float(valid_per_day.mean()), 1),
        "member_names_per_day_mean": round(float(member_per_day.mean()), 1),
        "names_ever_present": int((close.notna().sum(axis=0) > 0).sum()),
        "names_terminated_before_end": n_terminate_early,
        "panel_coverage_note": "252 true members purged (no price) -> ~80% of membership",
    }
    return {"universe_checks": checks, "panel_receipt": receipt}


# ------------------------------------------------------------------- analytics
def sharpe(returns: pd.Series, ppy: int = TD) -> float:
    r = returns.dropna()
    if len(r) < 2 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def max_dd(returns: pd.Series) -> float:
    eq = (1 + returns.fillna(0)).cumprod()
    return float((eq / eq.cummax() - 1).min())


def cagr(returns: pd.Series) -> float:
    r = returns.dropna()
    if len(r) < 2:
        return 0.0
    return float((1 + r).prod() ** (TD / len(r)) - 1)


def long_only_returns(
    strat: High52WMomentum | CSMomentum, close: pd.DataFrame, fees_bps: float
) -> pd.Series:
    w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=1_000_000.0, fees_bps=fees_bps, periods_per_year=TD)
    return eng.run(close, w).returns


def plain_momentum_weights(
    close: pd.DataFrame,
    top_k: int,
    hold: int,
    lookback: int = 252,
    skip: int = 21,
    min_hist: int = 252,
) -> pd.DataFrame:
    """Jegadeesh-Titman 12-1: rank by close[t-skip]/close[t-lookback]-1, long top-K."""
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
    signal: pd.DataFrame,
    close: pd.DataFrame,
    q: float,
    hold: int,
    fees_bps: float,
    min_hist: int = 252,
    min_cross: int = 30,
) -> pd.Series:
    """Beta-neutral L/S: +1/N_top on top quantile, -1/N_bot on bottom; net daily return."""
    count = close.notna().astype(int).cumsum()
    eligible = (count >= min_hist) & signal.notna() & close.notna()
    r = signal.where(eligible, other=np.nan)
    n_elig = r.notna().sum(axis=1)
    pct = r.rank(axis=1, ascending=True, pct=True, method="first")
    long = (pct >= 1 - q).astype(float)
    short = (pct <= q).astype(float)
    long_w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    short_w = short.div(short.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = long_w - short_w
    w = w.where(n_elig.reindex(w.index) >= min_cross, other=0.0)
    if hold > 1:
        mask = np.arange(len(w)) % hold == 0
        w = w.where(pd.Series(mask, index=w.index), other=np.nan).ffill().fillna(0.0)
    # RAW pct_change (no ffill) so a re-entry NaN gap doesn't manufacture a jump,
    # then winsorise per-name daily returns at +/-30%. The panel close is not fully
    # split-adjusted; the bottom-30% "losers" are distressed names prone to
    # reverse-split spikes that otherwise drive a short leg to <-100% (negative
    # equity, -8000% MaxDD). Clipping is conservative for the short leg and removes
    # the data artifact without flattering the strategy.
    rets = close.pct_change().clip(-0.30, 0.30).fillna(0.0)
    w_exec = w.shift(1).fillna(0.0)
    gross = (w_exec * rets).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fees_bps / 10_000.0)
    return (gross - cost).rename("ls")


def folds(index: pd.DatetimeIndex, k: int = 5) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    n = len(index)
    bounds = [index[min(int(n * j / k), n - 1)] for j in range(k + 1)]
    return [(bounds[i], bounds[i + 1]) for i in range(1, k)]


def fold_report(ret: pd.Series, label: str) -> list[float]:
    sh = []
    print(f"\n[{label} — 5-fold expanding WF, OOS Sharpe per fold]")
    for i, (lo, hi) in enumerate(folds(ret.index, k=5), 1):
        seg = ret[(ret.index >= lo) & (ret.index < hi)]
        s = sharpe(seg)
        sh.append(s)
        print(f"  fold {i}: {lo.date()}->{hi.date()}  Sharpe {s:+.2f}  MaxDD {max_dd(seg):.1%}")
    print(f"  mean {np.mean(sh):+.2f} | WORST fold {min(sh):+.2f}")
    return sh


def regime_report(ret: pd.Series, label: str) -> None:
    regimes = {
        "GFC 2008-09": ("2007-10-01", "2009-06-30"),
        "Bull 2020-21": ("2020-01-01", "2021-12-31"),
        "Hike 2022": ("2022-01-01", "2022-12-31"),
        "2023-25": ("2023-01-01", "2026-12-31"),
    }
    print(f"\n[Regime decomposition — {label}]")
    for name, (s0, s1) in regimes.items():
        seg = ret[
            (ret.index >= pd.Timestamp(s0, tz="UTC")) & (ret.index <= pd.Timestamp(s1, tz="UTC"))
        ]
        print(
            f"  {name:14s} Sharpe {sharpe(seg):+.2f}  MaxDD {max_dd(seg):6.1%}  ret {(1 + seg).prod() - 1:+.1%}"
        )


# ------------------------------------------------------------------------ main
def main() -> None:
    print("=" * 80)
    print("PIT 52-WEEK-HIGH MOMENTUM — George-Hwang (2004) — survivorship-free re-run")
    print("=" * 80)
    close, member, missing = load_pit()
    print(
        f"\nPanel: {close.shape[1]} tickers, {close.shape[0]} bars, "
        f"{close.index.min().date()} -> {close.index.max().date()} | "
        f"~{close.notna().sum(axis=1).mean():.0f} valid names/day | {len(missing)} purged"
    )

    # ---- DATA AUDIT ----
    audit = run_audit(close, member)
    print("\n[AUDIT — universe-level]")
    for c in audit["universe_checks"]:  # type: ignore[union-attr]
        print(f"  universe.{c['name']}: {c['severity'].upper()} — {c['message'][:90]}")
    Path("research/high52w_pit_audit.json").write_text(json.dumps(audit, indent=2, default=str))
    print(f"  panel receipt: {audit['panel_receipt']}")
    print("  (full audit JSON -> research/high52w_pit_audit.json)")

    # ---- HEADLINE long-only top-K tilt (decile-ish of ~400 names) ----
    hold = 21
    base = High52WMomentum(window=252, top_k=50, holding_period=hold)
    ret_1x = long_only_returns(base, close, fees_bps=5.0)
    ret_2x = long_only_returns(base, close, fees_bps=10.0)
    print("\n[HEADLINE long-only top-50, monthly, close-based 52wh ratio]")
    print(
        f"  full 5bps : Sharpe {sharpe(ret_1x):.2f}  MaxDD {max_dd(ret_1x):.1%}  CAGR {cagr(ret_1x):.1%}"
    )
    print(
        f"  full 10bps: Sharpe {sharpe(ret_2x):.2f}  MaxDD {max_dd(ret_2x):.1%}  CAGR {cagr(ret_2x):.1%}"
    )

    # 70/30
    n = len(ret_1x)
    split = ret_1x.index[int(n * 0.7)]
    tr, te = ret_1x[ret_1x.index < split], ret_1x[ret_1x.index >= split]
    print(
        f"\n[70/30] train Sharpe {sharpe(tr):.2f} (->{split.date()}) | test OOS Sharpe {sharpe(te):.2f}  MaxDD {max_dd(te):.1%}"
    )
    lo_folds = fold_report(ret_1x, "long-only 5bps")
    lo_folds_2x = fold_report(ret_2x, "long-only 10bps (2x cost)")

    # ---- PARAM STABILITY ----
    print("\n[Param stability — full-sample long-only Sharpe, 5bps]")
    grid = [
        ("base k50 h21 w252", 252, 50, 21),
        ("k30 h21 w252", 252, 30, 21),
        ("k75 h21 w252", 252, 75, 21),
        ("k50 h21 w200", 200, 50, 21),
        ("k50 h21 w300", 300, 50, 21),
        ("k50 h63 w252", 252, 50, 63),
        ("k50 h10 w252", 252, 50, 10),
    ]
    base_sh = None
    for label, w, k, h in grid:
        s = sharpe(
            long_only_returns(High52WMomentum(window=w, top_k=k, holding_period=h), close, 5.0)
        )
        if base_sh is None:
            base_sh = s
        drift = abs(s - base_sh) / abs(base_sh) if base_sh else 0.0
        print(f"  {label:20s} Sharpe {s:.2f}   drift {drift:+.0%}")

    regime_report(ret_1x, "long-only top-50 5bps")

    # ---- BENCHMARKS + CORRELATION (same panel) ----
    # Broad EW market proxy from RAW pct_change (no ffill) to avoid re-entry-gap jumps.
    mkt = close.pct_change().mean(axis=1).rename("EW_market")
    pm_w = plain_momentum_weights(close, top_k=50, hold=hold)
    pm_ret = PortfolioEngine(1_000_000.0, 5.0, TD).run(close, pm_w).returns
    cs_ret = long_only_returns(CSMomentum(lookback=28, top_k=50, holding_period=hold), close, 5.0)
    print("\n[Benchmarks — full-sample long-only, 5bps, same PIT panel]")
    print(f"  high52w top-50   : Sharpe {sharpe(ret_1x):.2f}  CAGR {cagr(ret_1x):.1%}")
    print(f"  plain 12-1 mom   : Sharpe {sharpe(pm_ret):.2f}  CAGR {cagr(pm_ret):.1%}")
    print(f"  cs_momentum(28d) : Sharpe {sharpe(cs_ret):.2f}  CAGR {cagr(cs_ret):.1%}")
    print(f"  EW market proxy  : Sharpe {sharpe(mkt):.2f}  CAGR {cagr(mkt):.1%}")
    corr = pd.DataFrame(
        {"high52w": ret_1x, "plain_mom": pm_ret, "cs_momentum": cs_ret, "EW_mkt": mkt}
    ).corr()
    print("\n[Correlation matrix — long-only daily returns]")
    print(corr.round(3).to_string())
    print(f"\n  >>> high52w vs plain_mom    = {corr.loc['high52w', 'plain_mom']:.3f}")
    print(f"  >>> high52w vs cs_momentum  = {corr.loc['high52w', 'cs_momentum']:.3f}")
    print(f"  >>> high52w vs EW_market    = {corr.loc['high52w', 'EW_mkt']:.3f}")

    # ---- LONG-SHORT SPREADS (the GH anchor alpha, beta-neutral) ----
    print("\n" + "=" * 80)
    print("[Market-neutral LONG-SHORT spread (top/bottom 30%, monthly) — the GH thesis]")
    h52_sig = base.ratio_from_close(close)
    pm_sig = close.shift(21) / close.shift(252) - 1.0
    ls_52 = long_short_spread(h52_sig, close, q=0.3, hold=hold, fees_bps=5.0)
    ls_52_2x = long_short_spread(h52_sig, close, q=0.3, hold=hold, fees_bps=10.0)
    ls_pm = long_short_spread(pm_sig, close, q=0.3, hold=hold, fees_bps=5.0)
    print(
        f"  52wh  L/S 5bps : Sharpe {sharpe(ls_52):.2f}  MaxDD {max_dd(ls_52):.1%}  CAGR {cagr(ls_52):+.1%}"
    )
    print(f"  52wh  L/S 10bps: Sharpe {sharpe(ls_52_2x):.2f}  MaxDD {max_dd(ls_52_2x):.1%}")
    print(
        f"  plain L/S 5bps : Sharpe {sharpe(ls_pm):.2f}  MaxDD {max_dd(ls_pm):.1%}  CAGR {cagr(ls_pm):+.1%}"
    )
    print(f"  L/S corr 52wh vs plain : {ls_52.corr(ls_pm):.3f}")
    print(f"  L/S corr 52wh vs EWmkt : {ls_52.corr(mkt):.3f}")
    ls_folds = fold_report(ls_52, "52wh L/S 5bps")
    ls_folds_2x = fold_report(ls_52_2x, "52wh L/S 10bps (2x cost)")
    regime_report(ls_52, "52wh L/S 5bps")

    # Spread of spreads: does 52wh L/S beat plain L/S? (incremental value test)
    diff = (ls_52 - ls_pm).rename("52wh_minus_plain")
    print(
        f"\n[Incremental value: 52wh L/S minus plain L/S] mean ann {diff.mean() * TD:+.2%}  Sharpe-of-diff {sharpe(diff):+.2f}"
    )

    print("\n" + "=" * 80)
    print("SUMMARY")
    print(
        f"  long-only top-50: full Sharpe {sharpe(ret_1x):.2f} | 70/30 OOS {sharpe(te):.2f} | "
        f"WF worst {min(lo_folds):+.2f} | 2x worst {min(lo_folds_2x):+.2f}"
    )
    print(
        f"  long-short 30/30: full Sharpe {sharpe(ls_52):.2f} | WF worst {min(ls_folds):+.2f} | "
        f"2x worst {min(ls_folds_2x):+.2f}"
    )
    print(
        f"  corr vs plain_mom (LO) {corr.loc['high52w', 'plain_mom']:.2f} | "
        f"vs cs_momentum {corr.loc['high52w', 'cs_momentum']:.2f}"
    )
    print(
        f"  52wh beats plain? LO Sharpe {sharpe(ret_1x):.2f} vs {sharpe(pm_ret):.2f} | "
        f"L/S {sharpe(ls_52):.2f} vs {sharpe(ls_pm):.2f}"
    )
    print("=" * 80)


if __name__ == "__main__":
    main()
