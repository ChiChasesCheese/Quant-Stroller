"""Pod AQ shared helpers: the Treasury cash-flow schedule (coupons + maturing principal) rebuilt
PIT from the Fiscal Data auction table, and the month-end reinvestment dose (qs-2ytu.29).

Everything here is fixed by ``README.md`` (the pre-registration). ``data_gate.py`` (0 trials)
and ``eval.py`` (the one charged trial) both import it.

The book, the calendar, the instrument, the panel and the auction table are podAO's, imported
from ``research/pods/podAO_ust_supply_calendar/supply.py`` (no fork). This module adds only the
cash-flow side:

* **Universe.** podAO's :func:`supply.nominal_coupon_auctions` (nominal fixed-coupon notes and
  bonds, every term; no TIPS, no FRN). One row = one tranche (an original issue or a reopening).
* **Amount.** ``offering_amt``: the public offering, which excludes the Fed's SOMA add-ons (the
  Fed rolls its maturing holdings at auction; that cash never reaches the market).
* **Coupons.** Semiannual, on the maturity date stepped back in 6-month steps (month-end
  maturities keep the month-end convention); every coupon date strictly after the tranche's
  issue date and on/before maturity pays ``amount x int_rate / 200``. Odd first coupons are paid
  as a standard coupon (a small error, checked against the vendor's ``first_int_payment_date``).
* **Principal.** ``amount`` on the maturity date.
* **Payment session.** A scheduled date that is not a bond session is paid on the next session
  (Treasury's business-day rule). The schedule is fixed at issue, so it is PIT by construction.
* **Dose.** For month ``M``: ``cash_window`` = coupons + principal whose payment session is one
  of the month's last ``DOSE_K + 1`` sessions (``k <= DOSE_K``: the entry session ``k = 3`` and
  the three held sessions ``k = 2, 1, 0``). ``outstanding`` = the reconstructed par outstanding
  at the last session of ``M - 1``. ``dose = cash_window / outstanding``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PODAO = HERE.parent / "podAO_ust_supply_calendar"
sys.path.insert(0, str(PODAO))

import supply as sp  # noqa: E402  (podAO's calendar / panel / auction helpers)

AMOUNT_COL = "offering_amt"
DOSE_K = sp.ME_T  # payment sessions k <= 3: the entry session and the three held sessions
DOSE_START = "1990-01"  # first month every outstanding note (<= 10y) is inside the table
MAX_COUPONS = 61  # 30y = 60 semiannual coupons (+1 for a long first coupon)


def _is_month_end(d: pd.Series) -> np.ndarray:
    dd = pd.DatetimeIndex(d)
    return np.asarray(dd.is_month_end)


def cash_flows(auctions: pd.DataFrame) -> pd.DataFrame:
    """One row per scheduled payment: ``cusip``, ``tranche`` (row id), ``kind``
    (``coupon`` / ``principal``), ``pay_date`` (scheduled, UTC), ``amount`` (USD),
    ``eom_cycle`` (maturity on a calendar month-end), ``issue_date``, ``reopening``."""
    a = sp.nominal_coupon_auctions(auctions)
    a = a.dropna(subset=["maturity_date", "issue_date", AMOUNT_COL, "int_rate"]).copy()
    a = a[a[AMOUNT_COL] > 0].reset_index(drop=True)
    a["tranche"] = np.arange(len(a))
    mat = pd.DatetimeIndex(a["maturity_date"]).tz_convert(None)
    iss = pd.DatetimeIndex(a["issue_date"]).tz_convert(None)
    eom = np.asarray(mat.is_month_end)
    coupon = a[AMOUNT_COL].to_numpy() * a["int_rate"].to_numpy() / 200.0
    rows = []
    for j in range(MAX_COUPONS):
        d = mat - pd.DateOffset(months=6 * j)
        d = pd.DatetimeIndex(np.where(eom, d + pd.offsets.MonthEnd(0), d))
        keep = np.asarray(d > iss)
        if not keep.any():
            break
        rows.append(
            pd.DataFrame(
                {
                    "tranche": a["tranche"].to_numpy()[keep],
                    "kind": "coupon",
                    "pay_date": d[keep],
                    "amount": coupon[keep],
                }
            )
        )
    rows.append(
        pd.DataFrame(
            {
                "tranche": a["tranche"].to_numpy(),
                "kind": "principal",
                "pay_date": mat,
                "amount": a[AMOUNT_COL].to_numpy(),
            }
        )
    )
    cf = pd.concat(rows, ignore_index=True)
    meta = a.set_index("tranche")[["cusip", "issue_date", "reopening", "original_security_term"]]
    cf = cf.join(meta, on="tranche")
    cf["eom_cycle"] = eom[cf["tranche"].to_numpy()]
    cf["pay_date"] = pd.DatetimeIndex(cf["pay_date"]).tz_localize("UTC")
    return cf.sort_values(["pay_date", "tranche", "kind"], kind="stable").reset_index(drop=True)


def first_generated_coupon(auctions: pd.DataFrame) -> pd.DataFrame:
    """Per tranche: the first generated coupon date next to the vendor's
    ``first_int_payment_date`` (the data gate's schedule anchor)."""
    cf = cash_flows(auctions)
    first = cf[cf["kind"] == "coupon"].groupby("tranche")["pay_date"].min()
    a = sp.nominal_coupon_auctions(auctions)
    a = a.dropna(subset=["maturity_date", "issue_date", AMOUNT_COL, "int_rate"]).copy()
    a = a[a[AMOUNT_COL] > 0].reset_index(drop=True)
    a["generated_first_coupon"] = first.reindex(np.arange(len(a))).to_numpy()
    return a


def outstanding_at(auctions: pd.DataFrame, when: pd.DatetimeIndex) -> np.ndarray:
    """Reconstructed par outstanding (``AMOUNT_COL``) at each ``when``: issued on/before it and
    maturing after it."""
    a = sp.nominal_coupon_auctions(auctions)
    a = a.dropna(subset=["maturity_date", "issue_date", AMOUNT_COL]).copy()
    iss = np.sort(pd.DatetimeIndex(a["issue_date"]).asi8)
    order = np.argsort(pd.DatetimeIndex(a["issue_date"]).asi8, kind="stable")
    amt_i = np.concatenate([[0.0], np.cumsum(a[AMOUNT_COL].to_numpy()[order])])
    mat_order = np.argsort(pd.DatetimeIndex(a["maturity_date"]).asi8, kind="stable")
    mat = pd.DatetimeIndex(a["maturity_date"]).asi8[mat_order]
    amt_m = np.concatenate([[0.0], np.cumsum(a[AMOUNT_COL].to_numpy()[mat_order])])
    w = pd.DatetimeIndex(when).asi8
    return (
        amt_i[np.searchsorted(iss, w, side="right")] - amt_m[np.searchsorted(mat, w, side="right")]
    )


def month_cash_dose(auctions: pd.DataFrame, cal: sp.BondCalendar) -> pd.DataFrame:
    """Per calendar month (``Period[M]`` index) of the bond calendar: the pre-registered dose and
    its report-only parts.

    ``cash_window`` (coupon / principal split) lands on the month's sessions ``k <= DOSE_K``;
    ``cash_month`` = everything paid on any session of the month (report-only, podAO-
    contaminated: it is dominated by the 15th-of-month refunding cycle); ``cash_rolled_out`` =
    cash scheduled inside the month whose payment session falls in a later month (a weekend /
    holiday month-end); ``outstanding`` at the previous month's last session;
    ``dose = cash_window / outstanding``."""
    cf = cash_flows(auctions)
    s = cal.sessions
    pos = cal.pos_on_or_after(cf["pay_date"])
    inside = (pos < len(s)) & (cf["pay_date"] >= s[0]).to_numpy()
    cf = cf[inside].copy()
    pos = pos[inside]
    k = cal.k_from_month_end().to_numpy()
    month = s.tz_convert(None).to_period("M")
    cf["pay_session"] = s[pos]
    cf["k"] = k[pos]
    cf["pay_month"] = month[pos]
    cf["sched_month"] = pd.DatetimeIndex(cf["pay_date"]).tz_convert(None).to_period("M")
    win = cf[cf["k"] <= DOSE_K]
    months = pd.PeriodIndex(month.unique())
    out = pd.DataFrame(index=months)
    out["cash_window"] = win.groupby("pay_month")["amount"].sum().reindex(months).fillna(0.0)
    for kind in ("coupon", "principal"):
        part = win[win["kind"] == kind].groupby("pay_month")["amount"].sum()
        out[f"cash_window_{kind}"] = part.reindex(months).fillna(0.0)
    out["cash_month"] = cf.groupby("pay_month")["amount"].sum().reindex(months).fillna(0.0)
    rolled = cf[cf["pay_month"] > cf["sched_month"]].groupby("sched_month")["amount"].sum()
    out["cash_rolled_out"] = rolled.reindex(months).fillna(0.0)
    last = pd.Series(s, index=month).groupby(level=0).last()
    prev_last = last.shift(1).reindex(months)
    ok = prev_last.notna().to_numpy()
    o = np.full(len(months), np.nan)
    o[ok] = outstanding_at(auctions, pd.DatetimeIndex(prev_last[ok]))
    out["outstanding"] = o
    out["dose"] = out["cash_window"] / out["outstanding"].where(out["outstanding"] > 0)
    out["dose_whole_month"] = out["cash_month"] / out["outstanding"].where(out["outstanding"] > 0)
    out["last_session"] = last.reindex(months).to_numpy()
    return out


def dose_sample(dose: pd.DataFrame, cal: sp.BondCalendar) -> pd.DataFrame:
    """The pre-registered dose-test months: ``DOSE_START`` -> the calendar's last COMPLETE month
    (the calendar's final month is always dropped: its "last sessions" are the panel's end, not
    the month's)."""
    last_month = cal.sessions.tz_convert(None).to_period("M")[-1]
    keep = (dose.index >= pd.Period(DOSE_START, "M")) & (dose.index < last_month)
    return dose[keep]


def ols_nw(y: np.ndarray, x: np.ndarray, lags: int = 12) -> dict[str, float]:
    """``y = a + b x``: slope with Newey-West (Bartlett, ``lags``) and HC0 t-stats, n."""
    ok = np.isfinite(y) & np.isfinite(x)
    y, x = np.asarray(y, float)[ok], np.asarray(x, float)[ok]
    n = len(y)
    if n < 10 or float(np.var(x)) == 0.0:
        return {"slope": float("nan"), "t_nw": float("nan"), "t_hc0": float("nan"), "n": n}
    xc = x - x.mean()
    sxx = float(xc @ xc)
    b = float(xc @ (y - y.mean())) / sxx
    e = (y - y.mean()) - b * xc
    u = xc * e
    s = float(u @ u)
    hc0 = s
    for lag in range(1, min(lags, n - 1) + 1):
        s += 2.0 * (1.0 - lag / (lags + 1)) * float(u[lag:] @ u[:-lag])
    t_nw = b / np.sqrt(s / sxx**2) if s > 0 else float("nan")
    t_hc0 = b / np.sqrt(hc0 / sxx**2) if hc0 > 0 else float("nan")
    return {"slope": b, "t_nw": float(t_nw), "t_hc0": float(t_hc0), "n": n}
