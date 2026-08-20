"""qs-co3z step 3: the same four-arm interaction test, run on US data.

Identical machinery to research/fundamental_pv_interaction.py so a CN-vs-US difference is
about the market and not about two implementations. Three things change, all forced:

* cost tiers are the US ones we measured (1 / 3 / 10bps one-way), not A-share's 10/20/45 —
  copying the A-share tier would manufacture a US result by charging it Chinese frictions;
* the fundamental block is the 71-factor US set (EDGAR) rather than the 73-factor CN set;
* the price-volume block is 6 factors here vs 14 in CN, because the US panel is built from
  monthly bars — noted as a real difference in breadth, not papered over.

Arms and the verdict rule are the same and were fixed before running: A fundamental only,
B price-volume only, C1 joint composite, C2 double-sort intersection; C must beat BOTH
baselines. charge = 4 for the four-way comparison.
"""

import json
import pathlib
import sys

import numpy as np
import pandas as pd
from scipy import stats as st

sys.path.insert(0, "src")
from quant.experiment.battery import charge_batch
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import expected_max_sharpe

OUT = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "fundamental_us"
PPY = 12
RF_M = 0.0224 / 12
FEES = (1.0, 3.0, 10.0)  # US one-way all-in tiers we measured; 10bps is the verdict tier
CHARGE = int(charge_batch(4))

df = pd.read_parquet(OUT / "us_panel.parquet")
PV = [
    c
    for c in ("ret_1m", "ret_12_1", "ret_6_1", "ret_3_1", "vol_21d", "log_dollar_vol")
    if c in df.columns
]
FUND = [c for c in df.columns if c not in set(PV) | {"alpha", "ret"}]
ret = df["ret"]
mkt = ret.groupby(level="month").mean()
months = sorted(df.index.get_level_values("month").unique())
print(
    f"US panel {df.shape}: {len(FUND)} fundamental + {len(PV)} price-volume, "
    f"{len(months)} months ({months[0]}..{months[-1]})",
    flush=True,
)
print(f"charge = {CHARGE}", flush=True)


def ranked_frame(cols: list[str]) -> pd.DataFrame:
    g = df.groupby(level="month")
    return pd.concat([(g[c].rank(pct=True) * 2 - 1).rename(c) for c in cols], axis=1)


def pit_ic(cols: list[str]) -> pd.DataFrame:
    out = pd.DataFrame(index=pd.Index(months, name="month"), columns=cols, dtype=float)
    for m in months:
        sub = df.xs(m, level="month")
        a = sub["alpha"]
        for c in cols:
            v = sub[c]
            ok = v.notna() & a.notna()
            if ok.sum() >= 30:
                out.loc[m, c] = st.spearmanr(v[ok], a[ok]).statistic
    return out


def composite(cols: list[str]) -> pd.Series:
    r = ranked_frame(cols)
    ic = pit_ic(cols)
    mean_ic = ic.expanding(min_periods=12).mean().shift(1)
    sign = np.sign(mean_ic).replace(0.0, np.nan).ffill().fillna(1.0)
    absic = mean_ic.abs()
    wt = absic.div(absic.sum(axis=1), axis=0).fillna(0.0)
    mo = r.index.get_level_values("month")
    acc = None
    for c in cols:
        contrib = r[c].to_numpy() * sign[c].reindex(mo).to_numpy() * wt[c].reindex(mo).to_numpy()
        acc = np.nan_to_num(contrib) if acc is None else acc + np.nan_to_num(contrib)
    s = pd.Series(acc, index=r.index)
    return s.where(r.notna().mean(axis=1) >= 0.5)


