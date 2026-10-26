"""podAR -- CN commodity futures delivery-month natural-person forced exit (qs-2ytu.30).

ZERO-TRIAL prior measurement, holdout-separated: **2005-01-01 -> 2013-06-30 only**. No
``run_experiment``, no ledger rows, 0 trials charged. ``README.md`` is the pre-registration
(committed before any real-data run); every constant below is quoted from it.

Event = one near contract keyed to the date its natural-person holders must be flat (per-exchange
rulebook cutoff C). Trade = short near / long next over the N = 5 sessions ending at C, one unit
of notional per leg, full cost both legs (and 2x). Dose = log(near OI / near ADV20) at entry.

Data: per-contract files only via :func:`quant.data.crossasset.cn_futures_contracts` (fornax).
The loaded long frame is truncated at ``SAMPLE_END`` before anything else is computed; the
loader's derived ``settle`` column (built from the next row's ``pre_close``) is dropped unused.

Run on fornax (data host; zc env python, no uv)::

    FORNAX_DATASET=~/dataset PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        research/pods/podAR_cn_delivery_exit/prior.py

Offline smoke (CI-safe; planted positive control + null control)::

    uv run python research/pods/podAR_cn_delivery_exit/prior.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent

# ------------------------------------------------------------------ pre-registered (README) -----
FAMILY = "cn_fut_delivery_exit"  # family a future gate pod would charge; THIS pod charges 0
TRIALS_CHARGED = 0
SAMPLE_START = pd.Timestamp("2005-01-01")
SAMPLE_END = pd.Timestamp("2013-06-30")  # holdout boundary: nothing after this is loaded/used
FIRST_EVENT = pd.Timestamp("2005-03-01")  # C - 5 - 19 must sit on the archive calendar
EXCHANGES = ("XSGE", "XDCE", "XZCE")  # SHFE, DCE, ZCE commodity contracts (CCFX excluded)
N_WINDOW = 5  # sessions ending at the cutoff: enter close(C-5), exit close(C)
ADV_WINDOW = 20
MIN_MONEY = 2e7  # CNY 20m 20-session mean turnover, both legs, at entry
COMMISSION_BPS = 1.5  # per leg per side (podU precedent; cn commodity futures not in cost_profiles)
TICKS = 1.0  # slippage ticks per leg per side
TICK_BPS_CLIP = (0.2, 50.0)
SHFE_LTD3_FROM = pd.Period(
    "2011-07", freq="M"
)  # SHFE 交割细则 2011-03 修订 第四条, from 2107 contracts
DCE_TEXT_FROM = pd.Period("2007-11", freq="M")  # earliest DCE text found: 2007-10 交割细则 第四条
ADMIT_SHARPE = 0.44  # PM admission rule (quoted, not this pod's decision)
ADMIT_DOSE_T = 1.65
PPY_MONTHS = 12


# ------------------------------------------------------------------------------- rule dates ---
def cutoff_index(exch: str, ltd: pd.Timestamp, cal: pd.DatetimeIndex) -> tuple[int, str, bool]:
    """Calendar index of the cutoff C, the rule cell, and whether its rule text is pinned.

    SHFE delivery >= 2011-07: C = LTD - 3 sessions (zero lots after that close).
    Otherwise (DCE, ZCE, SHFE pre-2011-07 assumed): C = last session before the delivery month.
    """
    month = ltd.to_period("M")
    if exch == "XSGE" and month >= SHFE_LTD3_FROM:
        i_ltd = int(cal.searchsorted(ltd, side="right")) - 1
        return i_ltd - 3, "shfe_ltd_minus_3", True
    i_c = int(cal.searchsorted(month.to_timestamp(how="start"), side="left")) - 1
    if exch == "XSGE":
        return i_c, "shfe_month_end_assumed", False
    if exch == "XDCE":
        return i_c, "dce_month_end", month >= DCE_TEXT_FROM
    return i_c, "zce_month_end_assumed", False


def alt_cutoff_index(cell: str, ltd: pd.Timestamp, cal: pd.DatetimeIndex) -> int:
    """The *other* candidate cutoff (fingerprint only): month-end <-> LTD - 3."""
    if cell == "shfe_ltd_minus_3":
        month = ltd.to_period("M")
        return int(cal.searchsorted(month.to_timestamp(how="start"), side="left")) - 1
    return int(cal.searchsorted(ltd, side="right")) - 1 - 3


# --------------------------------------------------------------------------------- loading ---
def load_real() -> pd.DataFrame:
    from quant.data.crossasset import cn_futures_contracts

    t0 = time.time()
    long = cn_futures_contracts()
    long = long.drop(columns=["settle"], errors="ignore")
    long["date"] = pd.to_datetime(long["date"], utc=True).dt.tz_localize(None).dt.normalize()
    long = long.loc[(long["date"] >= SAMPLE_START) & (long["date"] <= SAMPLE_END)]  # HOLDOUT
    long = long.loc[long["exch"].isin(EXCHANGES)].reset_index(drop=True)
    print(f"loaded {long['code'].nunique()} contracts, {len(long)} rows ({time.time() - t0:.0f}s)")
    return long


def tick_bps_table(long: pd.DataFrame) -> dict[tuple[str, int], float]:
    """Absolute tick per (lineage, year): smallest recurring (>= 3x) positive close increment."""
    traded = long.loc[long["volume"] > 0, ["code", "lineage", "date", "close"]].sort_values(
        ["code", "date"]
    )
    d = traded.groupby("code")["close"].diff().abs().round(6)
    f = pd.DataFrame({"lin": traded["lineage"], "y": traded["date"].dt.year, "d": d})
    f = f.loc[np.isfinite(f["d"]) & (f["d"] > 0)]
    out: dict[tuple[str, int], float] = {}
    for (lin, y), v in f.groupby(["lin", "y"])["d"]:
        vals, counts = np.unique(v.to_numpy(), return_counts=True)
        rec = vals[counts >= 3]
        out[(str(lin), int(y))] = float(rec.min() if len(rec) else vals.min())
    return out


# ---------------------------------------------------------------------------------- events ---
@dataclass
class Leg:
    close0: float
    close1: float
    oi0: float
    adv_vol: float
    adv_money: float
    one_price: bool
    traded: bool


def _leg(frame: pd.DataFrame, d0: pd.Timestamp, d1: pd.Timestamp, adv_dates: Any) -> Leg | None:
    if d0 not in frame.index or d1 not in frame.index:
        return None
    r0, r1 = frame.loc[d0], frame.loc[d1]
    win = frame.reindex(adv_dates)
    return Leg(
        close0=float(r0["close"]),
        close1=float(r1["close"]),
        oi0=float(r0["open_interest"]) if pd.notna(r0["open_interest"]) else 0.0,
        adv_vol=float(win["volume"].fillna(0.0).mean()),
        adv_money=float(win["money"].fillna(0.0).mean()),
        one_price=bool(r0["high"] == r0["low"] or r1["high"] == r1["low"]),
        traded=bool(r0["volume"] > 0 and r1["volume"] > 0),
    )


def build_events(long: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    assert long["date"].max() <= SAMPLE_END, "holdout breach"
    cal = pd.DatetimeIndex(sorted(long["date"].unique()))
    frames = {c: g.set_index("date").sort_index() for c, g in long.groupby("code", sort=False)}
    meta = (
        long.groupby("code")
        .agg(exch=("exch", "first"), lineage=("lineage", "first"), expiry=("expiry", "first"))
        .reset_index()
    )
    by_lineage = {lin: g.sort_values("expiry") for lin, g in meta.groupby("lineage")}
    ticks = tick_bps_table(long)

    rows: list[dict[str, Any]] = []
    fingerprint: list[dict[str, Any]] = []
    skips: dict[str, dict[str, int]] = {ex: {} for ex in EXCHANGES}

    def skip(ex: str, why: str) -> None:
        skips[ex][why] = skips[ex].get(why, 0) + 1

    for m in meta.itertuples(index=False):
        ex, lin, ltd = str(m.exch), str(m.lineage), m.expiry
        if pd.isna(ltd):
            skip(ex, "no_expiry_in_meta")
            continue
        ltd = pd.Timestamp(ltd)
        if ltd > SAMPLE_END:
            continue  # cutoff outside the measurement sample (holdout or later)
        i_c, cell, pinned = cutoff_index(ex, ltd, cal)
        i0 = i_c - N_WINDOW
        if i_c < 0 or i0 - (ADV_WINDOW - 1) < 0 or cal[i_c] < FIRST_EVENT:
            skip(ex, "insufficient_history")
            continue
        d0, d1 = cal[i0], cal[i_c]
        adv_dates = cal[i0 - ADV_WINDOW + 1 : i0 + 1]
        near_f = frames[m.code]

        # rule fingerprint (OI only, no prices): log OI change in the pre-registered window vs
        # the alternative-cutoff window of the same length
        j_c = alt_cutoff_index(cell, ltd, cal)
        oi = near_f["open_interest"]
        if j_c - N_WINDOW >= 0:
            a0, a1, b0, b1 = d0, d1, cal[j_c - N_WINDOW], cal[j_c]
            vals = [oi.get(x, np.nan) for x in (a0, a1, b0, b1)]
            if all(pd.notna(v) for v in vals) and vals[0] > 0 and vals[2] > 0:
                fingerprint.append(
                    {
                        "cell": cell,
                        "rule_window": float(np.log(max(vals[1], 1.0) / vals[0])),
                        "alt_window": float(np.log(max(vals[3], 1.0) / vals[2])),
                    }
                )

        near = _leg(near_f, d0, d1, adv_dates)
        if near is None or not near.traded or near.oi0 <= 0:
            skip(ex, "near_untraded")
            continue
        cand = by_lineage[lin]
        cand = cand.loc[cand["expiry"] > ltd]
        best: tuple[str, Leg] | None = None
        for c in cand["code"]:
            leg = _leg(frames[c], d0, d1, adv_dates)
            if leg is None or not leg.traded or leg.oi0 <= 0:
                continue
            if best is None or leg.oi0 > best[1].oi0:
                best = (str(c), leg)
        if best is None:
            skip(ex, "no_next")
            continue
        nxt_code, nxt = best
        if near.adv_money < MIN_MONEY or nxt.adv_money < MIN_MONEY or near.adv_vol <= 0:
            skip(ex, "illiquid")
            continue
        if near.one_price or nxt.one_price:
            skip(ex, "one_price_session")
            continue

        tick_abs = ticks.get((lin, int(d0.year)), np.nan)

        def tbps(px: float, tick_abs: float = tick_abs) -> float:
            v = tick_abs / px * 1e4 if np.isfinite(tick_abs) and px > 0 else TICK_BPS_CLIP[1]
            return float(np.clip(v, *TICK_BPS_CLIP))

        tb_near, tb_next = tbps(near.close0), tbps(nxt.close0)
        r_near = near.close1 / near.close0 - 1.0
        r_next = nxt.close1 / nxt.close0 - 1.0
        gross = r_next - r_near  # short near / long next
        cost1 = 2.0 * ((COMMISSION_BPS + TICKS * tb_near) + (COMMISSION_BPS + TICKS * tb_next))
        cost2 = 2.0 * (
            (2 * COMMISSION_BPS + 2 * TICKS * tb_near) + (2 * COMMISSION_BPS + 2 * TICKS * tb_next)
        )
        rows.append(
            {
                "code": m.code,
                "next": nxt_code,
                "exch": ex,
                "lineage": lin,
                "cell": cell,
                "pinned": pinned,
                "entry": d0,
                "cutoff": d1,
                "month": d1.to_period("M"),
                "gross": gross,
                "net": gross - cost1 / 1e4,
                "net2x": gross - cost2 / 1e4,
                "cost_bps": cost1,
                "dose": float(np.log(near.oi0 / near.adv_vol)),
                "oi_share": near.oi0 / (near.oi0 + nxt.oi0),
                "near_oi_chg": float(
                    np.log(max(near_f["open_interest"].get(d1, 0.0), 1.0) / near.oi0)
                ),
            }
        )
    ev = pd.DataFrame(rows)
    assert ev.empty or ev["cutoff"].max() <= SAMPLE_END, "holdout breach"
    fp = pd.DataFrame(fingerprint)
    fp_out: dict[str, Any] = {}
    if not fp.empty:
        for cell, g in fp.groupby("cell"):
            fp_out[str(cell)] = {
                "n": len(g),
                "median_log_oi_chg_rule_window": _r(float(g["rule_window"].median())),
                "median_log_oi_chg_alt_window": _r(float(g["alt_window"].median())),
                "share_rule_window_faster": _r(float((g["rule_window"] < g["alt_window"]).mean())),
            }
    return ev, {
        "skips": skips,
        "rule_fingerprint": fp_out,
        "calendar": [str(cal[0].date()), str(cal[-1].date())],
    }


# ------------------------------------------------------------------------------- statistics ---
def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def ols_cluster(y: np.ndarray, x: np.ndarray, groups: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """OLS with CR1 cluster-robust standard errors."""
    n, k = x.shape
    xtx_inv = np.linalg.pinv(x.T @ x)
    beta = xtx_inv @ x.T @ y
    u = y - x @ beta
    meat = np.zeros((k, k))
    uniq = np.unique(groups)
    for g in uniq:
        s = groups == g
        sg = x[s].T @ u[s]
        meat += np.outer(sg, sg)
    g_n = len(uniq)
    adj = (g_n / max(g_n - 1, 1)) * ((n - 1) / max(n - k, 1))
    v = adj * xtx_inv @ meat @ xtx_inv
    return beta, np.sqrt(np.clip(np.diag(v), 0.0, None))


def mean_t(ev: pd.DataFrame, col: str) -> dict[str, float | None]:
    if len(ev) < 3:
        return {"mean": _r(float(ev[col].mean())) if len(ev) else None, "t": None}
    y = ev[col].to_numpy(float)
    b, se = ols_cluster(y, np.ones((len(y), 1)), ev["month"].astype(str).to_numpy())
    return {"mean": _r(float(b[0]), 6), "t": _r(float(b[0] / se[0]) if se[0] > 0 else np.nan, 3)}


def months_index(lo: pd.Period, hi: pd.Period) -> pd.PeriodIndex:
    return pd.period_range(lo, hi, freq="M")


def monthly_sharpe(ev: pd.DataFrame, col: str, months: pd.PeriodIndex) -> float | None:
    s = ev.groupby("month")[col].mean().reindex(months, fill_value=0.0) if len(ev) else None
    if s is None or len(s) < 6 or float(s.std()) == 0.0:
        return None
    return _r(float(s.mean() / s.std() * np.sqrt(PPY_MONTHS)), 3)


def dose_block(ev: pd.DataFrame) -> dict[str, Any]:
    if len(ev) < 10:
        return {"n": len(ev)}
    ev = ev.copy()
    ev["tercile"] = ev.groupby("exch")["dose"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 3, labels=False) if len(s) >= 3 else np.nan
    )
    terc = {}
    for t, g in ev.dropna(subset=["tercile"]).groupby("tercile"):
        terc[f"T{int(t) + 1}"] = {
            "n": len(g),
            "dose_median": _r(float(g["dose"].median()), 3),
            "gross_mean": _r(float(g["gross"].mean()), 6),
            "net_mean": _r(float(g["net"].mean()), 6),
        }
    exch_d = pd.get_dummies(ev["exch"], drop_first=False).astype(float).to_numpy()
    x = np.column_stack([ev["dose"].to_numpy(float), exch_d])
    b, se = ols_cluster(ev["net"].to_numpy(float), x, ev["month"].astype(str).to_numpy())
    # secondary diagnostic: OI share dose, same spec
    x2 = np.column_stack([ev["oi_share"].to_numpy(float), exch_d])
    b2, se2 = ols_cluster(ev["net"].to_numpy(float), x2, ev["month"].astype(str).to_numpy())
    return {
        "n": len(ev),
        "terciles_within_exchange": terc,
        "slope_net_per_log_dose": _r(float(b[0]), 6),
        "slope_t_month_clustered": _r(float(b[0] / se[0]) if se[0] > 0 else np.nan, 3),
        "diag_oi_share_slope": _r(float(b2[0]), 6),
        "diag_oi_share_t": _r(float(b2[0] / se2[0]) if se2[0] > 0 else np.nan, 3),
    }


def summarise(ev: pd.DataFrame, months: pd.PeriodIndex) -> dict[str, Any]:
    if ev.empty:
        return {"n_events": 0}
    return {
        "n_events": len(ev),
        "mean_window_return": {
            "gross": mean_t(ev, "gross"),
            "net": mean_t(ev, "net"),
            "net_2x_cost": mean_t(ev, "net2x"),
        },
        "hit_rate_net": _r(float((ev["net"] > 0).mean()), 3),
        "median_cost_bps_round_trip_both_legs": _r(float(ev["cost_bps"].median()), 2),
        "sharpe_monthly_bucket": {
            "gross": monthly_sharpe(ev, "gross", months),
            "net": monthly_sharpe(ev, "net", months),
            "net_2x_cost": monthly_sharpe(ev, "net2x", months),
        },
        "months_with_events": int(ev["month"].nunique()),
        "median_near_log_oi_change_in_window": _r(float(ev["near_oi_chg"].median()), 3),
    }


def analyse(ev: pd.DataFrame, diag: dict[str, Any]) -> dict[str, Any]:
    lo, hi = FIRST_EVENT.to_period("M"), SAMPLE_END.to_period("M")
    months = months_index(lo, hi)
    out: dict[str, Any] = {"all": summarise(ev, months)}
    out["all"]["dose"] = dose_block(ev)
    out["by_exchange"] = (
        {ex: {**summarise(g, months), "dose": dose_block(g)} for ex, g in ev.groupby("exch")}
        if len(ev)
        else {}
    )
    out["by_rule_cell"] = (
        {c: summarise(g, months) for c, g in ev.groupby("cell")} if len(ev) else {}
    )
    pinned = ev.loc[ev["pinned"]] if len(ev) else ev
    out["pinned_text_subset"] = {**summarise(pinned, months), "dose": dose_block(pinned)}
    years = {}
    if len(ev):
        for y in range(lo.year, hi.year + 1):
            ym = months[months.year == y]
            g = ev.loc[ev["month"].dt.year == y]
            years[str(y)] = {
                "n_events": len(g),
                "mean_net": _r(float(g["net"].mean()), 6) if len(g) else None,
                "sharpe_net_monthly_bucket": monthly_sharpe(g, "net", ym),
            }
    out["per_year"] = years
    net_sh = out["all"].get("sharpe_monthly_bucket", {}).get("net")
    dose_t = out["all"]["dose"].get("slope_t_month_clustered")
    out["admission_read"] = {
        "rule": f"PM: admit a gate pod iff early-period net Sharpe >= {ADMIT_SHARPE} AND dose t >= {ADMIT_DOSE_T}",
        "net_sharpe": net_sh,
        "dose_t": dose_t,
        "sharpe_clears": bool(net_sh is not None and net_sh >= ADMIT_SHARPE),
        "dose_t_clears": bool(dose_t is not None and dose_t >= ADMIT_DOSE_T),
    }
    out["admission_read"]["clears_both"] = bool(
        out["admission_read"]["sharpe_clears"] and out["admission_read"]["dose_t_clears"]
    )
    out.update(diag)
    return out


def header() -> dict[str, Any]:
    return {
        "pod": "podAR_cn_delivery_exit",
        "ticket": "qs-2ytu.30",
        "family_reserved_for_future_pod": FAMILY,
        "trials_charged": TRIALS_CHARGED,
        "run_experiment_calls": 0,
        "sample": "2005-01..2013-06",
        "holdout_reserved": "2013-07..2026-07 (gate pod); not loaded, printed or inspected",
        "prereg": {
            "window_sessions": N_WINDOW,
            "trade": "short near / long next (max-OI later same-lineage contract), 1 unit/leg, close(C-5)->close(C)",
            "dose": "log(near OI / near ADV20 volume) at C-5; terciles within exchange; OLS + exchange FE, month-clustered t",
            "liquidity": f"both legs 20-session mean money >= {MIN_MONEY:.0e} CNY; traded at C-5 and C; no one-price session",
            "cost": f"per leg per side {COMMISSION_BPS} bp + {TICKS} tick (2x: double); 4 fills/event",
            "sharpe": "monthly buckets by cutoff month, equal-weight event mean, empty months = 0, x sqrt(12)",
            "rule_cells": {
                "shfe_ltd_minus_3": "SHFE delivery >= 2011-07, 交割细则 2011-03 第四条 (pinned)",
                "shfe_month_end_assumed": "SHFE delivery <= 2011-06, prior rule text NOT found (data defect)",
                "dce_month_end": "DCE 交割细则 第四条, text pinned from 2007-10 copy",
                "zce_month_end_assumed": "ZCE 交割细则 第六条, earliest text 2014-08 (data defect in-sample)",
            },
        },
    }


# ------------------------------------------------------------------------------- synthetic ---
def synthetic_long(alpha_bps: float, seed: int) -> pd.DataFrame:
    """Fake per-contract archive: 3 exchanges x 4 lineages, planted near-cheapening in the window."""
    rng = np.random.default_rng(seed)
    cal = pd.bdate_range("2005-01-04", "2013-06-28")
    frames = []
    for ex, months_step in (("XSGE", 1), ("XDCE", 2), ("XZCE", 2)):
        for li in range(4):
            lin = f"{ex[1:3]}{li}"
            spot = 4000 * np.exp(np.cumsum(rng.normal(0, 0.012, len(cal))))
            for dm in pd.period_range("2005-06", "2013-06", freq=f"{months_step}M"):
                ms = cal[cal.to_period("M") == dm]
                if len(ms) < 12:
                    continue
                ltd = ms[9] if ex != "XSGE" else ms[11]
                live = (cal >= (dm - 12).to_timestamp()) & (cal <= ltd)
                idx = cal[live]
                basis = rng.normal(0, 0.01) + np.cumsum(rng.normal(0, 0.002, len(idx)))
                px = spot[live] * np.exp(basis)
                i_c, _, _ = cutoff_index(ex, ltd, cal)
                c_date = cal[i_c]
                oi = np.full(len(idx), rng.lognormal(10, 0.6))
                vol = oi * rng.lognormal(-2.0, 0.7)
                dose_z = (np.log(oi[0] / vol[0]) - 2.0) / 0.7
                eff = alpha_bps * (1.0 + dose_z) / 1e4
                j = int(np.searchsorted(idx, c_date))
                ramp = np.clip((np.arange(len(idx)) - (j - N_WINDOW)) / N_WINDOW, 0.0, 1.0)
                px = np.round(px * np.exp(-eff * ramp))
                vol = np.round(vol * rng.lognormal(0, 0.3, len(idx))) + 1
                frames.append(
                    pd.DataFrame(
                        {
                            "date": idx,
                            "code": f"{lin}{dm.strftime('%y%m')}.{ex}",
                            "variety": lin,
                            "lineage": lin,
                            "exch": ex,
                            "expiry": ltd,
                            "open": px,
                            "high": px + 2,
                            "low": px - 2,
                            "close": px,
                            "volume": vol,
                            "money": vol * px * 10,
                            "open_interest": oi,
                        }
                    )
                )
    return pd.concat(frames, ignore_index=True)


# ------------------------------------------------------------------------------------- main ---
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline planted/null controls")
    args = ap.parse_args()
    if args.synthetic:
        res: dict[str, Any] = {**header(), "mode": "synthetic"}
        for name, alpha in (("positive_control", 60.0), ("null_control", 0.0)):
            ev, diag = build_events(synthetic_long(alpha, seed=7))
            a = analyse(ev, diag)
            res[name] = {
                "planted_alpha_bps": alpha,
                "n_events": a["all"]["n_events"],
                "net_sharpe": a["all"]["sharpe_monthly_bucket"]["net"],
                "gross_sharpe": a["all"]["sharpe_monthly_bucket"]["gross"],
                "dose_t": a["all"]["dose"]["slope_t_month_clustered"],
                "skips": a["skips"],
            }
            print(name, json.dumps(res[name], default=str))
        pos, null = res["positive_control"], res["null_control"]
        res["controls_ok"] = bool(
            (pos["dose_t"] or 0) > 2.0
            and (pos["gross_sharpe"] or 0) > 1.0
            and abs(null["dose_t"] or 0) < 2.5
            and (null["net_sharpe"] or 0) < 0.3
        )
        (HERE / "results_synthetic.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
        print("controls_ok:", res["controls_ok"])
        return
    long = load_real()
    ev, diag = build_events(long)
    res = {**header(), "mode": "real", **analyse(ev, diag)}
    (HERE / "prior_2005_2013.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(json.dumps(res["all"], indent=1, default=str))
    print(json.dumps(res["admission_read"], indent=1))


if __name__ == "__main__":
    main()
