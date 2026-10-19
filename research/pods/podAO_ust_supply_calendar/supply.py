"""Pod AO shared helpers: the Treasury research panel, the PIT auction event table, the two
pre-registered weight rules and their dose / placebo diagnostics (qs-2ytu.27).

Everything here is fixed by ``README.md`` (the pre-registration). ``data_gate.py`` (0 trials)
and ``eval.py`` (the two charged arms) both import it, so the event table and the windows the
data gate looked at are byte-for-byte the ones the arms trade.

Instruments (research): constant-maturity 2y / 5y / 10y Treasury **excess** returns rebuilt from
FRED ``DGS2`` / ``DGS5`` / ``DGS10`` by :func:`quant.data.raw_carry.cmt_total_return`, minus the
3-month bill (``DTB3``, bond-equivalent) accrual over the same ACT/365.25 gap: the return of a
repo- / futures-financed position, so neither arm is paid the term premium's carry for free.

Session calendar: the DGS10 print dates (H.15 business days = the US government-securities
calendar). It is used as a CLOSURE known in advance (holiday schedules are published ahead), so
event offsets and month positions never depend on the possibly-truncated data index the harness
hands the signal (truncation-invariant). Unscheduled closures (9/11, Sandy) shift a window by a
day, as in podZ.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

TENORS: dict[str, float] = {"UST2": 2.0, "UST5": 5.0, "UST10": 10.0}
FRED_ID = {"UST2": "DGS2", "UST5": "DGS5", "UST10": "DGS10"}
START = "1980-01-02"  # first full year of the Fiscal Data auction table (1979-10 ->)

# --- arm 1 (auction_dip, Lou-Yan-Zhang 2013 Table III / V headline t = 5) --------------------
AUCTION_T = 5  # sessions each side of the auction day (day 0 = auction day close)
SIZE_LOOKBACK = 6  # dose: offering / mean(prior 6 same-tenor auctions' offerings)
# --- arm 2 (month_end_extension, Hartley-Schwarz 2019 Table 1 headline t = 3) ---------------
ME_T = 3  # hold the last 3 sessions of the month (returns of k = 2, 1, 0)
ME_INSTRUMENT = "UST10"
EXT_LOOKBACK = 12  # dose: extension / mean(prior 12 months' extension)


# ================================================================================ calendar ==
@dataclass(frozen=True)
class BondCalendar:
    """Bond-market sessions (UTC midnight), with position lookups."""

    sessions: pd.DatetimeIndex

    def pos_on_or_after(self, ts: pd.Series) -> np.ndarray:
        """Index of the first session ``>= ts`` (``len`` when past the end)."""
        return np.asarray(self.sessions.searchsorted(pd.DatetimeIndex(ts), side="left"))

    def k_from_month_end(self) -> pd.Series:
        """Sessions still to come in each session's month (0 = the month's last session)."""
        s = self.sessions
        month = s.tz_convert(None).to_period("M")
        return pd.Series(1, index=s).groupby(month).cumcount(ascending=False)


def _utc(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(pd.to_datetime(idx))
    return (d.tz_localize("UTC") if d.tz is None else d.tz_convert("UTC")).normalize()


# ============================================================================ event table ==
_TERM = re.compile(r"^\s*(\d+)-Year")


def tenor_class(original_term: str) -> str | None:
    """``"2-Year"`` -> ``UST2``; ``"5-Year 2-Month"`` -> ``UST5``; ``"10-Year"`` (incl. the
    9y10m/9y11m reopenings, whose ORIGINAL term is 10-Year) -> ``UST10``; else ``None``."""
    m = _TERM.match(str(original_term))
    if m is None:
        return None
    return {2: "UST2", 5: "UST5", 10: "UST10"}.get(int(m.group(1)))


def par_mod_duration(years: np.ndarray, y: float = 0.05, freq: int = 2) -> np.ndarray:
    """Modified duration of a par bullet at a flat ``y`` (a fixed, rank-preserving weight)."""
    n = np.maximum(np.asarray(years, dtype=float), 0.0) * freq
    r = y / freq
    return np.asarray((1.0 - (1.0 + r) ** (-n)) / y, dtype=float)


def nominal_coupon_auctions(auctions: pd.DataFrame) -> pd.DataFrame:
    """Nominal fixed-coupon note/bond auctions (no TIPS, no FRN), with derived fields."""
    a = auctions[~auctions["inflation_index_security"] & ~auctions["floating_rate"]].copy()
    a = a.dropna(subset=["auction_date", "announcemt_date", "issue_date", "offering_amt"])
    a["tenor"] = a["original_security_term"].map(tenor_class)
    years = (a["maturity_date"] - a["issue_date"]).dt.days / 365.25
    a["years_at_issue"] = years
    a["dollar_duration"] = a["offering_amt"] * par_mod_duration(years.to_numpy())
    return a.reset_index(drop=True)


def auction_events(auctions: pd.DataFrame, cal: BondCalendar) -> pd.DataFrame:
    """Arm-1 events: 2y / 5y / 10y nominal auctions placed on the session calendar.

    ``i0`` = the auction session (auction day; the next session if it is not one), ``ia`` = the
    announcement session (first session on/after the announcement date; the announcement comes
    out ~11:00 ET, so that session's close already knows it). The PIT window length is
    ``L = min(AUCTION_T, i0 - ia)``: the pre-auction short may only start at a close that knows
    the auction exists. ``L <= 0`` events are dropped (never traded). ``size_ratio`` (dose) =
    offering / mean(the prior ``SIZE_LOOKBACK`` same-tenor offerings) - known at announcement.
    """
    a = nominal_coupon_auctions(auctions)
    a = a[a["tenor"].notna()].copy()
    a["i0"] = cal.pos_on_or_after(a["auction_date"])
    a["ia"] = cal.pos_on_or_after(a["announcemt_date"])
    a = a[(a["i0"] < len(cal.sessions)) & (a["auction_date"] >= cal.sessions[0])].copy()
    a["lead_sessions"] = a["i0"] - a["ia"]
    a["L"] = np.minimum(AUCTION_T, a["lead_sessions"]).astype(int)
    a = a.sort_values(["tenor", "auction_date"], kind="stable")
    prior = a.groupby("tenor")["offering_amt"].transform(
        lambda s: s.shift(1).rolling(SIZE_LOOKBACK, min_periods=3).mean()
    )
    a["size_ratio"] = a["offering_amt"] / prior
    a["auction_session"] = cal.sessions[a["i0"].to_numpy()]
    return a.sort_values("auction_date", kind="stable").reset_index(drop=True)


def month_extension(auctions: pd.DataFrame, cal: BondCalendar) -> pd.DataFrame:
    """Arm-2 dose: expected index duration extension per month, PIT at the arm's entry close.

    A coupon security that settles (``issue_date``) after the previous month's last session and
    on/before this month's last session joins the month-end Treasury-index rebalance. Its
    duration supply ``offering x par-duration(term)`` counts toward ``ext`` only if it was
    ANNOUNCED by the entry session (k = ``ME_T``). ``ext_ratio`` = ext / mean(prior
    ``EXT_LOOKBACK`` months' ext) (detrends the debt's secular growth).
    """
    a = nominal_coupon_auctions(auctions)
    k = cal.k_from_month_end()
    s = cal.sessions
    month = s.tz_convert(None).to_period("M")
    last = pd.Series(s, index=month).groupby(level=0).last()
    entry = pd.Series(s[(k == ME_T).to_numpy()], index=month[(k == ME_T).to_numpy()])
    entry = entry[~entry.index.duplicated()]
    iss_m = _utc(pd.Index(a["issue_date"]))
    # month of the rebalance the issue joins = the first month whose last session >= issue date
    pos = np.asarray(pd.DatetimeIndex(last.to_numpy()).searchsorted(iss_m, side="left"))
    ok = pos < len(last)
    a = a[ok].copy()
    a["rebal_month"] = last.index[pos[ok]]
    a["entry"] = entry.reindex(a["rebal_month"]).to_numpy()
    known = a["announcemt_date"] <= a["entry"]
    by_m = a[known].groupby("rebal_month")["dollar_duration"].sum()
    late = a[~known & a["entry"].notna()].groupby("rebal_month")["dollar_duration"].sum()
    out = pd.DataFrame(index=last.index)
    out["ext"] = by_m.reindex(out.index).fillna(0.0)
    out["ext_unannounced_at_entry"] = late.reindex(out.index).fillna(0.0)
    base = out["ext"].shift(1).rolling(EXT_LOOKBACK, min_periods=6).mean()
    out["ext_ratio"] = out["ext"] / base
    out["refunding_month"] = np.isin(out.index.month, (2, 5, 8, 11))
    return out


# ============================================================================== weights ==
def auction_weights(
    events: pd.DataFrame, cal: BondCalendar, index: pd.DatetimeIndex
) -> pd.DataFrame:
    """Arm 1 weight rows on ``index``: per tenor sleeve, -1 on sessions ``i0-L .. i0-1`` (short
    over returns ``i0-L+1 .. i0``), +1 on ``i0 .. i0+L-1`` (long over ``i0+1 .. i0+L``); an
    overlapping pair of events nets (sum, clipped to [-1, 1]); the book is the sleeves / 3."""
    n = len(cal.sessions)
    out = {}
    for col in TENORS:
        w = np.zeros(n)
        ev = events[(events["tenor"] == col) & (events["L"] > 0)]
        for i0, ln in zip(ev["i0"].to_numpy(), ev["L"].to_numpy(), strict=True):
            w[max(i0 - ln, 0) : i0] -= 1.0
            w[i0 : min(i0 + ln, n)] += 1.0
        out[col] = np.clip(w, -1.0, 1.0) / len(TENORS)
    full = pd.DataFrame(out, index=cal.sessions)
    return _on_index(full, index)


def month_end_weights(cal: BondCalendar, index: pd.DatetimeIndex) -> pd.DataFrame:
    """Arm 2 weight rows: +1 ``UST10`` on sessions k = ``ME_T`` .. 1 (earns k = ME_T-1 .. 0)."""
    k = cal.k_from_month_end().to_numpy()
    w = ((k >= 1) & (k <= ME_T)).astype(float)
    full = pd.DataFrame(0.0, index=cal.sessions, columns=list(TENORS))
    full[ME_INSTRUMENT] = w
    return _on_index(full, index)


def _on_index(full: pd.DataFrame, index: pd.DatetimeIndex) -> pd.DataFrame:
    """Calendar weights onto a data index (as-of: a data date off the calendar carries)."""
    idx = _utc(pd.Index(index))
    out = full.reindex(full.index.union(idx)).ffill().reindex(idx).fillna(0.0)
    out.index = index
    return out


# ============================================================================ event P&L ==
def event_pnl(events: pd.DataFrame, rets: pd.DataFrame, cal: BondCalendar) -> pd.DataFrame:
    """Per arm-1 event, gross: ``post = sum r[i0+1 .. i0+L]``, ``pre = sum r[i0-L+1 .. i0]``,
    ``pnl = post - pre`` (the sleeve's own tenor, excess returns on the calendar)."""
    r = rets.reindex(cal.sessions).fillna(0.0)
    cs = {c: np.concatenate([[0.0], np.cumsum(r[c].to_numpy())]) for c in TENORS}
    rows = []
    n = len(cal.sessions)
    for e in events[events["L"] > 0].itertuples():
        i0, ln, c = int(e.i0), int(e.L), str(e.tenor)
        if i0 - ln + 1 < 0 or i0 + ln >= n:
            continue
        pre = cs[c][i0 + 1] - cs[c][i0 - ln + 1]
        post = cs[c][i0 + ln + 1] - cs[c][i0 + 1]
        rows.append(
            {
                "auction_date": e.auction_date,
                "i0": i0,
                "tenor": c,
                "L": ln,
                "pre": pre,
                "post": post,
                "pnl": post - pre,
                "size_ratio": e.size_ratio,
                "offering_amt": e.offering_amt,
            }
        )
    return pd.DataFrame(rows)


def event_profile(
    events: pd.DataFrame, rets: pd.DataFrame, cal: BondCalendar, *, half: int = 10
) -> dict[str, Any]:
    """LYZ-style event study (fixed +-``half`` window, NOT the PIT-truncated one): per tenor,
    mean cumulative return from the close of day 0 to the close of day t (t < 0: minus the
    return from t to 0), and ``dRC(t) = R(+1..+t) - R(-t+1..0)`` with Newey-West(12) t-stats."""
    r = rets.reindex(cal.sessions).fillna(0.0)
    n = len(cal.sessions)
    out: dict[str, Any] = {}
    for c in TENORS:
        cs = np.concatenate([[0.0], np.cumsum(r[c].to_numpy())])
        ev = events[events["tenor"] == c]
        i0s = [int(i) for i in ev["i0"] if i - half >= 0 and i + half + 1 < n]
        if not i0s:
            continue
        prof = {}
        for t in range(-half, half + 1):
            # cumulative return close(day0) -> close(day t); negative t: price at t relative to 0
            v = [cs[i + t + 1] - cs[i + 1] for i in i0s]
            prof[str(t)] = float(np.mean(v)) * 1e4
        drc = {}
        for t in range(1, half + 1):
            v = np.array([(cs[i + t + 1] - cs[i + 1]) - (cs[i + 1] - cs[i - t + 1]) for i in i0s])
            drc[str(t)] = {"mean_bp": float(v.mean()) * 1e4, "t_nw12": newey_west_t(v, 12)}
        out[c] = {"n_events": len(i0s), "cum_return_vs_day0_bp": prof, "dRC": drc}
    return out


def newey_west_t(x: np.ndarray, lags: int) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 3:
        return float("nan")
    u = x - x.mean()
    s = float(u @ u) / n
    for lag in range(1, min(lags, n - 1) + 1):
        s += 2.0 * (1.0 - lag / (lags + 1)) * float(u[lag:] @ u[:-lag]) / n
    return float(x.mean() / np.sqrt(s / n)) if s > 0 else float("nan")


def ols_slope(y: np.ndarray, x: np.ndarray) -> dict[str, float]:
    """``y = a + b x``: slope, HC0-robust t, n."""
    ok = np.isfinite(y) & np.isfinite(x)
    y, x = y[ok], x[ok]
    n = len(y)
    if n < 10 or float(np.var(x)) == 0.0:
        return {"slope": float("nan"), "t_hc0": float("nan"), "n": n}
    xc = x - x.mean()
    b = float(xc @ (y - y.mean()) / (xc @ xc))
    e = (y - y.mean()) - b * xc
    var = float((xc**2) @ (e**2)) / float(xc @ xc) ** 2
    return {"slope": b, "t_hc0": b / np.sqrt(var) if var > 0 else float("nan"), "n": n}


# ========================================================================== research panel ==
def excess_close(
    yields: dict[str, pd.Series], short_rate: pd.Series, sessions: pd.DatetimeIndex
) -> pd.DataFrame:
    """Excess-return LEVELS per tenor on ``sessions``: CMT total return minus the short-rate
    accrual over the same ACT/365.25 gap; a tenor without a print that day books 0 (its
    accrual lands on its next print, the podZ convention)."""
    from quant.core.financing import year_fractions
    from quant.data.raw_carry import cmt_total_return

    dt = year_fractions(sessions).to_numpy()
    rf = short_rate.reindex(sessions).ffill().to_numpy() * dt
    cols = {}
    for col, mat in TENORS.items():
        y = yields[col].dropna()
        tr = cmt_total_return(y, maturity_years=mat)
        lvl = (1.0 + tr.fillna(0.0)).cumprod()
        lvl_s = lvl.reindex(lvl.index.union(sessions)).ffill().reindex(sessions)
        tr_s = lvl_s.pct_change(fill_method=None).fillna(0.0).to_numpy()
        cols[col] = 100.0 * np.cumprod(1.0 + tr_s - np.nan_to_num(rf))
    return pd.DataFrame(cols, index=sessions)


@lru_cache(maxsize=1)
def load_real_inputs() -> tuple[pd.DataFrame, BondCalendar, pd.DataFrame, dict[str, Any]]:
    """fornax: (excess close panel from START, full calendar, auction table, diagnostics)."""
    from quant.data.raw_carry import dtb3_short_rate, fred_daily, treasury_auctions

    yields = {c: fred_daily(FRED_ID[c]) for c in TENORS}
    if any(v.empty for v in yields.values()):
        raise FileNotFoundError("raw/fred DGS2/DGS5/DGS10 missing -- run on fornax")
    auctions = treasury_auctions()
    if auctions.empty:
        raise FileNotFoundError("raw/fiscaldata auctions missing -- scripts/carry_raw_archive.py")
    end = min(v.index.max() for v in yields.values())
    sess = _utc(pd.Index(yields["UST10"].index))
    sess = sess[(sess >= pd.Timestamp(START, tz="UTC")) & (sess <= end)]
    # the calendar runs a quarter past the panel end only if the archive does; it never does
    cal = BondCalendar(sessions=sess)
    rf = dtb3_short_rate(sess)
    close = excess_close(yields, rf, sess)
    diag = {
        "span": [str(sess.min().date()), str(sess.max().date())],
        "n_sessions": len(sess),
        "years": round(len(sess) / 252, 2),
        "yield_spans": {
            c: [str(v.index.min().date()), str(v.index.max().date()), len(v)]
            for c, v in yields.items()
        },
        "short_rate_nan_sessions": int(rf.isna().sum()),
        "auction_rows": len(auctions),
        "auction_span": [
            str(auctions["auction_date"].min().date()),
            str(auctions["auction_date"].max().date()),
        ],
    }
    return close, cal, auctions, diag