def book(sc: pd.Series, frac: float, bps: float) -> pd.DataFrame:
    rows: list[dict] = []
    prev: dict[str, float] = {}
    for m, s in sc.groupby(level="month"):
        s = s.dropna()
        if len(s) < 50:
            continue
        k = max(10, round(len(s) * frac))
        picks = s.nlargest(k).index.get_level_values("code")
        w = {c: 1.0 / k for c in picks}
        turn = sum(abs(w.get(c, 0.0) - prev.get(c, 0.0)) for c in set(w) | set(prev))
        r = float(ret.loc[m].reindex(picks).fillna(0.0).mean())
        rows.append({"month": m, "net": r - turn * bps / 1e4, "turn": turn})
        prev = w
    return pd.DataFrame(rows).set_index("month")


def book_intersect(sf: pd.Series, sp: pd.Series, frac: float, bps: float) -> pd.DataFrame:
    rows: list[dict] = []
    prev: dict[str, float] = {}
    for m in months:
        try:
            f = sf.xs(m, level="month").dropna()
            p = sp.xs(m, level="month").dropna()
        except KeyError:
            continue
        common = f.index.intersection(p.index)
        if len(common) < 100:
            continue
        f, p = f.reindex(common), p.reindex(common)
        both = f.index[(f >= f.quantile(2 / 3)) & (p >= p.quantile(2 / 3))]
        if len(both) < 10:
            continue
        k = max(10, round(len(common) * frac))
        picks = f.reindex(both).nlargest(min(k, len(both))).index
        w = {c: 1.0 / len(picks) for c in picks}
        turn = sum(abs(w.get(c, 0.0) - prev.get(c, 0.0)) for c in set(w) | set(prev))
        r = float(ret.loc[m].reindex(picks).fillna(0.0).mean())
        rows.append({"month": m, "net": r - turn * bps / 1e4, "turn": turn})
        prev = w
    return pd.DataFrame(rows).set_index("month")


def stats(net: pd.Series) -> dict:
    cagr = float((1 + net).prod() ** (PPY / len(net)) - 1)
    ex = net - RF_M
    return {
        "cagr": cagr,
        "vol": float(net.std(ddof=1) * np.sqrt(PPY)),
        "sharpe": float(ex.mean() * PPY / (ex.std(ddof=1) * np.sqrt(PPY))),
    }


print("\nbuilding composites ...", flush=True)
s_fund, s_pv, s_joint = composite(FUND), composite(PV), composite(FUND + PV)
print("  done", flush=True)

null_std = np.sqrt(PPY / len(months))
print(
    f"\nDSR 门槛(n={len(months)} 月): charge=1 -> {expected_max_sharpe(1, null_std):.3f}   "
    f"charge={CHARGE} -> {expected_max_sharpe(CHARGE, null_std):.3f}"
)

rows = []
print(
    f"\n{'arm':<13}{'frac':>6}{'fee':>5}{'CAGR':>9}{'Sharpe':>8}{'超额SR':>9}{'turn':>7}"
    f"{'dsr_p':>8}{'gate':>7}"
)
for arm, sc in (("A_fund", s_fund), ("B_pv", s_pv), ("C1_joint", s_joint)):
    for frac in (0.05, 0.10, 0.20):
        for bps in FEES:
            b = book(sc, frac, bps)
            s_ = stats(b["net"])
            e_ = stats(b["net"] - mkt.reindex(b.index).fillna(0.0))
            g_ = deflated_sharpe_gate(b["net"], CHARGE, periods_per_year=PPY)
            d_ = g_.detail or {}
            rows.append(
                {
                    "arm": arm,
                    "frac": frac,
                    "fee_bps": bps,
                    **s_,
                    "excess_sharpe": e_["sharpe"],
                    "turn_ann": float(b["turn"].mean() * PPY),
                    "dsr_prob": d_.get("prob"),
                    "verdict": str(g_.severity),
                }
            )
            print(
                f"{arm:<13}{frac:>6.2f}{bps:>5.0f}{s_['cagr']:>8.1%}{s_['sharpe']:>8.2f}"
                f"{e_['sharpe']:>9.2f}{b['turn'].mean() * PPY:>7.1f}"
                f"{d_.get('prob', float('nan')):>8.3f}{g_.severity!s:>7}",
                flush=True,
            )

