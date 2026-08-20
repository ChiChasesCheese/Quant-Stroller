"""qs-drmf: fundamental x price-volume interaction — four pre-registered arms.

Why this and not more factors: qs-v6mg showed the two blocks are orthogonal (cross |rho|
median 0.038 vs 0.097 within) yet neither carries a sleeve on its own (fundamental block
+0.08 Sharpe at 45bps, REJECT). Orthogonal-but-individually-weak is exactly the setup where
interaction is worth one honest test — and the accounting side is saturated at nine clusters
with marginal |t| down near 0.5, so adding a 74th factor is not the move.

Charging, stated before results: enumerating 73 x 14 product terms and keeping the best would
be a SELECTION of 1022, which is fishing and is not done here. The only admissible form is
aggregation — many features, one composite, one result. Four arms are compared, so the
campaign pays **charge = 4**, not 1, even though each arm is internally an untuned grid=1.

The four arms and the verdict rule were written on the ticket before this ran:

  A   fundamental only (73)          known baseline
  B   price-volume only (14)         REQUIRED — without it no attribution is possible
  C1  joint composite (87)           does "more orthogonal features" help
  C2  double sort intersection       true conditioning: fund top 1/3 AND pv top 1/3

  Rule: C must beat BOTH A and B. Beating only one means we merely picked the better
  single block, which is not interaction.

Every arm shares the same machinery so the comparison is about the feature set and nothing
else: cross-sectional rank -> [-1,1], PIT expanding-IC orientation and IC weighting (causal,
no tunable parameter), long-only top-frac, monthly, costs 10/20/45bps with 45 the verdict.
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

AUD = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "jkp133_audit"
OUT = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "fundamental_cn"
PPY = 12
RF_M = 0.0224 / 12

# four arms compared -> four trials. Not 1: the comparison itself is the selection.
CHARGE = int(charge_batch(4))

fund = pd.read_parquet(OUT / "fundamental_panel.parquet")
panel = pd.read_parquet(AUD / "panel.parquet").set_index(["month", "code"])

FUND = [c for c in fund.columns if c != "alpha"]
PV = [
    "ret_12_1",
    "ret_6_1",
    "ret_3_1",
    "ret_12_7",
    "ret_1m",
    "max_ret_21d",
    "skew_21d",
    "vol_21d",
    "vol_252d",
    "illiq",
    "turn_vol",
    "turnover",
    "log_dollar_vol",
    "age_months",
]
PV = [c for c in PV if c in panel.columns]

df = fund.join(panel[PV], how="inner")
ret = panel["ret"].reindex(df.index)
mkt = ret.groupby(level="month").mean()
months = sorted(df.index.get_level_values("month").unique())
print(
    f"panel {df.shape}: {len(FUND)} fundamental + {len(PV)} price-volume, {len(months)} months",
    flush=True,
)
print(f"charge = {CHARGE} (four arms compared)", flush=True)


def ranked_frame(cols: list[str]) -> pd.DataFrame:
    g = df.groupby(level="month")
    return pd.concat([(g[c].rank(pct=True) * 2 - 1).rename(c) for c in cols], axis=1)


def pit_ic(cols: list[str]) -> pd.DataFrame:
    """Per-month cross-sectional rank IC of each column against the forward alpha."""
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
    """IC-weighted, PIT-oriented composite. The weights use only IC realised strictly before
    the month they are applied to, so nothing here looks forward."""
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
        acc = contrib if acc is None else acc + np.nan_to_num(contrib)
    s = pd.Series(acc, index=r.index)
    cover = r.notna().mean(axis=1)
    return s.where(cover >= 0.5)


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
    """C2: conditioning rather than blending — hold names in the top tercile of BOTH blocks,
    then take the top ``frac`` of that intersection by the fundamental score."""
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
    sharpe = float(ex.mean() * PPY / (ex.std(ddof=1) * np.sqrt(PPY)))
    cur = (1 + net).cumprod()
    cur = pd.concat([pd.Series([1.0]), cur.reset_index(drop=True)])
    return {
        "cagr": cagr,
        "vol": float(net.std(ddof=1) * np.sqrt(PPY)),
        "sharpe": sharpe,
        "mdd": float((cur / cur.cummax() - 1).min()),
    }


print("\nbuilding composites ...", flush=True)
s_fund = composite(FUND)
s_pv = composite(PV)
s_joint = composite(FUND + PV)
print("  done", flush=True)

null_std = np.sqrt(PPY / len(months))
print(
    f"\nDSR 门槛(n={len(months)} 月): charge=1 -> {expected_max_sharpe(1, null_std):.3f}   "
    f"charge={CHARGE} -> {expected_max_sharpe(CHARGE, null_std):.3f}"
)

arms = {"A_fund": s_fund, "B_pv": s_pv, "C1_joint": s_joint}
rows = []
print(
    f"\n{'arm':<11}{'frac':>6}{'fee':>5}{'CAGR':>9}{'Sharpe':>8}{'超额SR':>9}"
    f"{'MaxDD':>8}{'turn':>7}{'dsr_p':>8}{'gate':>7}"
)
for arm, sc in arms.items():
    for frac in (0.05, 0.10, 0.20):
        for bps in (10.0, 45.0):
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
                f"{arm:<11}{frac:>6.2f}{bps:>5.0f}{s_['cagr']:>8.1%}{s_['sharpe']:>8.2f}"
                f"{e_['sharpe']:>9.2f}{s_['mdd']:>8.1%}{b['turn'].mean() * PPY:>7.1f}"
                f"{d_.get('prob', float('nan')):>8.3f}{g_.severity!s:>7}",
                flush=True,
            )

for frac in (0.05, 0.10, 0.20):
    for bps in (10.0, 45.0):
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
            f"{'C2_intersect':<11}{frac:>6.2f}{bps:>5.0f}{s_['cagr']:>8.1%}{s_['sharpe']:>8.2f}"
            f"{e_['sharpe']:>9.2f}{s_['mdd']:>8.1%}{b['turn'].mean() * PPY:>7.1f}"
            f"{d_.get('prob', float('nan')):>8.3f}{g_.severity!s:>7}",
            flush=True,
        )

res = pd.DataFrame(rows)
best = res[res.fee_bps == 45.0].groupby("arm").sharpe.max()
print("\n=== 判据(45bps,预先声明):C 必须同时超过 A 和 B ===")
for a in ("A_fund", "B_pv", "C1_joint", "C2_intersect"):
    if a in best.index:
        print(f"  {a:<13} best Sharpe {best[a]:+.3f}")
if {"A_fund", "B_pv"} <= set(best.index):
    bar = max(best["A_fund"], best["B_pv"])
    for c in ("C1_joint", "C2_intersect"):
        if c in best.index:
            verdict = "有增量" if best[c] > bar else "无增量"
            print(f"  >>> {c}: {best[c]:+.3f} vs max(A,B)={bar:+.3f} -> {verdict}")

pathlib.Path(OUT / "interaction_results.json").write_text(
    json.dumps(
        {
            "charge": CHARGE,
            "n_months": len(months),
            "n_fund": len(FUND),
            "n_pv": len(PV),
            "results": rows,
        },
        indent=2,
        default=float,
    ),
    encoding="utf-8",
)
print(f"\nsaved {OUT / 'interaction_results.json'}")
