"""Pod AP data gate — DATA ONLY (0 trials: no book, no signal returns, no run_experiment).

Run on fornax before the pre-registration is frozen (writes ``results_data_gate.json``)::

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAP_dividend_month/data_gate.py

Answers the admission note's three data questions for the PIT S&P 500 universe:

1. **coverage** — of PIT S&P 500 member-months, how many have EOD bars and how many carry a
   dividend record (the archive writes a file only for names with >= 1 distribution, so a
   missing record means "non-payer OR not archived"). The ambiguity is resolved by (3b).
2. **delisted names** — the same numbers restricted to former members (index exits incl.
   bankruptcies / mergers), the survivorship-sensitive tail.
3. **total return** — (a) on each recorded ex-date the vendor ``adjusted_close/close`` scale must
   step by ``1 - D/C_{t-1}`` (D = as-declared dividend, C = raw close), i.e. ``adjusted_close``
   folds the dividend in; (b) reverse check: every dividend-sized scale step on a member-day
   that no split explains must be matched by a dividend record (else the archive is missing a
   payer's history).

Also: EODHD ``period`` census (fixes the special-dividend filter before any return is seen),
cross-section sizes of payers / predicted-month names per month (counts only).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from divmonth import (
    SPECIAL_PERIODS,
    in_window,
    monthly_flags,
    regular_events,
    to_sessions,
    xnys_sessions,
)

from quant.data.raw import raw_bars, raw_dividends, raw_splits
from quant.data.universe import SP500Universe

HERE = Path(__file__).resolve().parent
START, END = "1996-01-01", "2026-07-25"
TOL_REL = 0.10  # |implied/expected - 1| for a matched ex-date step
STEP_MIN = 0.002  # reverse check: a scale step >= 20 bp is "dividend-sized"
STEP_MAX = 0.20


def _load(code: str) -> dict[str, Any]:
    raw = raw_bars("US", code, basis="raw", start=START, end=END)
    adj = raw_bars("US", code, basis="adjusted", start=START, end=END)
    divs = raw_dividends(code)
    splits = raw_splits(code)
    return {"raw": raw, "adj": adj, "divs": divs, "splits": splits}


def _ex_checks(d: dict[str, Any], member_days: pd.DatetimeIndex) -> dict[str, Any]:
    raw, adj, divs, splits = d["raw"], d["adj"], d["divs"], d["splits"]
    if raw.empty or adj.empty:
        return {"n_ex": 0}
    c = raw.set_index("ts")["close"].astype(float)
    a = adj.set_index("ts")["close"].astype(float).reindex(c.index)
    scale = (a / c).replace([np.inf, -np.inf], np.nan)
    ratio = scale.shift(1) / scale  # = 1 - D/C_{t-1} on a pure dividend ex-date
    sess = pd.DatetimeIndex(c.index)
    split_days = (
        to_sessions(splits["ts"], sess) if not splits.empty else pd.DatetimeIndex([], tz="UTC")
    )
    near_split = pd.Series(False, index=sess)
    for sd in split_days:
        pos = sess.get_loc(sd)
        near_split.iloc[max(pos - 3, 0) : pos + 4] = True
    out: dict[str, Any] = {"n_ex": 0, "n_ok": 0, "rel_err": []}
    ex_sessions = pd.DatetimeIndex([], tz="UTC")
    if not divs.empty:
        dv = divs[(divs["ts"] >= pd.Timestamp(START, tz="UTC"))]
        dv = dv[dv["ts"] <= pd.Timestamp(END, tz="UTC")]
        stamps = to_sessions(dv["ts"], sess)
        ex_sessions = stamps
        # one row per session (two distributions on one day are summed)
        dv = dv.iloc[: len(stamps)].assign(sess=stamps)
        per_day = dv.groupby("sess")["unadjusted"].sum()
        for t, dps in per_day.items():
            pos = sess.get_loc(t)
            if pos == 0 or bool(near_split.loc[t]) or not np.isfinite(dps) or dps <= 0:
                continue
            expected = float(dps) / float(c.iloc[pos - 1])
            implied = 1.0 - float(ratio.loc[t])
            if not (np.isfinite(expected) and np.isfinite(implied)) or expected <= 0:
                continue
            out["n_ex"] += 1
            err = implied / expected - 1.0
            out["rel_err"].append(err)
            out["n_ok"] += int(abs(err) <= TOL_REL)
    # reverse: dividend-sized steps on member days w/o split nearby, w/o a record within +-3d
    step = 1.0 - ratio
    cand = step[(step >= STEP_MIN) & (step <= STEP_MAX) & ~near_split.reindex(step.index)]
    cand = cand[cand.index.isin(member_days)]
    if len(ex_sessions):
        exn = _naive_days(ex_sessions)
        matched = np.array(
            [np.min(np.abs((exn - t).days)) <= 3 for t in _naive_days(cand.index)], dtype=bool
        )
    else:
        matched = np.zeros(len(cand), dtype=bool)
    out["rev_steps"] = len(cand)
    out["rev_unmatched"] = int((~matched).sum())
    return out


def _naive_days(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return (idx.tz_convert(None) if idx.tz is not None else idx).normalize()


def main() -> int:
    t0 = time.time()
    uni = SP500Universe()
    codes = uni.tickers_in_range(START, END)
    month_ends = pd.DatetimeIndex(
        pd.Series(xnys_sessions())
        .groupby(xnys_sessions().to_period("M"))
        .max()
        .loc[pd.Period(START[:7], "M") : pd.Period("2026-06", "M")]
        .to_numpy()
    ).tz_localize("UTC")
    mem = uni.membership_matrix(month_ends).reindex(columns=codes, fill_value=False)
    data: dict[str, dict[str, Any]] = {}
    for i, code in enumerate(codes):
        data[code] = _load(code)
        if i % 200 == 0:
            print(f"loaded {i}/{len(codes)} ({time.time() - t0:.0f}s)", flush=True)

    # ---- 1/2 coverage on member-months -------------------------------------------------
    rows = []
    for code in codes:
        d = data[code]
        bars_ts = _naive_days(pd.DatetimeIndex(d["raw"]["ts"])) if not d["raw"].empty else None
        has_div = not d["divs"].empty
        reg = regular_events(d["divs"]) if has_div else d["divs"]
        reg_ts = _naive_days(pd.DatetimeIndex(reg["ts"])) if has_div else None
        for me in month_ends[mem[code].to_numpy()]:
            me_n = me.tz_convert(None).normalize()
            priced = False
            if bars_ts is not None and len(bars_ts):
                p = int(bars_ts.searchsorted(me_n, side="right")) - 1  # last bar <= month end
                priced = p >= 0 and (me_n - bars_ts[p]).days <= 5
            payer = False
            if reg_ts is not None and len(reg_ts):
                lo = reg_ts.searchsorted(me_n - pd.Timedelta(days=365), side="right")
                hi = reg_ts.searchsorted(me_n, side="right")
                payer = bool(hi > lo)
            rows.append(
                {
                    "code": code,
                    "me": me_n,
                    "priced": priced,
                    "div_record": has_div,
                    "payer_12m": payer,
                }
            )
    mm = pd.DataFrame(rows)
    ends = uni._df.groupby("ticker")["end_date"].apply(lambda s: s.notna().all())
    former = set(ends[ends].index)
    mm["former_member"] = mm["code"].isin(former)
    mm["year"] = mm["me"].dt.year

    def _cov(df: pd.DataFrame) -> dict[str, Any]:
        return {
            "member_months": len(df),
            "names": int(df["code"].nunique()),
            "frac_priced": round(float(df["priced"].mean()), 4),
            "frac_with_div_record": round(float(df["div_record"].mean()), 4),
            "frac_payer_12m": round(float(df["payer_12m"].mean()), 4),
            "frac_payer_12m_among_priced": round(float(df.loc[df["priced"], "payer_12m"].mean()), 4)
            if df["priced"].any()
            else None,
        }

    coverage = {
        "all": _cov(mm),
        "current_members": _cov(mm[~mm["former_member"]]),
        "former_members_delisted_or_exited": _cov(mm[mm["former_member"]]),
        "by_year": {str(y): _cov(g) for y, g in mm.groupby("year")},
    }
    print(json.dumps(coverage["all"]), flush=True)

    # ---- 3 total-return checks -----------------------------------------------------------
    member_daily: dict[str, pd.DatetimeIndex] = {}
    for _, r in uni._df[uni._df["ticker"].isin(codes)].iterrows():
        e = r["end_date"] if pd.notna(r["end_date"]) else pd.Timestamp(END, tz="UTC")
        days = pd.date_range(max(r["start_date"], pd.Timestamp(START, tz="UTC")), e, freq="D")
        member_daily[r["ticker"]] = member_daily.get(
            r["ticker"], pd.DatetimeIndex([], tz="UTC")
        ).union(days)
    n_ex = n_ok = rev = rev_un = 0
    errs: list[float] = []
    per_code: dict[str, dict[str, int]] = {}
    for code in codes:
        md = member_daily.get(code, pd.DatetimeIndex([], tz="UTC"))
        ck = _ex_checks(data[code], md)
        n_ex += ck["n_ex"]
        n_ok += ck.get("n_ok", 0)
        errs += ck.get("rel_err", [])
        rev += ck.get("rev_steps", 0)
        rev_un += ck.get("rev_unmatched", 0)
        per_code[code] = {
            "n_ex": ck["n_ex"],
            "rev_steps": ck.get("rev_steps", 0),
            "rev_unmatched": ck.get("rev_unmatched", 0),
        }
    e = np.asarray(errs)
    worst_unmatched = sorted(per_code.items(), key=lambda kv: -kv[1]["rev_unmatched"])[:15]
    total_return = {
        "ex_events_checked": int(n_ex),
        "frac_scale_step_matches_dividend_within_10pct": round(n_ok / max(n_ex, 1), 4),
        "median_rel_err": round(float(np.median(e)), 5) if len(e) else None,
        "p05_p95_rel_err": [round(float(np.quantile(e, q)), 4) for q in (0.05, 0.95)]
        if len(e)
        else None,
        "reverse_dividend_sized_steps_on_member_days": int(rev),
        "reverse_unmatched_by_any_div_record": int(rev_un),
        "reverse_frac_unmatched": round(rev_un / max(rev, 1), 4),
        "worst_unmatched_codes": [(k, v) for k, v in worst_unmatched],
    }
    print(json.dumps(total_return, default=str), flush=True)

    # ---- period census (fixes SPECIAL_PERIODS) + cross-section sizes ----------------------
    census: dict[str, int] = {}
    census_by_decade: dict[str, dict[str, int]] = {}
    for code in codes:
        dv = data[code]["divs"]
        if dv.empty:
            continue
        dv = dv[(dv["ts"] >= pd.Timestamp(START, tz="UTC"))]
        for p, ts in zip(dv["period"].astype("object"), dv["ts"], strict=True):
            key = str(p)
            census[key] = census.get(key, 0) + 1
            dec = f"{ts.year // 10 * 10}s"
            census_by_decade.setdefault(dec, {})
            census_by_decade[dec][key] = census_by_decade[dec].get(key, 0) + 1

    # predicted / payer counts per month on PIT members priced at the decision month-end
    sess = pd.DatetimeIndex(xnys_sessions()).tz_localize("UTC")
    sess = sess[(sess >= pd.Timestamp(START, tz="UTC")) & (sess <= pd.Timestamp(END, tz="UTC"))]
    ex = pd.DataFrame(0.0, index=sess, columns=codes)
    for code in codes:
        dv = data[code]["divs"]
        if dv.empty:
            continue
        dv = in_window(regular_events(dv), sess)
        st = to_sessions(dv["ts"], sess)
        if len(st):
            cnt = pd.Series(1.0, index=st).groupby(level=0).sum()
            ex.loc[cnt.index, code] = cnt.to_numpy()
    tmon = pd.PeriodIndex([m + 1 for m in month_ends.tz_convert(None).to_period("M")], freq="M")
    pred, payer = monthly_flags(ex, tmon)
    priced = mm.pivot_table(index="me", columns="code", values="priced", aggfunc="first")
    sizes = []
    for me, tm in zip(month_ends, tmon, strict=True):
        me_n = me.tz_convert(None).normalize()
        if me_n not in priced.index or tm not in payer.index:
            continue
        live = priced.loc[me_n].reindex(codes).astype("boolean").fillna(False).to_numpy(dtype=bool)
        pay = (payer.loc[tm].reindex(codes).fillna(0).to_numpy() > 0) & live
        prd = (pred.loc[tm].reindex(codes).fillna(0).to_numpy() > 0) & pay
        sizes.append(
            {
                "target": str(tm),
                "members_priced": int(live.sum()),
                "payers": int(pay.sum()),
                "predicted": int(prd.sum()),
            }
        )
    sz = pd.DataFrame(sizes)
    sz = sz[sz["payers"] > 0]
    xsec = {
        "first_target_month_with_payers": sz["target"].iloc[0] if len(sz) else None,
        "median_members_priced": float(sz["members_priced"].median()),
        "median_payers": float(sz["payers"].median()),
        "median_predicted": float(sz["predicted"].median()),
        "min_predicted": int(sz["predicted"].min()),
        "min_nonpredicted_payers": int((sz["payers"] - sz["predicted"]).min()),
        "by_year_median": sz.assign(y=sz["target"].str[:4])
        .groupby("y")[["members_priced", "payers", "predicted"]]
        .median()
        .to_dict(orient="index"),
    }

    result = {
        "pod": "podAP_dividend_month",
        "ticket": "qs-2ytu.28",
        "kind": "data gate (0 trials, no returns, no run_experiment)",
        "window": [START, END],
        "universe": "SP500Universe PIT (market_data/reference/sp500_constituents.csv)",
        "n_tickers": len(codes),
        "coverage_member_months": coverage,
        "total_return_check": total_return,
        "period_census": dict(sorted(census.items(), key=lambda kv: -kv[1])),
        "period_census_by_decade": census_by_decade,
        "special_periods_excluded": sorted(SPECIAL_PERIODS),
        "cross_section_sizes": xsec,
        "runtime_s": round(time.time() - t0, 1),
    }
    out = HERE / "results_data_gate.json"
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