for frac in (0.05, 0.10, 0.20):
    for bps in FEES:
        b = book_intersect(s_fund, s_pv, frac, bps)
        if b.empty:
            continue
        s_ = stats(b["net"])
        e_ = stats(b["net"] - mkt.reindex(b.index).fillna(0.0))
        g_ = deflated_sharpe_gate(b["net"], CHARGE, periods_per_year=PPY)
        d_ = g_.detail or {}
        rows.append(
            {
                "arm": "C2_intersect",
                "frac": frac,
                "fee_bps": bps,
                **s_,
                "excess_sharpe": e_["sharpe"],
                "turn_ann": float(b["turn"].mean() * PPY),
                "dsr_prob": d_.get("prob"),
                "verdict": str(g_.severity),
            }
        )
        print(
            f"{'C2_intersect':<13}{frac:>6.2f}{bps:>5.0f}{s_['cagr']:>8.1%}{s_['sharpe']:>8.2f}"
            f"{e_['sharpe']:>9.2f}{b['turn'].mean() * PPY:>7.1f}"
            f"{d_.get('prob', float('nan')):>8.3f}{g_.severity!s:>7}",
            flush=True,
        )

res = pd.DataFrame(rows)
verdict_fee = FEES[-1]
best = res[res.fee_bps == verdict_fee].groupby("arm").sharpe.max()
print(f"\n=== 判据(@{verdict_fee:.0f}bps,预先声明):C 必须同时超过 A 和 B ===")
for a in ("A_fund", "B_pv", "C1_joint", "C2_intersect"):
    if a in best.index:
        print(f"  {a:<13} best Sharpe {best[a]:+.3f}")
if {"A_fund", "B_pv"} <= set(best.index):
    bar = max(best["A_fund"], best["B_pv"])
    for c in ("C1_joint", "C2_intersect"):
        if c in best.index:
            print(
                f"  >>> {c}: {best[c]:+.3f} vs max(A,B)={bar:+.3f} -> "
                f"{'有增量' if best[c] > bar else '无增量'}"
            )

# per-cluster single-factor IC, for the CN-vs-US dimension comparison
ic = pit_ic(FUND)
from quant.alpha.fundamental_us_specs import all_specs  # noqa: E402

cl = {s.name: s.cluster for s in all_specs()}
recs = []
for c in FUND:
    v = ic[c].dropna()
    if len(v) < 24:
        continue
    recs.append(
        {
            "factor": c,
            "cluster": cl.get(c, "Other"),
            "ic": v.mean(),
            "ic_t": v.mean() / v.std(ddof=1) * np.sqrt(len(v)),
        }
    )
icdf = pd.DataFrame(recs)
icdf.to_csv(OUT / "us_factor_ic.csv", index=False)
print("\n=== 美股单因子 IC 按 cluster (|t| 中位 / 最好) ===")
for k, sub in icdf.groupby("cluster"):
    b_ = sub.loc[sub.ic_t.abs().idxmax()]
    print(
        f"  {k:<15} n={len(sub):>2}  |t|中位 {sub.ic_t.abs().median():>5.2f}  "
        f"最好 {b_.factor}({b_.ic_t:+.2f})"
    )
print(f"\n|t|>2: {(icdf.ic_t.abs() > 2).sum()}/{len(icdf)}   |t|>3: {(icdf.ic_t.abs() > 3).sum()}")

pathlib.Path(OUT / "us_interaction_results.json").write_text(
    json.dumps(
        {
            "charge": CHARGE,
            "n_months": len(months),
            "n_fund": len(FUND),
            "n_pv": len(PV),
            "fees": list(FEES),
            "results": rows,
        },
        indent=2,
        default=float,
    ),
    encoding="utf-8",
)
print(f"\nsaved {OUT / 'us_interaction_results.json'}")
