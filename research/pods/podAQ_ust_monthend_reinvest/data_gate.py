"""Pod AQ data gate (0 trials, no ``run_experiment``, no book, NO returns read) -- is the
cash-flow schedule rebuilt from the Fiscal Data auction table right? (qs-2ytu.29)

The gate looks only at the auction table and the bond-session calendar. It never touches a
return, so it cannot leak anything about the dose-return relation the pod is about to test.

Checks (verdict rule fixed before the run):

A. **Maturity clustering** (the schedule anchor). Treasury's published cycles: since the 2008/09
   schedule changes the 2y / 5y / 7y notes mature on the last calendar day of a month and the
   3y / 10y / 20y / 30y on the 15th. ``A_ok``: in issues dated 2009->, >= 95 % of 2y / 5y / 7y
   tranches mature on a month-end and >= 95 % of 3y / 10y / 20y / 30y on the 15th.
B. **Coupon dates** vs the vendor's own ``first_int_payment_date``. ``B_ok``: the generated first
   coupon equals the vendor's on >= 90 % of tranches (odd first coupons are the expected miss).
C. **Outstanding** vs the vendor's ``currently_outstanding`` at reopenings (2008->): the
   per-CUSIP sum of earlier tranches, on ``offering_amt`` and on ``total_accepted``. Report-only
   (it tells how much SOMA add-ons the public-offering measure leaves out).
D. **Maturing principal** vs the vendor's ``est_pub_held_mat_by_type_amt`` (publicly held
   amount maturing on the issue date, 2008->), on month-end-cycle issue dates. Report-only.
E. **The dose series** (no returns): by era, the mean dose, the share of months with no window
   cash, the share whose month-end cash rolled into the next month, the coupon / principal split
   and which terms the window cash comes from.

Data verdict: ``SCHEDULE_OK`` iff A and B pass; otherwise the dose cannot be trusted and the
pod stops before any trial.

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAQ_ust_monthend_reinvest/data_gate.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cashflow as cfm  # noqa: E402

sp = cfm.sp
ERAS = [("1990-01", "1997-12"), ("1998-01", "2008-12"), ("2009-01", "2026-12")]
EOM_TERMS = (2, 5, 7)
MID_TERMS = (3, 10, 20, 30)


def _term_years(s: pd.Series) -> pd.Series:
    return s.str.extract(r"^\s*(\d+)-Year", expand=False).astype(float)


def check_a(auctions: pd.DataFrame) -> dict[str, Any]:
    a = sp.nominal_coupon_auctions(auctions)
    a["term_y"] = _term_years(a["original_security_term"])
    mat = pd.DatetimeIndex(a["maturity_date"]).tz_convert(None)
    a["eom"] = np.asarray(mat.is_month_end)
    a["d15"] = np.asarray(mat.day == 15)
    a["era"] = pd.cut(
        pd.DatetimeIndex(a["issue_date"]).year,
        [1978, 1989, 1997, 2008, 2027],
        labels=["1979-89", "1990-97", "1998-2008", "2009-26"],
    )
    tab: dict[str, Any] = {}
    for (era, term), g in a.groupby(["era", "term_y"], observed=True):
        if len(g) < 3:
            continue
        tab.setdefault(str(era), {})[f"{int(term)}y"] = {
            "n": len(g),
            "share_month_end": round(float(g["eom"].mean()), 3),
            "share_15th": round(float(g["d15"].mean()), 3),
        }
    post = a[pd.DatetimeIndex(a["issue_date"]).year >= 2009]
    eom_share = float(post.loc[post["term_y"].isin(EOM_TERMS), "eom"].mean())
    mid_share = float(post.loc[post["term_y"].isin(MID_TERMS), "d15"].mean())
    return {
        "by_era_term": tab,
        "post2009_eom_share_2_5_7y": round(eom_share, 4),
        "post2009_15th_share_3_10_20_30y": round(mid_share, 4),
        "A_ok": bool(eom_share >= 0.95 and mid_share >= 0.95),
    }


def check_b(auctions: pd.DataFrame) -> dict[str, Any]:
    a = cfm.first_generated_coupon(auctions)
    a = a.dropna(subset=["first_int_payment_date", "generated_first_coupon"])
    gen = pd.DatetimeIndex(a["generated_first_coupon"])
    ven = pd.DatetimeIndex(a["first_int_payment_date"])
    a["match"] = np.asarray(gen == ven)
    a["gap_days"] = np.asarray((ven - gen).days)
    miss = a[~a["match"]]
    share = float(a["match"].mean())
    return {
        "n_tranches": len(a),
        "match_share": round(share, 4),
        "match_share_original_issues": round(float(a.loc[~a["reopening"], "match"].mean()), 4),
        "match_share_reopenings": round(float(a.loc[a["reopening"], "match"].mean()), 4),
        "n_miss": len(miss),
        "miss_gap_days_quantiles": {
            str(q): float(np.quantile(miss["gap_days"], q)) for q in (0.0, 0.5, 1.0)
        }
        if len(miss)
        else {},
        "miss_examples": [
            {
                "cusip": r.cusip,
                "term": r.original_security_term,
                "issue": str(pd.Timestamp(r.issue_date).date()),
                "generated": str(pd.Timestamp(r.generated_first_coupon).date()),
                "vendor": str(pd.Timestamp(r.first_int_payment_date).date()),
            }
            for r in miss.head(8).itertuples()
        ],
        "B_ok": bool(share >= 0.90),
    }


def check_c(auctions: pd.DataFrame) -> dict[str, Any]:
    a = sp.nominal_coupon_auctions(auctions).sort_values("issue_date", kind="stable")
    rows = []
    for _, g in a.groupby("cusip"):
        g = g.sort_values("issue_date", kind="stable")
        off = g["offering_amt"].cumsum().shift(1)
        tot = g["total_accepted"].cumsum().shift(1)
        for i, r in enumerate(g.itertuples()):
            if r.reopening and np.isfinite(r.currently_outstanding) and r.currently_outstanding > 0:
                rows.append(
                    {
                        "off_ratio": float(off.iloc[i]) / r.currently_outstanding,
                        "tot_ratio": float(tot.iloc[i]) / r.currently_outstanding,
                    }
                )
    df = pd.DataFrame(rows)
    if df.empty:
        return {"n": 0}
    return {
        "n_reopenings": len(df),
        "median_ratio_offering_amt_vs_vendor": round(float(df["off_ratio"].median()), 4),
        "median_ratio_total_accepted_vs_vendor": round(float(df["tot_ratio"].median()), 4),
        "share_total_accepted_within_1pct": round(
            float((df["tot_ratio"].sub(1).abs() <= 0.01).mean()), 4
        ),
    }


def check_d(auctions: pd.DataFrame, cal: sp.BondCalendar) -> dict[str, Any]:
    """Matched on the payment SESSION: a month-end on a weekend matures on the calendar day but
    the new issue settles (and the old one is paid) on the next session."""
    a = sp.nominal_coupon_auctions(auctions)
    a = a[a["est_pub_held_mat_by_type_amt"].fillna(0) > 0]
    a = a[np.asarray(pd.DatetimeIndex(a["maturity_date"]).tz_convert(None).is_month_end)]
    a = a.assign(sess=cal.pos_on_or_after(a["issue_date"]))
    cf = cfm.cash_flows(auctions)
    cf = cf[cf["kind"] == "principal"]
    cf = cf.assign(sess=cal.pos_on_or_after(cf["pay_date"]))
    princ = cf.groupby("sess")["amount"].sum()
    by_date = a.groupby("sess")["est_pub_held_mat_by_type_amt"].first()
    rec = princ.reindex(by_date.index).fillna(0.0)
    ok = by_date > 0
    ratio = (rec[ok] / by_date[ok]).replace([np.inf, -np.inf], np.nan).dropna()
    return {
        "n_month_end_issue_dates": int(ok.sum()),
        "median_ratio_reconstructed_vs_vendor": round(float(ratio.median()), 4),
        "iqr": [round(float(ratio.quantile(0.25)), 4), round(float(ratio.quantile(0.75)), 4)],
        "corr_levels": round(float(np.corrcoef(rec[ok], by_date[ok])[0, 1]), 4),
        "note": "vendor amount is publicly held (excl. SOMA, after secondary-market QE buying); "
        "the reconstruction is the public offering at issue -- it should sit at or above 1",
    }


def check_e(auctions: pd.DataFrame, cal: sp.BondCalendar) -> dict[str, Any]:
    d = cfm.dose_sample(cfm.month_cash_dose(auctions, cal), cal)
    cf = cfm.cash_flows(auctions)
    pos = cal.pos_on_or_after(cf["pay_date"])
    inside = pos < len(cal.sessions)
    cf = cf[inside].copy()
    k = cal.k_from_month_end().to_numpy()[pos[inside]]
    cf = cf[k <= cfm.DOSE_K]
    cf["term_y"] = _term_years(cf["original_security_term"])
    cf["year"] = pd.DatetimeIndex(cf["pay_date"]).year
    eras: dict[str, Any] = {}
    for lo, hi in ERAS:
        g = d[(d.index >= pd.Period(lo, "M")) & (d.index <= pd.Period(hi, "M"))]
        c = cf[(cf["year"] >= int(lo[:4])) & (cf["year"] <= int(hi[:4]))]
        by_term = c.groupby("term_y")["amount"].sum()
        eras[f"{lo}..{hi}"] = {
            "n_months": len(g),
            "mean_dose_pct": round(float(g["dose"].mean() * 100), 4),
            "median_dose_pct": round(float(g["dose"].median() * 100), 4),
            "share_months_zero_window_cash": round(float((g["cash_window"] == 0).mean()), 3),
            "share_months_cash_rolled_out": round(float((g["cash_rolled_out"] > 0).mean()), 3),
            "coupon_share_of_window_cash": round(
                float(g["cash_window_coupon"].sum() / max(g["cash_window"].sum(), 1.0)), 3
            ),
            "window_cash_share_by_term": {
                f"{int(t)}y": round(float(v / by_term.sum()), 3) for t, v in by_term.items()
            },
            "mean_outstanding_usd_tn": round(float(g["outstanding"].mean() / 1e12), 3),
        }
    ye = pd.DatetimeIndex(
        [pd.Timestamp(f"{y}-12-31", tz="UTC") for y in (1990, 2000, 2007, 2019, 2025)]
    )
    out_off = cfm.outstanding_at(auctions, ye)
    return {
        "dose_test_months": [str(d.index.min()), str(d.index.max()), len(d)],
        "dose_pct_quantiles": {
            str(q): round(float(d["dose"].quantile(q) * 100), 4) for q in (0, 0.25, 0.5, 0.75, 1)
        },
        "share_months_zero_window_cash": round(float((d["cash_window"] == 0).mean()), 3),
        "corr_dose_vs_whole_month_dose": round(float(d["dose"].corr(d["dose_whole_month"])), 3),
        "by_era": eras,
        "reconstructed_outstanding_offering_usd_tn_year_end": {
            str(t.year): round(float(v) / 1e12, 3) for t, v in zip(ye, out_off, strict=True)
        },
        "outstanding_reference_note": "approximate public MSPD (from memory, not archived): "
        "nominal notes + bonds end-2019 ~ $12.2tn incl. SOMA; the reconstruction uses the "
        "public offering (excl. SOMA add-ons) and omits pre-1979-10 bonds still outstanding "
        "until 2009, so it should sit below MSPD",
    }


def main() -> int:
    _close_unused, cal, auctions, diag = sp.load_real_inputs()  # returns are NOT read
    del _close_unused
    out: dict[str, Any] = {
        "pod": "podAQ_ust_monthend_reinvest",
        "ticket": "qs-2ytu.29",
        "kind": "data gate -- 0 trials, no run_experiment, no book, no returns read",
        "calendar": {"span": diag["span"], "n_sessions": diag["n_sessions"]},
        "auction_rows": diag["auction_rows"],
        "A_maturity_clustering": check_a(auctions),
        "B_coupon_dates_vs_vendor": check_b(auctions),
        "C_outstanding_vs_vendor": check_c(auctions),
        "D_maturing_vs_vendor": check_d(auctions, cal),
        "E_dose_series": check_e(auctions, cal),
    }
    ok = out["A_maturity_clustering"]["A_ok"] and out["B_coupon_dates_vs_vendor"]["B_ok"]
    out["data_verdict"] = "SCHEDULE_OK" if ok else "SCHEDULE_BROKEN"
    path = HERE / "results_data_gate.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(out, indent=1, default=str))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
