"""qs-1nkf: making "buy last year's champion" robust — diversify, rebalance monthly, scale vol,
filter regime, residualize, learn a ranker, hedge beta. Pre-registered (see the bd ticket).

qs-bqsk showed the annual top-1/top-3 champion is a 2010s regime bet (1997-2009 top-1 -96%).
Momentum's documented failure modes are the targets here, not the video's parameters:
concentration (one name a year), slow rebalancing (annual), momentum crashes after market
rebounds (Daniel-Moskowitz 2016; vol scaling: Barroso & Santa-Clara 2015), and market beta
masquerading as alpha.

Arms (all fixed before the first run; S&P 500 PIT members, month-end decisions, the qs-bqsk
artifact-cleaned adjusted prices, 10 bp per side on turnover):
  A1 12-1 momentum, top 20 equal weight
  A2 A1 scaled to 15%/yr ex-ante vol (trailing 126d of A1's own daily returns), never levered
  A3 A1 only when SPY's month-end close > its 10-month average, else cash
  A4 residual momentum (12-1 SPY-residual return / its volatility), top 20
  A5 LightGBM ranker: 10 cross-sectionally ranked PIT features -> next-month return rank,
     retrained every January on all strictly-earlier labelled months (expanding window),
     fixed hyperparameters, top 20 by prediction
  H1 A1 and A5 hedged with -beta x SPY (beta = weight-averaged 252d stock betas, ex-ante)
Evaluation 2001-01 .. 2026-06 (all out of sample: the rules fit nothing, the model is walk-
forward): CAGR / vol / Sharpe / max drawdown / worst year, 2001-2009 vs 2010-2026, every
10-year window vs SPY, CAPM alpha and alpha on SPY + Fama-French MOM (is it just the known
factor?). The ``gate`` command then runs ``run_experiment`` per arm — whose OOS covers only the
sample's back half (qs-fdfw), which is why the full-history table above is the primary read.
No arm beat SPY on Sharpe or showed alpha, so the harness pass was not run; the 7 arms are
charged to the ledger with ``record_charge_only`` (family ``momentum_robust``, aliased into the
``xs_momentum`` lineage in ``config/family_aliases.json``).

Usage (fornax)::

    PYTHONPATH=src python research/momentum_robust_e2e.py study
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import annual_champion_e2e as champ

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "momentum_robust_results.json"
FAMILY = "momentum_robust"
TOP = 20
FEE = 10 / 1e4
VOL_TARGET = 0.15
START = "2001-01-01"
FEATURES = (
    "mom_12_1",
    "mom_6_1",
    "mom_3_1",
    "rev_1m",
    "vol_6m",
    "beta_12m",
    "resid_mom",
    "hi52",
    "max_ret_1m",
    "trend_200",
)
LGBM = dict(
    n_estimators=200,
    learning_rate=0.05,
    num_leaves=15,
    min_child_samples=200,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    verbose=-1,
    random_state=7,
)


# --------------------------------------------------------------------------- features


def daily_features(close: pd.DataFrame, spy: pd.Series) -> dict[str, pd.DataFrame]:
    """Each feature at day t uses prices up to t only."""
    r = close.pct_change(fill_method=None)
    rs = spy.pct_change().reindex(close.index)
    c = close
    f: dict[str, pd.DataFrame] = {
        "mom_12_1": c.shift(21) / c.shift(252) - 1.0,
        "mom_6_1": c.shift(21) / c.shift(126) - 1.0,
        "mom_3_1": c.shift(21) / c.shift(63) - 1.0,
        "rev_1m": c / c.shift(21) - 1.0,
        "vol_6m": r.rolling(126, min_periods=100).std() * np.sqrt(252),
        "hi52": c / c.rolling(252, min_periods=200).max(),
        "max_ret_1m": r.rolling(21, min_periods=15).max(),
        "trend_200": c / c.rolling(200, min_periods=150).mean() - 1.0,
    }
    mx = r.rolling(252, min_periods=200).mean()
    my = rs.rolling(252, min_periods=200).mean()
    cov = r.mul(rs, axis=0).rolling(252, min_periods=200).mean() - mx.mul(my, axis=0)
    var = (rs**2).rolling(252, min_periods=200).mean() - my**2
    beta = cov.div(var, axis=0)
    f["beta_12m"] = beta
    resid = r - beta.shift(1).mul(rs, axis=0)
    rsum = resid.rolling(231, min_periods=180).sum().shift(21)
    rstd = resid.rolling(231, min_periods=180).std().shift(21)
    f["resid_mom"] = rsum / rstd
    return f


def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby([idx.year, idx.month]).max().to_numpy())


# --------------------------------------------------------------------------- monthly engine


def monthly_frame(close: pd.DataFrame, member: pd.DataFrame, spy: pd.Series) -> dict[str, Any]:
    feats = daily_features(close, spy)
    me = month_ends(close.index)
    held = close.ffill(limit=25)  # a name that stops mid-month exits at its last print
    h = held.reindex(me)
    fwd = h.shift(-1) / h - 1.0  # fwd at me[i] = return realized over (me[i], me[i+1]]
    elig = member.reindex(me).astype(bool) & close.reindex(me).notna()
    xf = {k: v.reindex(me) for k, v in feats.items()}
    for k in ("mom_12_1", "beta_12m", "resid_mom", "vol_6m"):
        elig &= xf[k].notna()
    spy_me = spy.reindex(me, method="ffill")
    return {"me": me, "fwd": fwd, "elig": elig, "X": xf, "spy_me": spy_me, "feats": feats}


def top_n(score: pd.Series, elig: pd.Series, n: int = TOP) -> list[str]:
    s = score[elig & score.notna()]
    return list(s.sort_values(ascending=False).head(n).index)


def run_book(
    picks: dict[pd.Timestamp, list[str]],
    mf: dict[str, Any],
    scale: dict[pd.Timestamp, float] | None = None,
) -> pd.Series:
    """Monthly net returns: equal weight on the picks made at each month end, held one month."""
    fwd = mf["fwd"]
    out, prev_w = {}, pd.Series(dtype=float)
    for t, names in picks.items():
        k = 1.0 if scale is None else scale.get(t, 1.0)
        w = pd.Series(k / len(names), index=names) if names else pd.Series(dtype=float)
        gross = float((w * fwd.loc[t, w.index].fillna(0.0)).sum()) if len(w) else 0.0
        turn = float(w.sub(prev_w, fill_value=0.0).abs().sum())
        out[t] = gross - turn * FEE
        prev_w = w
    s = pd.Series(out).sort_index()
    s.index = [mf["me"][mf["me"].get_loc(t) + 1] for t in s.index]  # label by realization month
    return s


def lgbm_scores(mf: dict[str, Any]) -> dict[pd.Timestamp, pd.Series]:
    """Walk-forward: each January refit on all months whose label ended before the refit date."""
    import lightgbm as lgb

    me, fwd, elig, xf = mf["me"], mf["fwd"], mf["elig"], mf["X"]
    rank = {k: v.where(elig).rank(axis=1, pct=True) for k, v in xf.items()}
    y = fwd.where(elig).rank(axis=1, pct=True)
    long = pd.concat({k: v.stack() for k, v in rank.items()}, axis=1)
    long["y"] = y.stack()
    long = long.dropna()
    dates = long.index.get_level_values(0)
    scores: dict[pd.Timestamp, pd.Series] = {}
    model = None
    for t in me[me >= pd.Timestamp(START, tz=me.tz) - pd.Timedelta(days=40)]:
        if t.month == 12 or model is None:
            # labels realized by t: a month-end s is usable iff its next month-end <= t
            i = me.get_loc(t)
            usable = me[: max(i, 0)]  # s < t  ->  its label ends at me[j+1] <= t
            train = long[dates.isin(usable)]
            if len(train) > 5000:
                model = lgb.LGBMRegressor(**LGBM).fit(train[list(FEATURES)], train["y"])
        if model is None:
            continue
        row = pd.DataFrame({k: rank[k].loc[t] for k in FEATURES}).dropna()
        if len(row):
            scores[t] = pd.Series(model.predict(row[list(FEATURES)]), index=row.index)
    return scores


def stats(r: pd.Series, spy: pd.Series, mom: pd.Series | None) -> dict[str, Any]:
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = len(r) / 12
    out: dict[str, Any] = {
        "months": len(r),
        "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1),
        "vol": float(r.std() * np.sqrt(12)),
        "sharpe": float(r.mean() / r.std() * np.sqrt(12)),
        "maxdd": float((eq / eq.cummax() - 1).min()),
        "worst_year": float((1 + r).groupby(r.index.year).prod().sub(1).min()),
    }
    s = spy.reindex(r.index)
    for name, cols in (
        ("capm", [s]),
        ("capm_mom", [s, mom.reindex(r.index) if mom is not None else None]),
    ):
        if any(c is None for c in cols):
            continue
        xm = np.column_stack([np.ones(len(r))] + [c.to_numpy() for c in cols])
        ok = ~np.isnan(xm).any(axis=1)
        b, *_ = np.linalg.lstsq(xm[ok], r.to_numpy()[ok], rcond=None)
        res = r.to_numpy()[ok] - xm[ok] @ b
        cov = np.linalg.inv(xm[ok].T @ xm[ok]) * res.var(ddof=xm.shape[1])
        out[name] = {
            "alpha_ann": float(b[0] * 12),
            "alpha_t": float(b[0] / np.sqrt(cov[0, 0])),
            "betas": [round(float(x), 3) for x in b[1:]],
        }
    return out


def study() -> None:
    close, member, _ = champ.load()
    from quant.data.raw import raw_bars

    spy = raw_bars("US", "SPY", basis="adjusted").set_index("ts")["close"]
    spy.index = spy.index.tz_convert(close.index.tz) if close.index.tz else spy.index
    spy = spy.reindex(close.index).ffill()
    mf = monthly_frame(close, member, spy)
    me = mf["me"]
    dec = me[(me >= pd.Timestamp(START, tz=me.tz) - pd.Timedelta(days=40)) & (me < me[-1])]
    feat, elig = mf["X"], mf["elig"]
    books: dict[str, pd.Series] = {}

    pk1 = {t: top_n(feat["mom_12_1"].loc[t], elig.loc[t]) for t in dec}
    books["A1_mom12_1_top20"] = run_book(pk1, mf)

    # A2: ex-ante vol from A1's own daily returns (weights fixed within month)
    rd = close.pct_change(fill_method=None)
    a1_daily = pd.Series(0.0, index=close.index)
    for t, names in pk1.items():
        i = me.get_loc(t)
        nxt = me[i + 1]
        days = close.index[(close.index > t) & (close.index <= nxt)]
        a1_daily.loc[days] = rd.loc[days, names].mean(axis=1).fillna(0.0)
    vol = a1_daily.rolling(126, min_periods=100).std() * np.sqrt(252)
    scale = {
        t: float(min(1.0, VOL_TARGET / vol.loc[t]))
        if np.isfinite(vol.loc[t]) and vol.loc[t] > 0
        else 1.0
        for t in dec
    }
    books["A2_A1_volscaled"] = run_book(pk1, mf, scale)

    spy_me = mf["spy_me"]
    sma10 = spy_me.rolling(10, min_periods=10).mean()
    on = {t: bool(spy_me.loc[t] > sma10.loc[t]) for t in dec}
    books["A3_A1_trendfilter"] = run_book({t: (pk1[t] if on[t] else []) for t in dec}, mf)

    pk4 = {t: top_n(feat["resid_mom"].loc[t], elig.loc[t]) for t in dec}
    books["A4_resid_mom_top20"] = run_book(pk4, mf)

    sc = lgbm_scores(mf)
    pk5 = {
        t: list(sc[t].sort_values(ascending=False).head(TOP).index) if t in sc else [] for t in dec
    }
    books["A5_lgbm_top20"] = run_book(pk5, mf)

    spy_m = spy_me.pct_change().shift(-1).reindex(dec)
    spy_m.index = [me[me.get_loc(t) + 1] for t in spy_m.index]
    beta_me = mf["X"]["beta_12m"]
    for base, pk in (("A1", pk1), ("A5", pk5)):
        b = pd.Series(
            {
                me[me.get_loc(t) + 1]: float(beta_me.loc[t, pk[t]].mean()) if pk[t] else 0.0
                for t in dec
            }
        )
        books[f"H1_{base}_betahedged"] = (
            books[next(k for k in books if k.startswith(base))] - b * spy_m
        )
    books["SPY"] = spy_m

    mom = pd.read_csv(ROOT / "market_data" / "factors" / "MOM.csv", parse_dates=["date"])
    mom = mom.set_index(pd.DatetimeIndex(mom["date"]).tz_convert(None).to_period("M"))["ret"]

    def mom_for(r: pd.Series) -> pd.Series:
        return pd.Series(
            mom.reindex(r.index.tz_convert(None).to_period("M")).to_numpy(), index=r.index
        )

    res: dict[str, Any] = {"arms": {}, "windows": {}, "subperiods": {}}
    for k, r in books.items():
        r = r.dropna()
        res["arms"][k] = stats(r, spy_m, mom_for(r))
        res["subperiods"][k] = {
            lab: stats(r.loc[a:b], spy_m, mom_for(r.loc[a:b]))
            for lab, a, b in (("2001-2009", "2001", "2009"), ("2010-2026", "2010", "2026"))
        }
        yr = (1 + r).groupby(r.index.year).prod()
        res["windows"][k] = {
            f"{y}-{y + 9}": round(float(yr.loc[y : y + 9].prod()), 2)
            for y in range(2001, 2017)
            if len(yr.loc[y : y + 9]) == 10
        }
    spyw = res["windows"]["SPY"]
    for k, w in res["windows"].items():
        if k != "SPY":
            res["arms"][k]["windows_beat_spy"] = float(np.mean([w[x] > spyw[x] for x in w]))
            res["arms"][k]["window_median"] = float(np.median(list(w.values())))
    pd.DataFrame(books).to_parquet(OUT.with_suffix(".monthly.parquet"))
    OUT.write_text(json.dumps(res, indent=1, default=str))
    for k, a in res["arms"].items():
        sp = res["subperiods"][k]
        print(
            f"{k:22s} CAGR {a['cagr']:+.1%} vol {a['vol']:.0%} Sharpe {a['sharpe']:+.2f} "
            f"MaxDD {a['maxdd']:.0%} worstY {a['worst_year']:+.0%} | 01-09 {sp['2001-2009']['sharpe']:+.2f} "
            f"10-26 {sp['2010-2026']['sharpe']:+.2f} | CAPM a {a['capm']['alpha_ann']:+.1%} "
            f"(t {a['capm']['alpha_t']:+.1f}) b {a['capm']['betas'][0]} | +MOM a "
            f"{a.get('capm_mom', {}).get('alpha_ann', float('nan')):+.1%} (t "
            f"{a.get('capm_mom', {}).get('alpha_t', float('nan')):+.1f}) | 10y beat SPY "
            f"{a.get('windows_beat_spy', float('nan')):.0%}"
        )
    print(f"wrote {OUT}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["study"])
    a = ap.parse_args()
    if a.cmd == "study":
        study()


if __name__ == "__main__":
    main()
