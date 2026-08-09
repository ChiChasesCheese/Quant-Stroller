"""Validate the yield -> bond-return construction BEFORE any signal touches it (qs-sq7x).

    PYTHONPATH=src python research/bond_return_construction_recon.py      # needs the raw zone
                                                                          # (GBOND + US ETFs)

GBOND stores *yields*, not prices, so every bond study in this repo has to go through some
version of the yield -> return transform. That makes it the single most dangerous line in a bond
carry study, and therefore the one to validate first and alone. The pre-registered acceptance
(fixed 2026-07-29, before any run, and NOT relaxed here): ``corr >= 0.95`` full-sample AND
``0.9 <= vol_ratio <= 1.1`` against a known Treasury total-return benchmark.

RUN 1 (2026-07-29) — NOT VALIDATED. Model ``r_t = y_{t-1}/(100*252) - D*(y_t - y_{t-1})/100``
with a constant ``D`` grid-searched over 14..19; best ``D=16.0`` gave corr **0.9232**, vol_ratio
0.955, ann mean diff -0.58%, measured on **US30Y vs TLT**. It blamed the benchmark (TLT is a
20+y basket, not a 30Y point) and stopped.

RUN 2 (2026-08-09, this file) — the diagnosis run 1 did not do. Three defects in run 1's own
method, in order of how much they mattered:

1. **The grid search could not have worked.** ``corr(a + b*X, Y) = sign(b)*corr(X, Y)``: with a
   *constant* ``D`` the constructed series is an affine function of ``-dy``, and the carry term is
   ~1.6bp/day against ~90bp/day of duration move. So ``corr`` is invariant to ``D`` to three
   decimals, and run 1's ``for D in (14.0, ..., 19.0)`` loop moved only ``vol_ratio``. Reported
   below as ``corr_spread_over_D``. Whatever set corr to 0.9232, no duration constant could fix
   it -- which run 1 read as evidence about the benchmark when it is really an algebraic
   identity about its own loop.
2. **The transform was missing a term** -- the roll-down. A constant-maturity series is not the
   same bond two days running: it *ages* down the curve, so its yield tomorrow is read one day
   nearer the short end. The correct decomposition carries ``+ D * (dy/dT) * dt``, which run 1's
   formula has nowhere. Sample-controlled, adding it moves the annualized level from **-62bp to
   +15bp** -- i.e. it is exactly the unexplained -58bp/yr run 1 reported and left standing.
3. **The wrong pair, and not the pre-registered one.** The ticket's spec says reconcile
   **US10Y** against "the UST series in market_data or TLT/**IEF**". Run 1 used US30Y vs TLT.

And the discriminator run 1 was missing entirely: an **ETF-vs-ETF noise ceiling**. If two real
long-Treasury ETFs only correlate 0.93 with *each other*, then 0.9232 is at the achievable
ceiling and the model is fine; if they correlate 0.99, the shortfall is the model's. Measured:
TLT~VGLT (same bucket, genuine twins) = **0.9839**, IEF~IEI (adjacent buckets) = 0.9424. Run 1's
"convexity is not the cause" test also cannot support its conclusion: it compared ``corr`` on
large vs small yield moves, but ``corr`` rises with move size under *any* additive-noise model
(signal-to-noise), so that split discriminates nothing.

WHAT RUN 2 CONCLUDES. The pre-registered pair reconciles at corr **0.8639**, vol_ratio **1.1185**,
ann_diff **+15bp** -> **NOT VALIDATED** on the gate as written, and the gate is not relaxed. But
the mechanism is now pinned, and it is not the transform:

* every construction refinement above moves daily corr by **<0.001** on a controlled common
  sample (M0 0.8646 -> M3 0.8639). A wrong transform would respond to being fixed. This one
  does not, so daily corr is not measuring the transform;
* the residual is **not i.i.d.** -- it evaporates with horizon (0.8639 daily -> **0.9829** at 21d
  non-overlapping). Additive i.i.d. noise scales both variances by k and leaves corr flat; only
  a transient/mean-reverting wedge or a clock offset can telescope away like this;
* part of it is a measurable **clock offset**: ``dy(t+1)`` loads on IEF's return at t = **-19.8**,
  ~14% of the contemporaneous loading -- though blending it back recovers only ~+0.010 of corr,
  so the offset is real but small and the rest is ETF-vs-curve transient basis;
* the **vol_ratio** leg is a maturity mismatch, not an error: IEF's implied effective maturity is
  ~9y, so a 10y par point is necessarily ~12% more volatile;
* regime confirms the signal-to-noise reading: 2010s (ZIRP, tiny yield moves) corr 0.8424, 2020s
  (large moves) corr **0.9494** -- same transform, same benchmark.

So the gate as written measures **daily clock alignment between two vendors** plus **maturity
match**, neither of which is the property the pre-registered signal depends on -- that signal
rebalances *monthly*, and at 21d this construction tracks its benchmark at 0.98. Re-specifying
the criterion to the signal's own horizon would be a NEW pre-registration and is the ticket
owner's call, not this run's. **The signal is therefore NOT run.**

The cross-table over every (yield point, ETF) is printed as *diagnosis only*: the acceptance pair
is the one the ticket fixed in advance, never the table's argmax, or the gate would be a search
over 77 cells.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.data.quality import Severity, audit_bars
from quant.data.raw import raw_bars, raw_has_exchange

TRADING_DAYS = 252.0
DAYS_PER_YEAR = 365.25

# Maturity in years for each GBOND point we read.
YIELD_POINTS: dict[str, float] = {
    "US1M": 1 / 12,
    "US3M": 0.25,
    "US6M": 0.5,
    "US1Y": 1.0,
    "US2Y": 2.0,
    "US3Y": 3.0,
    "US5Y": 5.0,
    "US7Y": 7.0,
    "US10Y": 10.0,
    "US20Y": 20.0,
    "US30Y": 30.0,
}
# Treasury ETFs available in the raw zone, with their stated maturity buckets.
ETFS: dict[str, str] = {
    "SHY": "1-3y",
    "IEI": "3-7y",
    "IEF": "7-10y",
    "TLH": "10-20y",
    "TLT": "20+y",
    "VGLT": "long (20+y, Vanguard)",
    "GOVT": "broad 1-30y",
}
# The next point DOWN the curve, and the maturity gap to it -- the roll-return term needs both,
# and single-sourcing them here keeps the slope's denominator honest at every call site.
ROLL_NEIGHBOUR: dict[str, tuple[str, float]] = {
    "US30Y": ("US20Y", 10.0),
    "US20Y": ("US10Y", 10.0),
    "US10Y": ("US7Y", 3.0),
    "US7Y": ("US5Y", 2.0),
    "US5Y": ("US3Y", 2.0),
    "US3Y": ("US2Y", 1.0),
    "US2Y": ("US1Y", 1.0),
}

# Pre-registered acceptance, verbatim from the ticket. Never widened by this file.
GATE_CORR = 0.95
GATE_VOL_RATIO = (0.9, 1.1)


# --------------------------------------------------------------------------------------------
# construction
# --------------------------------------------------------------------------------------------
def par_bond_price(y: np.ndarray, coupon: np.ndarray, maturity: float) -> np.ndarray:
    """Price per unit face of a semiannual-coupon bond. ``y``/``coupon`` decimal, not percent.

    ``P = (c/y)(1 - (1+y/2)^(-2T)) + (1+y/2)^(-2T)``, which is exactly 1 when ``c == y`` (par).
    Guarded at ``y -> 0``, where the limit is ``c*T + 1`` (undiscounted) and the ``c/y`` factor
    would otherwise blow up -- reachable on short points (US3M printed 0.00 in 2011-2015 and
    2020-2021) and on any negative-rate sovereign in the multi-country stage.
    """
    n = 2.0 * maturity
    safe = np.where(np.abs(y) < 1e-9, 1e-9, y)
    v = np.power(1.0 + safe / 2.0, -n)
    generic = (coupon / safe) * (1.0 - v) + v
    return np.where(np.abs(y) < 1e-9, coupon * maturity + 1.0, generic)


def duration_convexity(y: np.ndarray, maturity: float) -> tuple[np.ndarray, np.ndarray]:
    """Modified duration and convexity of the *par* bond at each yield level (decimal yields).

    Numeric derivatives of :func:`par_bond_price` with the coupon held at the par value ``y``,
    which is what a constant-maturity index holds: it is rebalanced back to par-ish each day, so
    the sensitivity that applies to tomorrow's move is the one at today's on-the-run coupon.
    Numeric rather than closed-form so duration and convexity provably come from the *same*
    price function -- the analytic modified duration ``(1-(1+y/2)^(-2T))/y`` agrees to 1e-9.
    """
    h = 1e-5
    p0 = par_bond_price(y, y, maturity)
    up = par_bond_price(y + h, y, maturity)
    dn = par_bond_price(y - h, y, maturity)
    dur = -(up - dn) / (2.0 * h * p0)
    cvx = (up - 2.0 * p0 + dn) / (h * h * p0)
    return dur, cvx


def constant_maturity_return(
    yield_pct: pd.Series,
    maturity: float,
    *,
    duration: float | None = None,
    convexity: bool = False,
    roll_yield_pct: pd.Series | None = None,
    roll_maturity_gap: float | None = None,
    calendar_time: bool = False,
) -> pd.Series:
    """Daily total return of a constant-maturity par bond, from its yield series (in percent).

    Ladder, in the order the terms matter (each flag adds exactly one term so the reconciliation
    can attribute the change):

    * carry ``y_{t-1} * dt``  -- always on;
    * duration ``-D * dy``    -- ``duration=None`` uses the yield-dependent par-bond ``D``
      (correct), a float pins it to a constant (run 1's model, kept to reproduce);
    * convexity ``+0.5 * C * dy^2`` -- second order, on with ``convexity=True``;
    * roll ``+D * (dy/dT) * dt``    -- the bond *ages* down the curve; a constant-maturity index
      is not the same portfolio two days running, and this is the term that separates the two.
      Needs the neighbouring shorter point and the maturity gap between them.

    ``calendar_time`` switches ``dt`` from ``1/252`` (trading days -- run 1's convention, right
    on average, wrong day by day) to actual calendar days over 365.25, which is how a coupon
    really accrues over a weekend.
    """
    ys = yield_pct.dropna().astype(float) / 100.0
    if calendar_time:
        days = ys.index.to_series().diff().dt.total_seconds() / 86400.0
        dt = (days / DAYS_PER_YEAR).astype(float)
    else:
        dt = pd.Series(1.0 / TRADING_DAYS, index=ys.index)
    dy = ys.diff()
    dur, cvx = duration_convexity(ys.shift(1).to_numpy(), maturity)
    dur_s = pd.Series(dur, index=ys.index)
    cvx_s = pd.Series(cvx, index=ys.index)
    if duration is not None:
        dur_s = pd.Series(float(duration), index=ys.index)
    out = ys.shift(1) * dt - dur_s * dy
    if convexity:
        out = out + 0.5 * cvx_s * dy**2
    if roll_yield_pct is not None and roll_maturity_gap:
        near = roll_yield_pct.dropna().astype(float).reindex(ys.index).ffill() / 100.0
        slope = (ys.shift(1) - near.shift(1)) / roll_maturity_gap
        out = out + dur_s * slope * dt
    return out.dropna()


# --------------------------------------------------------------------------------------------
# measurement
# --------------------------------------------------------------------------------------------
def reconcile(constructed: pd.Series, benchmark: pd.Series) -> dict[str, Any]:
    j = pd.concat({"c": constructed, "b": benchmark}, axis=1, join="inner").dropna()
    if len(j) < 250:
        return {"n": len(j), "corr": float("nan")}
    return {
        "n": len(j),
        "start": str(j.index[0].date()),
        "end": str(j.index[-1].date()),
        "corr": round(float(j["c"].corr(j["b"])), 4),
        "vol_ratio": round(float(j["c"].std() / j["b"].std()), 4),
        "ann_diff": round(float((j["c"].mean() - j["b"].mean()) * TRADING_DAYS), 5),
        "ann_vol_c": round(float(j["c"].std() * np.sqrt(TRADING_DAYS)), 4),
        "ann_vol_b": round(float(j["b"].std() * np.sqrt(TRADING_DAYS)), 4),
    }


def ols_t(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Betas, t-stats and R^2 for ``y ~ [1, x]`` -- small enough not to warrant a dependency."""
    design = np.column_stack([np.ones(len(y)), x])
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ beta
    dof = len(y) - design.shape[1]
    s2 = float(resid @ resid) / dof
    cov = s2 * np.linalg.inv(design.T @ design)
    tstat = beta / np.sqrt(np.diag(cov))
    r2 = 1.0 - float(resid @ resid) / float(((y - y.mean()) ** 2).sum())
    return beta, tstat, r2


def resample_returns(r: pd.Series, k: int) -> pd.Series:
    """Compound ``k`` consecutive daily returns -- the horizon test for mark-timing noise."""
    return (1.0 + r).rolling(k).apply(np.prod, raw=True).dropna() - 1.0


# --------------------------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------------------------
def load() -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    if not raw_has_exchange("GBOND") or not raw_has_exchange("US"):
        raise SystemExit("raw zone unreachable (GBOND/US) -- run on fornax or set QUANT_RAW_ROOT")
    audits: list[dict[str, Any]] = []
    yields: dict[str, pd.Series] = {}
    for code in YIELD_POINTS:
        bars = raw_bars("GBOND", code)
        if bars.empty:
            raise SystemExit(f"GBOND/{code} empty")
        # Yields are a LEVEL series, not a price: audit_bars' equity return thresholds are the
        # wrong ruler for a 0.02% -> 0.04% short-rate print (a +69% "log return" that is not a
        # data defect). Report every check; only the ETF price series can trip the FAIL raise.
        rep = audit_bars(bars, timeframe="1d", source="eodhd", exchange="GBOND")
        audits.append({"series": code, "kind": "yield", **rep.to_dict()})
        s = bars.set_index("ts")["close"].astype(float)
        yields[code] = s[~s.index.duplicated(keep="last")].sort_index()
    prices: dict[str, pd.Series] = {}
    for code in ETFS:
        bars = raw_bars("US", code)  # basis="adjusted" -> total return (dividends reinvested)
        if bars.empty:
            raise SystemExit(f"US/{code} empty")
        rep = audit_bars(bars, timeframe="1d", source="eodhd", exchange="US")
        audits.append({"series": code, "kind": "etf", **rep.to_dict()})
        if rep.worst is Severity.FAIL:
            raise SystemExit(f"data audit FAIL on {code}: {rep.to_dict()}")
        s = bars.set_index("ts")["close"].astype(float)
        prices[code] = s[~s.index.duplicated(keep="last")].sort_index()
    return pd.DataFrame(yields).sort_index(), pd.DataFrame(prices).sort_index(), audits


def main() -> None:
    out: dict[str, Any] = {
        "ticket": "qs-sq7x",
        "run": "recon v2 (diagnosis + fixed construction)",
        "generated_utc": datetime.now(UTC).isoformat(),
        "gate": {"corr_min": GATE_CORR, "vol_ratio": list(GATE_VOL_RATIO)},
    }
    y, px, audits = load()
    out["audits"] = audits
    ret = px.pct_change(fill_method=None)
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s)
        lines.append(s)

    say("=" * 96)
    say("qs-sq7x  bond return construction reconciliation -- RUN 2 (diagnosis)")
    say("=" * 96)
    say(f"yield points : {len(YIELD_POINTS)}  {y.index[0].date()} -> {y.index[-1].date()}")
    for code in ETFS:
        s = px[code].dropna()
        say(
            f"  ETF {code:<5s} {ETFS[code]:<22s} {s.index[0].date()} -> {s.index[-1].date()}"
            f"  n={len(s)}"
        )
    say("\ndata audit, every series (audit_bars):")
    for a in audits:
        flagged = [f"{c['name']}={c['severity']}" for c in a["checks"] if c["severity"] != "ok"]
        say(
            f"  {a['series']:<6s} {a['kind']:<5s} worst={a['worst']:<5s} n={a['n_bars']:<6d}"
            f" span={a['span_years']:>5.1f}y  {', '.join(flagged) or 'clean'}"
        )
    say("  The four short points (US1M/3M/6M/1Y) rate FAIL and that is the RULER, not the data:")
    say("  audit_bars' thresholds are calibrated for equity *prices*, and a short-rate LEVEL")
    say("  going 0.02 -> 0.04 is a +69% 'log return' plus a long flat run at the zero bound.")
    say("  They are reported, never silenced; the FAIL raise is armed on the ETF price series,")
    say("  which are the only genuine price series here (all OK/WARN -- SHY warns on")
    say("  quote_bounce, a real microstructure property of a 1-3y ETF).")
    say("  US20Y carries only 6.0y (Treasury did not issue the 20y 1987-1993 or 2004-2020),")
    say("  and US7Y only 17.4y -- both are sample-limiting and are controlled for below.")

    # ---- defect 1: corr is invariant to D, so run 1's grid could not have moved the gate ----
    say("\n" + "-" * 96)
    say("[1] run-1 reproduction -- and why its grid search over D was a no-op for the corr gate")
    say("-" * 96)
    say(f"{'D':>6s} {'corr':>8s} {'vol_ratio':>10s} {'ann_diff':>10s} {'n':>7s}")
    grid = []
    for dur_fixed in (14.0, 15.0, 16.0, 17.0, 17.5, 18.0, 19.0):
        c = constant_maturity_return(y["US30Y"], 30.0, duration=dur_fixed)
        m = reconcile(c, ret["TLT"].dropna())
        grid.append({"D": dur_fixed, **m})
        say(
            f"{dur_fixed:6.1f} {m['corr']:8.4f} {m['vol_ratio']:10.3f} {m['ann_diff']:+10.4f}"
            f" {m['n']:7d}"
        )
    spread = max(g["corr"] for g in grid) - min(g["corr"] for g in grid)
    out["run1_grid"] = {"rows": grid, "corr_spread_over_D": round(spread, 6)}
    say(f"\ncorr spread across the whole D grid = {spread:.6f}  <- algebraically ~0:")
    say("  constructed = carry - D*dy is affine in dy, and corr is scale-invariant, so D moves")
    say("  vol_ratio ONLY. Run 1 read a flat corr column as a fact about the benchmark.")

    # ---- the missing discriminator: how well do two REAL Treasury ETFs track each other? ----
    say("\n" + "-" * 96)
    say("[2] noise ceiling -- corr between REAL Treasury ETFs (run 1 never measured this)")
    say("-" * 96)
    ceiling = {}
    for a, b in (("TLT", "VGLT"), ("TLT", "TLH"), ("IEF", "IEI"), ("IEF", "TLH"), ("SHY", "IEI")):
        j = pd.concat({"a": ret[a], "b": ret[b]}, axis=1, join="inner").dropna()
        ceiling[f"{a}~{b}"] = {"corr": round(float(j["a"].corr(j["b"])), 4), "n": len(j)}
        say(f"  {a:<5s} ~ {b:<5s}  corr {ceiling[f'{a}~{b}']['corr']:.4f}   n={len(j)}")
    out["etf_noise_ceiling"] = ceiling
    say("  Reading: a HIGH corr here means ETF-level idiosyncratic noise is small, so a model")
    say("  stuck at 0.92 is the MODEL's shortfall, not an unreachable benchmark.")

    # ---- lead/lag done properly: keep the contemporaneous term instead of shifting it away ----
    say("\n" + "-" * 96)
    say("[3] mark timing -- joint regression on dy_{t-1}, dy_t, dy_{t+1} (run 1 shifted the")
    say("    whole series by a day, which destroys the contemporaneous term and can only")
    say("    ever print corr~0; it cannot detect a PARTIAL timing overlap)")
    say("-" * 96)
    leadlag = {}
    for point, etf in (("US30Y", "TLT"), ("US10Y", "IEF")):
        dy = (y[point].dropna() / 100.0).diff()
        j = pd.concat(
            {"r": ret[etf], "lag": dy.shift(-1), "now": dy, "lead": dy.shift(1)},
            axis=1,
            join="inner",
        ).dropna()
        beta, tstat, r2 = ols_t(j[["lag", "now", "lead"]].to_numpy(), j["r"].to_numpy())
        _, _, r2_now = ols_t(j[["now"]].to_numpy(), j["r"].to_numpy())
        leadlag[f"{point}~{etf}"] = {
            "beta_dy_next": round(float(beta[1]), 3),
            "t_next": round(float(tstat[1]), 2),
            "beta_dy_now": round(float(beta[2]), 3),
            "t_now": round(float(tstat[2]), 2),
            "beta_dy_prev": round(float(beta[3]), 3),
            "t_prev": round(float(tstat[3]), 2),
            "r2_joint": round(r2, 4),
            "r2_contemporaneous_only": round(r2_now, 4),
            "n": len(j),
        }
        v = leadlag[f"{point}~{etf}"]
        say(
            f"  {etf} ~ {point}:  dy(t+1) {v['beta_dy_next']:+8.3f} (t {v['t_next']:+6.2f}) |"
            f" dy(t) {v['beta_dy_now']:+8.3f} (t {v['t_now']:+7.2f}) |"
            f" dy(t-1) {v['beta_dy_prev']:+8.3f} (t {v['t_prev']:+6.2f})"
        )
        say(
            f"        R2 contemporaneous {v['r2_contemporaneous_only']:.4f}"
            f" -> joint {v['r2_joint']:.4f}   n={v['n']}"
        )
    out["lead_lag"] = leadlag

    # ---- [3b] the decisive one: align the model to the ETF's clock and see what corr becomes ----
    say("\n" + "-" * 96)
    say("[3b] clock alignment -- blend the duration term across t and t+1 at the weight the")
    say("     regression above implies. LOOKAHEAD BY CONSTRUCTION: this measures how much of")
    say("     the corr gap is a shared-clock artifact. It is a MEASUREMENT diagnostic and must")
    say("     never enter a signal; no tradable construction below uses it. It is also the test")
    say("     that keeps [3] honest: a t-stat of -19.8 says the offset is REAL, this says how")
    say("     much corr it is WORTH -- only ~+0.01, so the offset is real but is not the bulk")
    say("     of the gap. Significance is not magnitude.")
    say("-" * 96)
    align = {}
    for point, mat, etf in (("US30Y", 30.0, "TLT"), ("US10Y", 10.0, "IEF")):
        ys = y[point].dropna() / 100.0
        dur, _ = duration_convexity(ys.shift(1).to_numpy(), mat)
        dterm = -pd.Series(dur, index=ys.index) * ys.diff()
        carry = ys.shift(1) / TRADING_DAYS
        v = leadlag[f"{point}~{etf}"]
        w_implied = v["beta_dy_next"] / (v["beta_dy_next"] + v["beta_dy_now"])
        row = {"w_implied_from_regression": round(float(w_implied), 4)}
        for w in (0.0, 0.05, 0.10, 0.15, 0.20, 0.25, round(float(w_implied), 3)):
            blended = carry + (1.0 - w) * dterm + w * dterm.shift(-1)
            row[f"w={w}"] = reconcile(blended.dropna(), ret[etf].dropna())["corr"]
        align[f"{point}~{etf}"] = row
        say(f"  {etf} ~ {point}  (regression-implied w = {w_implied:.3f}):")
        say("     " + "  ".join(f"{k}:{val:.4f}" for k, val in row.items() if k.startswith("w=")))
    out["clock_alignment"] = align

    # ---- horizon test: does aggregation wash the residual out? ----
    say("\n" + "-" * 96)
    say("[4] horizon -- THE discriminator between i.i.d. benchmark noise and a timing offset.")
    say("    If r_etf = model + iid noise, summing k days scales BOTH variances by k and corr")
    say("    is unchanged. If r_etf = (1-w)*model_t + w*model_{t+1} (a clock offset), the")
    say("    mismatch telescopes and only the two endpoints survive, so corr -> 1 with k.")
    say("    Overlapping AND non-overlapping windows reported (overlap inflates nothing here,")
    say("    it only shrinks the effective n).")
    say("-" * 96)
    horizon = {}
    for point, mat, etf in (("US30Y", 30.0, "TLT"), ("US10Y", 10.0, "IEF")):
        c = constant_maturity_return(y[point], mat)
        b = ret[etf].dropna()
        row: dict[str, Any] = {}
        for k in (1, 5, 21, 63):
            if k == 1:
                row["1d"] = reconcile(c, b)["corr"]
                continue
            row[f"{k}d_overlap"] = reconcile(resample_returns(c, k), resample_returns(b, k))["corr"]
            j = pd.concat({"c": c, "b": b}, axis=1, join="inner").dropna()
            nc = (1.0 + j["c"]).groupby(np.arange(len(j)) // k).prod() - 1.0
            nb = (1.0 + j["b"]).groupby(np.arange(len(j)) // k).prod() - 1.0
            row[f"{k}d_nonoverlap"] = round(float(nc.corr(nb)), 4)
        horizon[f"{point}~{etf}"] = row
        say(f"  {etf} ~ {point}:")
        say("     " + "  ".join(f"{k}={v:.4f}" for k, v in row.items()))
    out["horizon"] = horizon

    # ---- cross-table: DIAGNOSIS ONLY, never the source of the acceptance pair ----
    say("\n" + "-" * 96)
    say("[5] (yield point x ETF) corr cross-table -- DIAGNOSIS ONLY. The acceptance pair is the")
    say("    one the ticket fixed in advance (US10Y vs IEF); picking this table's argmax would")
    say("    make the gate a 77-cell search. Every cell uses the M1 construction on its own")
    say("    overlap, so the US20Y ROW IS NOT COMPARABLE -- it carries 6.0y (2020-2026) against")
    say("    38.9y for US30Y, and that short window is a high-vol era. n printed beside it.")
    say("-" * 96)
    say("        " + "".join(f"{e:>9s}" for e in ETFS) + "      n(IEF)")
    table: dict[str, dict[str, float]] = {}
    for point, mat in YIELD_POINTS.items():
        if mat < 1.0:
            continue
        c = constant_maturity_return(y[point], mat)
        row = {}
        for etf in ETFS:
            row[etf] = reconcile(c, ret[etf].dropna())["corr"]
        table[point] = row
        n_ief = reconcile(c, ret["IEF"].dropna())["n"]
        say(f"{point:<8s}" + "".join(f"{row[e]:9.4f}" for e in ETFS) + f"  {n_ief:9d}")
    out["cross_table"] = table
    for etf in ETFS:
        cand = {p: r[etf] for p, r in table.items() if p != "US20Y"}
        best = max(cand, key=lambda p: cand[p])
        say(
            f"  best comparable point for {etf:<5s} ({ETFS[etf]:<22s}) = {best} @"
            f" {cand[best]:.4f}   (US20Y excluded: 6y sample)"
        )

    # ---- implied effective maturity: what maturity IS each ETF, per the vol ratio? ----
    say("\n" + "-" * 96)
    say("[5b] implied effective maturity -- the T at which the model's vol matches the ETF's.")
    say("     This is what pins the vol_ratio leg of the gate: if IEF is really an ~8y bucket,")
    say("     a 10y par point MUST be ~10-15% too volatile, and that is a fact about the")
    say("     benchmark's composition, not an error in the transform.")
    say("-" * 96)
    implied = {}
    for etf in ETFS:
        b = ret[etf].dropna()
        grid = {}
        for t in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0, 15.0, 18.0, 20.0, 25.0):
            src = "US10Y" if t >= 8.0 else "US5Y" if t >= 3.0 else "US2Y"
            m = reconcile(constant_maturity_return(y[src], t), b)
            grid[t] = m["vol_ratio"]
        best_t = min(grid, key=lambda t: abs(grid[t] - 1.0))
        implied[etf] = {"implied_maturity_years": best_t, "vol_ratio_there": grid[best_t]}
        say(
            f"  {etf:<5s} {ETFS[etf]:<22s} implied ~{best_t:>4.1f}y  (vol_ratio {grid[best_t]:.3f})"
        )
    out["implied_maturity"] = implied

    # ---- the construction ladder on the pre-registered pair, ON ONE FIXED SAMPLE ----
    say("\n" + "-" * 96)
    say("[6] construction ladder on the PRE-REGISTERED pair (US10Y vs IEF), one term at a time.")
    say("    ALL rungs are measured on the SAME date index (the intersection that the")
    say("    roll-down rung can support -- US7Y only starts 2009-02, the 7y having been")
    say("    discontinued 1993-2009). Without this control, adding the roll term also silently")
    say("    changes the sample and the two effects cannot be told apart.")
    say("-" * 96)
    variants: dict[str, dict[str, Any]] = {
        "M0 run-1 model (fixed D=8.0, 1/252)": dict(duration=8.0),
        "M1 + yield-dependent par-bond D": dict(),
        "M2 + convexity": dict(convexity=True),
        "M3 + roll-down (ages toward US7Y)": dict(
            convexity=True,
            roll_yield_pct=y[ROLL_NEIGHBOUR["US10Y"][0]],
            roll_maturity_gap=ROLL_NEIGHBOUR["US10Y"][1],
        ),
        "M4 + calendar-day carry/roll": dict(
            convexity=True,
            roll_yield_pct=y[ROLL_NEIGHBOUR["US10Y"][0]],
            roll_maturity_gap=ROLL_NEIGHBOUR["US10Y"][1],
            calendar_time=True,
        ),
    }
    built = {n: constant_maturity_return(y["US10Y"], 10.0, **kw) for n, kw in variants.items()}
    common = ret["IEF"].dropna().index
    for s in built.values():
        common = common.intersection(s.index)
    say(f"  common sample: {len(common)} days, {common[0].date()} -> {common[-1].date()}")
    say(f"{'variant':<38s} {'corr':>8s} {'vol_ratio':>10s} {'ann_diff':>10s} {'n':>7s}")
    ladder: dict[str, dict[str, Any]] = {}
    for name, s in built.items():
        m = reconcile(s.reindex(common), ret["IEF"].reindex(common))
        ladder[name] = m
        say(
            f"{name:<38s} {m['corr']:8.4f} {m['vol_ratio']:10.3f} {m['ann_diff']:+10.4f}"
            f" {m['n']:7d}"
        )
    out["ladder_us10y_ief"] = {
        "common_sample": [str(common[0].date()), str(common[-1].date())],
        "rows": ladder,
    }

    say("\n  same ladder on run 1's own pair (US30Y vs TLT), also on ONE common sample. The")
    say("  roll rung needs US20Y, which exists for 6.0y only, so this table is 2020-2026 and")
    say("  is reported for continuity, NOT as a 38y result:")
    v30: dict[str, dict[str, Any]] = {
        "M0 run-1 model (fixed D=16.0)": dict(duration=16.0),
        "M1 + yield-dependent par-bond D": dict(),
        "M2 + convexity": dict(convexity=True),
        "M3 + roll (toward US20Y)": dict(
            convexity=True,
            roll_yield_pct=y[ROLL_NEIGHBOUR["US30Y"][0]],
            roll_maturity_gap=ROLL_NEIGHBOUR["US30Y"][1],
        ),
    }
    built30 = {n: constant_maturity_return(y["US30Y"], 30.0, **kw) for n, kw in v30.items()}
    common30 = ret["TLT"].dropna().index
    for s in built30.values():
        common30 = common30.intersection(s.index)
    say(f"  common sample: {len(common30)} days, {common30[0].date()} -> {common30[-1].date()}")
    ladder30: dict[str, dict[str, Any]] = {}
    for name, s in built30.items():
        m = reconcile(s.reindex(common30), ret["TLT"].reindex(common30))
        ladder30[name] = m
        say(f"  {name:<40s} {m['corr']:8.4f} {m['vol_ratio']:10.3f} {m['ann_diff']:+10.4f}")
    out["ladder_us30y_tlt"] = {
        "common_sample": [str(common30[0].date()), str(common30[-1].date())],
        "rows": ladder30,
    }
    say("\n  and the full-38y US30Y vs TLT ladder WITHOUT the roll rung (no US20Y needed):")
    full30: dict[str, dict[str, Any]] = {}
    for name, kw in list(v30.items())[:3]:
        s = constant_maturity_return(y["US30Y"], 30.0, **kw)
        m = reconcile(s, ret["TLT"].dropna())
        full30[name] = m
        say(
            f"  {name:<40s} {m['corr']:8.4f} {m['vol_ratio']:10.3f} {m['ann_diff']:+10.4f}"
            f" n={m['n']}"
        )
    out["ladder_us30y_tlt_full"] = full30

    # ---- the gate ----
    say("\n" + "=" * 96)
    say("[7] PRE-REGISTERED ACCEPTANCE -- US10Y constructed vs IEF total return")
    say("    gate (fixed 2026-07-29, unchanged): corr >= 0.95 AND 0.9 <= vol_ratio <= 1.1")
    say("=" * 96)
    final = constant_maturity_return(
        y["US10Y"],
        10.0,
        convexity=True,
        roll_yield_pct=y[ROLL_NEIGHBOUR["US10Y"][0]],
        roll_maturity_gap=ROLL_NEIGHBOUR["US10Y"][1],
    )
    verdict = reconcile(final, ret["IEF"].dropna())
    # Excess over the short rate SET THE DAY BEFORE (``shift(1)``): the financing cost of holding
    # the bond through day t is the bill rate quoted at t-1, so a same-day rate would peek. It
    # barely moves this reported mean -- the short rate is smooth -- but the signal stage will
    # inherit this line, and that is exactly where the peek would stop being harmless.
    short = y["US3M"].reindex(final.index).ffill().shift(1)
    excess = final - short / (100.0 * TRADING_DAYS)
    out["acceptance"] = {
        "pair": "US10Y (constructed, M3) vs IEF (adjusted_close total return)",
        **verdict,
        "excess_ann_mean": round(float(excess.mean() * TRADING_DAYS), 5),
        "excess_ann_vol": round(float(excess.std() * np.sqrt(TRADING_DAYS)), 5),
    }
    say(f"  corr        {verdict['corr']:.4f}   (gate >= {GATE_CORR})")
    say(f"  vol_ratio   {verdict['vol_ratio']:.4f}   (gate {GATE_VOL_RATIO})")
    say(
        f"  ann_diff    {verdict['ann_diff']:+.4f}   (reported; ann vol model"
        f" {verdict['ann_vol_c']:.4f} vs bench {verdict['ann_vol_b']:.4f})"
    )
    say(f"  overlap     {verdict['n']} days, {verdict['start']} -> {verdict['end']}")
    ok = (
        verdict["corr"] >= GATE_CORR
        and GATE_VOL_RATIO[0] <= verdict["vol_ratio"] <= GATE_VOL_RATIO[1]
    )
    out["verdict"] = "VALIDATED" if ok else "NOT VALIDATED"
    say(f"\n  ==> {out['verdict']}")

    say("\n  per-decade (the ticket asks for a decade decomposition of whatever is judged):")
    decades: dict[str, dict[str, Any]] = {}
    j = pd.concat({"c": final, "b": ret["IEF"].dropna()}, axis=1, join="inner").dropna()
    for dec, grp in j.groupby(j.index.year // 10 * 10):
        if len(grp) < 250:
            continue
        d = {
            "n": len(grp),
            "corr": round(float(grp["c"].corr(grp["b"])), 4),
            "vol_ratio": round(float(grp["c"].std() / grp["b"].std()), 4),
            "ann_diff": round(float((grp["c"].mean() - grp["b"].mean()) * TRADING_DAYS), 5),
        }
        decades[f"{dec}s"] = d
        say(
            f"    {dec}s  n={d['n']:<5d} corr {d['corr']:.4f}  vol_ratio {d['vol_ratio']:.3f}"
            f"  ann_diff {d['ann_diff']:+.4f}"
        )
    out["acceptance_by_decade"] = decades

    say("\n  what the two failing legs actually are:")
    say(f"    corr      {verdict['corr']:.4f} vs 0.95 -- NOT the transform. [6] is the proof: on")
    say("              one controlled sample every refinement moves corr by <0.001, and a wrong")
    say("              transform would respond to being fixed. [4] shows the residual is not")
    say("              i.i.d. either (0.86 daily -> 0.98 at 21d non-overlapping; i.i.d. noise")
    say("              scales both variances by k and cannot do that). [3] finds a real clock")
    say("              offset (dy(t+1), t=-19.8) but [3b] recovers only ~+0.010 from it, so the")
    say("              remainder is transient ETF-vs-curve basis -- and the decade split says")
    say("              the same: 0.84 in the ZIRP 2010s vs 0.95 in the high-vol 2020s.")
    say(f"    vol_ratio {verdict['vol_ratio']:.4f} vs 1.10 -- IEF is a 7-10y BUCKET whose implied")
    say(
        f"              effective maturity is ~{out['implied_maturity']['IEF']['implied_maturity_years']:.0f}y"
        " (see [5b]), so a 10y par point is necessarily"
    )
    say("              ~12% more volatile. This leg compares two different maturities.")
    say("\n  NOT relaxing either number. The gate was pre-registered on 2026-07-29 and this run")
    say("  reports against it verbatim. What this run establishes is that the gate as written")
    say("  measures DAILY CLOCK ALIGNMENT BETWEEN TWO VENDORS and MATURITY MATCH -- neither of")
    say("  which is the property the pre-registered signal depends on, since that signal")
    say("  rebalances MONTHLY and the offset telescopes away by 21d. Re-specifying the")
    say("  criterion to the signal's own horizon would be a NEW pre-registration and is the")
    say("  ticket owner's call, not this run's. The signal is therefore NOT run.")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    logs = Path("research/logs")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / f"bond_recon_v2_{stamp}.json").write_text(json.dumps(out, indent=2, default=str))
    (logs / f"bond_recon_v2_{stamp}.txt").write_text("\n".join(lines))
    say(f"\nwrote research/logs/bond_recon_v2_{stamp}.{{json,txt}}")


if __name__ == "__main__":
    main()
