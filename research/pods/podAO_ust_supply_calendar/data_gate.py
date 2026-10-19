"""Pod AO data gate (0 trials, no ``run_experiment``, no book): can CMT-rebuilt returns see the
published effects in the papers' OWN in-sample windows? (qs-2ytu.27)

1. **LYZ replication** (Lou-Yan-Zhang RFS 2013, 1980-01 -> 2008-06): the event-time profile of
   2y / 5y / 10y CMT excess returns around same-tenor auctions, and ``dRC(t) = R(+1..+t) -
   R(-t+1..0)`` with NW(12) t-stats, against LYZ Table III (on-the-run CRSP notes):
   ``dRC(5)`` = 8.89 / 22.54 / 23.84 bp (t 2.69 / 3.67 / 1.78). Also the H.15 yield change
   ``Y(-5) - Y(0)`` / ``Y(+5) - Y(0)`` vs LYZ Table II (2y +2.53 / -2.32 bp ... as yield rise
   before, fall after).
2. **HS replication** (Hartley-Schwarz 2019, 1990-01 -> 2018-12): mean excess return over the
   last t = 1..5 sessions of the month per tenor vs HS Table 1 (10y t = 3: 0.25 %/month).
3. PIT facts for the pre-registration: announcement lead in sessions by tenor and era; how often
   the PIT window ``L = min(5, lead)`` is shorter than 5.

Data verdict rule (fixed before the run): the LYZ dip is **VISIBLE** if ``dRC(5) > 0`` for all
three tenors and the tenor-pooled (each tenor's events standardised by its own std) NW t >= 2;
**ATTENUATED** if visible but the mean ratio CMT/LYZ of ``dRC(5)`` < 0.5; **ERASED** otherwise.
ERASED is a DATA verdict (the instrument cannot see it), not a signal REJECT.

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAO_ust_supply_calendar/data_gate.py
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

import supply as sp  # noqa: E402

LYZ_WINDOW = ("1980-01-01", "2008-06-30")
HS_WINDOW = ("1990-01-01", "2018-12-31")
LYZ_DRC5 = {"UST2": 8.89, "UST5": 22.54, "UST10": 23.84}
LYZ_DRC5_T = {"UST2": 2.69, "UST5": 3.67, "UST10": 1.78}
LYZ_N = {"UST2": 332, "UST5": 210, "UST10": 132}
HS_T1 = {  # HS Table 1, last t days, %/month
    "UST2": [0.03, 0.05, 0.06, 0.06, 0.06],
    "UST5": [0.09, 0.13, 0.15, 0.15, 0.17],
    "UST10": [0.14, 0.20, 0.25, 0.24, 0.28],
}


def _yield_changes(events: pd.DataFrame, cal: sp.BondCalendar) -> dict[str, Any]:
    from quant.data.raw_carry import fred_daily

    out: dict[str, Any] = {}
    for c in sp.TENORS:
        y = fred_daily(sp.FRED_ID[c])
        y.index = sp._utc(pd.Index(y.index))
        y = y.reindex(cal.sessions).ffill().to_numpy()
        ev = events[events["tenor"] == c]
        i0 = np.array([i for i in ev["i0"] if 5 <= i < len(y) - 5])
        before = (y[i0 - 5] - y[i0]) * 100
        after = (y[i0 + 5] - y[i0]) * 100
        out[c] = {
            "Y(-5)-Y(0)_bp": float(np.nanmean(before)),
            "Y(+5)-Y(0)_bp": float(np.nanmean(after)),
            "rise_into_auction_bp (= -(Y(-5)-Y(0)))": float(-np.nanmean(before)),
        }
    return out


def main() -> int:
    close, cal, auctions, diag = sp.load_real_inputs()
    rets = close.pct_change(fill_method=None).fillna(0.0)
    events = sp.auction_events(auctions, cal)
    lo, hi = (pd.Timestamp(x, tz="UTC") for x in LYZ_WINDOW)
    ev_is = events[(events["auction_date"] >= lo) & (events["auction_date"] <= hi)]
    prof = sp.event_profile(ev_is, rets, cal)

    # pooled standardised dRC(5)
    pooled = []
    for c in sp.TENORS:
        cs = np.concatenate([[0.0], np.cumsum(rets.reindex(cal.sessions)[c].to_numpy())])
        n = len(cs) - 1
        v = np.array(
            [
                (cs[i + 6] - cs[i + 1]) - (cs[i + 1] - cs[i - 4])
                for i in ev_is.loc[ev_is["tenor"] == c, "i0"]
                if i - 5 >= 0 and i + 6 < n
            ]
        )
        pooled.append(
            pd.Series(v / v.std(ddof=1), index=ev_is.loc[ev_is["tenor"] == c].index[: len(v)])
        )
    pooled_s = pd.concat(pooled).sort_index()
    pooled_t = sp.newey_west_t(pooled_s.to_numpy(), 12)
    drc5 = {c: prof[c]["dRC"]["5"]["mean_bp"] for c in sp.TENORS}
    ratio = {c: drc5[c] / LYZ_DRC5[c] for c in sp.TENORS}
    visible = all(v > 0 for v in drc5.values()) and pooled_t >= 2.0
    verdict = (
        "ERASED"
        if not visible
        else "ATTENUATED"
        if float(np.mean(list(ratio.values()))) < 0.5
        else "VISIBLE"
    )

    # HS: last-t-days mean excess return per month, 1990-2018
    k = cal.k_from_month_end()
    r_cal = rets.reindex(cal.sessions).fillna(0.0)
    hs_lo, hs_hi = (pd.Timestamp(x, tz="UTC") for x in HS_WINDOW)
    in_hs = (cal.sessions >= hs_lo) & (cal.sessions <= hs_hi)
    month = cal.sessions.tz_convert(None).to_period("M")
    hs: dict[str, Any] = {}
    for c in sp.TENORS:
        row = {}
        for t in range(1, 6):
            m = in_hs & (k.to_numpy() <= t - 1)
            per_m = pd.Series(r_cal[c].to_numpy()[m], index=month[m]).groupby(level=0).sum()
            row[str(t)] = {
                "mean_pct_per_month": float(per_m.mean() * 100),
                "t": float(per_m.mean() / (per_m.std(ddof=1) / np.sqrt(len(per_m)))),
                "hs_table1_pct": HS_T1[c][t - 1],
                "n_months": len(per_m),
            }
        hs[c] = row

    # PIT facts
    lead = {}
    for c in sp.TENORS:
        e = events[events["tenor"] == c]
        era = np.where(
            e["auction_date"] < pd.Timestamp("2008-07-01", tz="UTC"), "1980-2008", "2008-"
        )
        lead[c] = {
            str(g): {
                "n": len(x),
                "lead_sessions_quantiles": [
                    float(q) for q in x["lead_sessions"].quantile([0.1, 0.5, 0.9])
                ],
                "share_L_lt_5": float((x["L"] < 5).mean()),
                "share_L_le_0_dropped": float((x["L"] <= 0).mean()),
            }
            for g, x in e.groupby(era)
        }

    out = {
        "pod": "podAO_ust_supply_calendar",
        "ticket": "qs-2ytu.27",
        "kind": "data gate -- 0 trials, no run_experiment, no book",
        "panel": diag,
        "lyz_window": LYZ_WINDOW,
        "lyz_events_in_window": {c: int((ev_is["tenor"] == c).sum()) for c in sp.TENORS},
        "lyz_paper_n": LYZ_N,
        "lyz_profile": prof,
        "lyz_dRC5_cmt_bp": drc5,
        "lyz_dRC5_paper_bp": LYZ_DRC5,
        "lyz_dRC5_paper_t": LYZ_DRC5_T,
        "ratio_cmt_over_paper": ratio,
        "pooled_standardised_dRC5_nw_t": pooled_t,
        "yield_changes_h15": _yield_changes(ev_is, cal),
        "data_verdict_lyz": verdict,
        "hs_window": HS_WINDOW,
        "hs_last_t_days": hs,
        "pit_announcement_lead": lead,
    }
    path = HERE / "results_data_gate.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {
                k: out[k]
                for k in (
                    "lyz_dRC5_cmt_bp",
                    "ratio_cmt_over_paper",
                    "pooled_standardised_dRC5_nw_t",
                    "data_verdict_lyz",
                )
            },
            indent=1,
            default=str,
        )
    )
    print(json.dumps(out["yield_changes_h15"], indent=1))
    print(
        json.dumps(
            {c: {t: round(v["mean_pct_per_month"], 3) for t, v in hs[c].items()} for c in hs}
        )
    )
    print(json.dumps(lead, indent=1))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
