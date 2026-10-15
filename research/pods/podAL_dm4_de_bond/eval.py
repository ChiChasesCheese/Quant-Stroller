"""Pod AL -- DE-bond leg depth routing on the CONFIRMED DM4 book as podAK left it (variant A).

Pre-registration: ``README.md`` in this directory (committed and pushed before any real-data run).

0 alpha trials: podAC's weight panel, podAD's listings + podAK's adopted CA routing (XIU, XBB x
s^CA), cost (2.8 bp), capital ($500k) and engine config are reused unchanged. The one variant (D)
changes only which Xetra listing carries DE_BOND: EXHD, selected by median on-exchange notional
alone (README), at the PIT duration-matched notional s^DE_m = beta(EXHC)/beta(EXHD) vs the DE 5y
CMT. A held-book drift > 0.5 pp TE to the index targets stops D before any engine run (P0).
Family ``pension_rebal`` stays at k = 3; no ledger row.

Three modes (mirrors podAD/podAK: fornax builds the inputs, the engine runs locally)::

    FORNAX_DIR=workspace/zc/pods-run-podAL scripts/pod_fleet.sh run podAL_dm4_de_bond   # dump
    uv run python research/pods/podAL_dm4_de_bond/eval.py --gate
    uv run python research/pods/podAL_dm4_de_bond/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PODAD_DIR = HERE.parent / "podAD_pension_exec"
PODAK_DIR = HERE.parent / "podAK_dm4_ca_liquidity"

FAMILY = "pension_rebal"
N_TRIALS = 3  # inherited from podAC (#748) / podAD (#751) / podAK (#758); this pod charges 0
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed

# --- pre-registered (README) -- nothing below is swept ----------------------------------------
OOS_START, PANEL_END = "2011-05-10", "2026-07-02"
B0_FULL_START = "2009-06-04"
FEE_BPS, FEE_2X_BPS = 2.8, 5.6
HEADLINE = "headline_usd_500k"
CAPITALS = {HEADLINE: 500_000.0, "diag_usd_100k": 100_000.0, "diag_usd_10m": 10_000_000.0}
G1_MIN_GAP_SHRINK_BPS = 2.0  # ticket qs-2ytu.24 (podAK used 5.0)
TE_TOL = 0.005  # 0.5 pp (P0 on the held book, G2 on the executed book)
PODAD_GATE = {"gap_bps": 200.0, "e3_sharpe": 0.304, "max_stale_share": 0.01}
PODAK_PUBLISHED_A = {"e2_gap_bps": -2.3, "e1_gap_bps": 0.4, "oos_e2e_sharpe": 0.703}

XIU, XBB, XSB = ("TO", "XIU"), ("TO", "XBB"), ("TO", "XSB")
EXHC, EXHD = ("XETRA", "EXHC"), ("XETRA", "EXHD")
#: README "Selection rule": podAD's committed median daily notional (USD m), name-based Bund flag
SELECTION = {
    "XETRA/EXHE": {"name": "iShares Pfandbriefe UCITS ETF (DE)", "bund": False, "adv_m": 0.532},
    "XETRA/EXHD": {
        "name": "iShares eb.rexx Government Germany 5.5-10.5yr",
        "bund": True,
        "adv_m": 0.281,
    },
    "XETRA/EXHB": {
        "name": "iShares eb.rexx Government Germany 1.5-2.5yr",
        "bund": True,
        "adv_m": 0.231,
    },
    "XETRA/EXHC": {
        "name": "iShares eb.rexx Government Germany 2.5-5.5yr",
        "bund": True,
        "adv_m": 0.137,
    },
    "XETRA/EXX6": {
        "name": "iShares eb.rexx Government Germany 10.5+yr",
        "bund": True,
        "adv_m": 0.107,
    },
    "XETRA/DBXG": {
        "name": "Xtrackers II Eurozone Government Bond 25+",
        "bund": False,
        "adv_m": 0.066,
    },
}
INCUMBENT = "XETRA/EXHC"
LOCAL_CLOSES = (XSB, XBB, EXHC, EXHD)  # local-ccy closes for the two duration scales
FX_SERIES = {"CAD": "USDCAD", "EUR": "USDEUR"}  # local units per USD (raw SOT FOREX)

#: variant -> (listing overrides on top of podAD's, which bond columns get a duration scale)
VARIANTS: dict[str, dict[str, Any]] = {
    "A0": {"override": {"CA_EQ": XIU, "CA_BOND": XBB}, "scale": ("CABOND",)},
    "D": {
        "override": {"CA_EQ": XIU, "CA_BOND": XBB, "DE_BOND": EXHD},
        "scale": ("CABOND", "DEBOND"),
    },
}
SLEEVES = {"CAD": ("CAEQ", "CABOND"), "EUR": ("DEEQ", "DEBOND")}


def select_listing() -> str:
    """README rule: highest committed median notional among Bund-named candidates, not EXHC."""
    elig = {k: v for k, v in SELECTION.items() if v["bund"] and k != INCUMBENT}
    return max(elig, key=lambda k: float(elig[k]["adv_m"]))


def _load(name: str, path: Path) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _ad() -> Any:
    return _load("podad_eval", PODAD_DIR / "eval.py")


def _ak() -> Any:
    """podAK's eval module: bond_scale, run_engine, held_vector, index_target, TE helpers."""
    return _load("podak_eval", PODAK_DIR / "eval.py")


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(pd.to_datetime(idx))
    return (d.tz_convert(None) if d.tz is not None else d).normalize()


def lname(lst: tuple[str, str]) -> str:
    return f"{lst[0]}/{lst[1]}"


def variant_listings(v: str) -> dict[str, tuple[str, str]]:
    return {**_ak().PODAD_LISTINGS, **VARIANTS[v]["override"]}


# ===================================================================================== dump ==
def dump() -> int:
    """fornax: research panel + weights (podAD's recipe), every listing's USD bars, local closes
    for the duration scales, and the FX series for the residual report."""
    from quant.data.quality import audit_bars

    ad = _ad()
    from instruments import Listing, fx_local_per_usd, load_listing, to_usd_bars  # podAD's

    br = ad._breadth()
    INPUTS.mkdir(exist_ok=True)
    close, diag = br.build_panel(br.PRIMARY, "1996-03-01")
    w = br.pooled_weights(close, br.PRIMARY)
    oos = ad.research_net(close, w, FEE_BPS)
    receipt = ad._ann(oos[oos.index >= pd.Timestamp(OOS_START, tz="UTC")], 258)
    print(f"receipt: research OOS net Sharpe {receipt['sharpe']:.4f} vs podAC 0.7452")
    close.to_parquet(INPUTS / "research_close.parquet")
    w.to_parquet(INPUTS / "weights.parquet")
    listings = sorted({lst for v in VARIANTS for lst in variant_listings(v).values()} | {XSB})
    parts, local, info, audits = [], [], {}, {}
    for ex, code in listings:
        raw = load_listing(Listing(ex, code))
        usd, meta = to_usd_bars(raw, ex)
        name = lname((ex, code))
        info[name] = {**meta, "rows": len(usd), "first": str(usd["ts"].min().date())}
        win = usd[usd["ts"] >= pd.Timestamp("2009-01-01", tz="UTC")].reset_index(drop=True)
        rep = audit_bars(win[["ts", "open", "high", "low", "close", "volume"]])
        audits[name] = {
            "worst": rep.worst.value,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in rep.checks
                if c.severity.value != "ok"
            ],
        }
        parts.append(usd.assign(listing=name))
        if (ex, code) in LOCAL_CLOSES:
            local.append(raw[["ts", "close"]].assign(listing=name))
    pd.concat(parts, ignore_index=True).to_parquet(INPUTS / "bars.parquet")
    pd.concat(local, ignore_index=True).to_parquet(INPUTS / "local_close.parquet")
    fx = pd.DataFrame({ccy: fx_local_per_usd(s) for ccy, s in FX_SERIES.items()})
    fx.to_parquet(INPUTS / "fx.parquet")
    meta_out = {
        "git": ad._git_head(),
        "panel": diag["panel"],
        "research_oos_receipt": receipt,
        "listings": info,
        "audit_bars": audits,
        "fx": FX_SERIES,
    }
    (INPUTS / "meta.json").write_text(json.dumps(meta_out, indent=2, default=str))
    print(
        json.dumps(
            {"listings": info, "audit_worst": {k: a["worst"] for k, a in audits.items()}},
            indent=1,
            default=str,
        )
    )
    print(f"dumped -> {INPUTS}")
    return 0


# ============================================================================ the variants ==
def scale_series(
    cmt: pd.Series, old_local: pd.Series, new_local: pd.Series, months: pd.PeriodIndex
) -> pd.DataFrame:
    """podAK's rule verbatim (``bond_scale``): s_m = beta(old)/beta(new) vs the CMT TR leg."""
    s = _ak().bond_scale(cmt, old_local, new_local, months)
    return s.rename(columns={"beta_xsb": "beta_old", "beta_xbb": "beta_new"})


def unscalable_held_rows(wu: pd.DataFrame, s: pd.DataFrame, col: str, start: str) -> int:
    sm = s["s"].reindex([str(p) for p in pd.DatetimeIndex(wu.index).to_period("M")]).to_numpy()
    held = (wu[col].to_numpy() != 0.0) & (wu.index >= pd.Timestamp(start))
    return int((held & np.isnan(sm)).sum())


def build_variant(
    v: str,
    w: pd.DataFrame,
    bars_by_listing: dict[str, pd.DataFrame],
    scales: dict[str, pd.DataFrame],
) -> tuple[
    pd.DataFrame, dict[str, pd.DataFrame], dict[str, set[pd.Timestamp]], pd.DatetimeIndex, dict
]:
    ad, ak = _ad(), _ak()
    legs = variant_listings(v)
    raw = {leg: bars_by_listing[lname(lst)] for leg, lst in legs.items()}
    bars, stale, union = ad.carry_onto_union(raw)
    wu = ad.weights_on(w, union)
    start = max(B0_FULL_START, str(union.min().date()))
    unscaled = {}
    for col in VARIANTS[v]["scale"]:
        unscaled[col] = unscalable_held_rows(wu, scales[col], col, start)
        wu = ak.apply_bond_scale(wu, scales[col], col=col)
    return wu, bars, stale, union, unscaled


# ============================================================================ residual (FX) ==
def fx_residual(
    wu: pd.DataFrame, fx_local_per_usd: pd.Series, cols: tuple[str, str], start: str, end: str
) -> dict[str, Any]:
    """README "Report-only": net local-ccy weight w_EQ + w_BOND(scaled) and its FX P&L
    net_{t-1} * r_t, r_t = return of the local currency in USD (fx = local per USD)."""
    ak = _ak()
    net = wu[list(cols)].sum(axis=1)
    f = fx_local_per_usd.copy()
    f.index = _naive(f.index)
    f = f[~f.index.duplicated(keep="last")]
    f = f.reindex(f.index.union(net.index)).ffill().reindex(net.index)
    r_ccy = (f.shift(1) / f - 1.0).fillna(0.0)
    pnl = (net.shift(1, fill_value=0.0) * r_ccy).rename("pnl")
    net_s, pnl_s = ak._slice(net, start, end), ak._slice(pnl, start, end)
    ppy = len(pnl_s) / max((pnl_s.index[-1] - pnl_s.index[0]).days / 365.25, 1e-9)
    open_ = net_s.abs() > 1e-12
    a = net_s.abs()[open_]
    return {
        "span": [start, end],
        "open_row_share": float(open_.mean()),
        "abs_net_when_open": {
            "median": float(a.median()) if len(a) else 0.0,
            "mean": float(a.mean()) if len(a) else 0.0,
            "max": float(a.max()) if len(a) else 0.0,
        },
        "time_avg_abs_net": float(net_s.abs().mean()),
        "size_usd_median_when_open": {
            k: float(a.median()) * cap if len(a) else 0.0 for k, cap in CAPITALS.items()
        },
        "pnl_ann_bps": float(pnl_s.mean() * ppy * 1e4),
        "pnl_ann_vol_bps": float(pnl_s.std() * np.sqrt(ppy) * 1e4),
        "pnl_cum_pct": float(((1.0 + pnl_s).prod() - 1.0) * 100),
        "pnl_weekly_te_contrib_pp": float(
            ak.weekly_te(pnl_s, pd.Series(0.0, index=pnl_s.index)) * 100
        ),
        "pnl_ann_bps_by_fold": {
            f"{lo}..{hi}": float(ak._slice(pnl_s, lo, hi).mean() * ppy * 1e4)
            for lo, hi in ak.PODAC_FOLDS
        },
    }


# ===================================================================================== gate ==
def run_gate(
    w: pd.DataFrame,
    rc: pd.DataFrame,
    bars_by_listing: dict[str, pd.DataFrame],
    scales: dict[str, pd.DataFrame],
    audit_worst: dict[str, str],
    *,
    headline_only: bool = False,
) -> dict[str, Any]:
    """A0 first, then D: P0 held-book TE stop, then the engine grid, then G1-G3."""
    ak = _ak()
    tgt_oos = ak.index_target(rc, w, OOS_START, PANEL_END, FEE_BPS)
    out: dict[str, Any] = {"variants": {}}
    a0_held_te: float | None = None
    a0_oos: dict[str, Any] | None = None
    a0_e2e_r: pd.Series | None = None
    for v in VARIANTS:
        print(f"== variant {v}", flush=True)
        legs = variant_listings(v)
        wu, bars, stale, union, unscaled = build_variant(v, w, bars_by_listing, scales)
        full_start = max(B0_FULL_START, str(union.min().date()))
        leg_names = {leg.replace("_", ""): lname(lst) for leg, lst in legs.items()}
        held_te = ak.weekly_te(ak.held_vector(wu, bars, OOS_START, PANEL_END, FEE_BPS), tgt_oos)
        rec: dict[str, Any] = {
            "listings": {k: lname(x) for k, x in legs.items()},
            "full_start": full_start,
            "p0_held_book_te_idx_weekly": held_te,
            "unscalable_held_rows_in_span": unscaled,
            "stale_bars_per_leg": {k: len(x) for k, x in stale.items()},
            "audit_worst": {lname(x): audit_worst.get(lname(x), "n/a") for x in legs.values()},
        }
        rec["_wu"] = wu  # dropped before writing; used by the residual report
        if v == "A0":
            a0_held_te = held_te
        else:
            assert a0_held_te is not None
            rise = held_te - a0_held_te
            rec["p0_held_book_te_rise"] = rise
            rec["p0_stop"] = bool(rise > TE_TOL)
            print(f"  P0 held-book TE {held_te:.4f} vs A0 {a0_held_te:.4f} rise {rise:+.4f}")
            if rec["p0_stop"]:
                rec["status"] = "STOPPED_P0"
                rec["note"] = (
                    "held book drifts from the index targets by more than 0.5 pp TE vs A0: a "
                    "charged arm, so it was not run through the engine (no Sharpe/CAGR)"
                )
                out["variants"][v] = rec
                continue
        runs: dict[str, Any] = {"full": {}, "oos": {}}
        e2e_oos_r = None
        for name, cap in CAPITALS.items():
            if headline_only and name != HEADLINE:
                continue
            for win, start in (("full", full_start), ("oos", OOS_START)):
                tgt = tgt_oos if win == "oos" else ak.index_target(rc, w, start, PANEL_END, FEE_BPS)
                r, e2e_r = ak.run_engine(
                    wu,
                    bars,
                    stale,
                    start,
                    PANEL_END,
                    capital=cap,
                    fee=FEE_BPS,
                    target=tgt,
                    leg_names=leg_names,
                )
                runs[win][name] = r
                if win == "oos" and name == HEADLINE:
                    e2e_oos_r = e2e_r
        if not headline_only:
            for win, start in (("full", full_start), ("oos", OOS_START)):
                tgt = ak.index_target(rc, w, start, PANEL_END, FEE_2X_BPS)
                runs[win]["diag_headline_2x_cost"], _ = ak.run_engine(
                    wu,
                    bars,
                    stale,
                    start,
                    PANEL_END,
                    capital=CAPITALS[HEADLINE],
                    fee=FEE_2X_BPS,
                    target=tgt,
                    leg_names=leg_names,
                )
        rec["runs"] = runs
        rec["status"] = "RAN"
        if v == "A0":
            a0_oos, a0_e2e_r = runs["oos"][HEADLINE], e2e_oos_r
        else:
            assert a0_oos is not None and a0_e2e_r is not None and e2e_oos_r is not None
            rec["te_e2e_vs_A0_e2e_weekly"] = ak.weekly_te(e2e_oos_r, a0_e2e_r)
            rec["judgement"] = judge(rec, a0_oos)
        out["variants"][v] = rec
    out["verdict_D"] = verdict(out["variants"].get("D"))
    return out


def judge(rec: dict[str, Any], a0: dict[str, Any]) -> dict[str, Any]:
    full, oos = rec["runs"]["full"][HEADLINE], rec["runs"]["oos"][HEADLINE]
    shrink = abs(a0["gap_bps"]) - abs(oos["gap_bps"])
    te_rise = oos["te_idx_weekly"] - a0["te_idx_weekly"]
    g3 = {
        "E1_full_abs_gap_le_200": abs(full["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E2_oos_abs_gap_le_200": abs(oos["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E3_oos_e2e_sr_ge_0.304": oos["e2e"]["sharpe"] >= PODAD_GATE["e3_sharpe"],
        "E4_no_denials": all(
            h["denied_or_rejected"] == 0 and h["risk_denied"] == 0 and h["lot_skips"] == 0
            for h in (full, oos)
        ),
        "V1_no_audit_fail": all(a != "fail" for a in rec["audit_worst"].values()),
        "V2_stale_le_1pct": max(full["stale_fill_share"], oos["stale_fill_share"])
        <= PODAD_GATE["max_stale_share"],
    }
    checks = {
        "G1_e2_gap_shrink_ge_2bps": shrink >= G1_MIN_GAP_SHRINK_BPS,
        "G2_te_idx_rise_le_0.5pp": te_rise <= TE_TOL,
        "G3_podAD_gate_holds": all(g3.values()),
    }
    return {
        "e2_gap_bps": oos["gap_bps"],
        "a0_e2_gap_bps": a0["gap_bps"],
        "e2_gap_shrink_bps": shrink,
        "te_idx_weekly": oos["te_idx_weekly"],
        "a0_te_idx_weekly": a0["te_idx_weekly"],
        "te_idx_rise": te_rise,
        "checks": checks,
        "g3_detail": g3,
        "passes": all(checks.values()),
    }


def verdict(rec: dict[str, Any] | None) -> str:
    if rec is None:
        return "DATA-BLOCKED (D not built)"
    if rec["status"] == "STOPPED_P0":
        return f"STOPPED (P0 held-book TE rise {rec['p0_held_book_te_rise'] * 100:+.2f} pp)"
    j = rec["judgement"]
    failed = [k for k, x in j["checks"].items() if not x]
    return (
        f"{'ADOPT' if j['passes'] else 'NO-ADOPT'} (E2 gap {j['a0_e2_gap_bps']:+.1f} -> "
        f"{j['e2_gap_bps']:+.1f}, shrink {j['e2_gap_shrink_bps']:+.1f} bps; TE_idx rise "
        f"{j['te_idx_rise'] * 100:+.2f} pp{'; failed ' + ', '.join(failed) if failed else ''})"
    )


# ============================================================================== report-only ==
def residual_report(res: dict[str, Any], fx: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for v, rec in res["variants"].items():
        wu = rec["_wu"]
        out[v] = {
            ccy: {
                win: fx_residual(wu, fx[ccy], cols, start, PANEL_END)
                for win, start in (("oos", OOS_START), ("full", rec["full_start"]))
            }
            for ccy, cols in SLEEVES.items()
        }
    return out


def deploy_spec(
    rec: dict[str, Any],
    bars_by_listing: dict[str, pd.DataFrame],
    scales: dict[str, pd.DataFrame],
    scaled: tuple[str, ...],
) -> list[dict[str, Any]]:
    """One row per leg: listing, scale rule, median |weight| when held, typical ticket per tier,
    and the listing's median daily USD notional over OOS (its own print days)."""
    wu = _ak()._slice(rec["_wu"], OOS_START, PANEL_END)
    rows = []
    for leg, lst in rec["listings"].items():
        col = leg.replace("_", "")
        a = wu[col].abs()
        a = a[a > 1e-12]
        b = bars_by_listing[lst]
        d = _naive(pd.Index(b["ts"]))
        m = (d >= pd.Timestamp(OOS_START)) & (d <= pd.Timestamp(PANEL_END))
        notional = b["close"].to_numpy(dtype=float) * b["volume"].to_numpy(dtype=float)
        adv = float(np.median(notional[m])) if m.any() else 0.0
        rule = "unscaled"
        if col in scaled:  # the variant's own scaled columns (label fix after run 1)
            ss = scales[col]["s"].dropna()
            rule = f"x s_m (PIT 156w beta ratio vs CMT; median {ss.median():.3f})"
        med_w = float(a.median()) if len(a) else 0.0
        rows.append(
            {
                "leg": leg,
                "listing": lst,
                "scale_rule": rule,
                "median_abs_weight_when_held": med_w,
                "ticket_usd": {k: med_w * cap for k, cap in CAPITALS.items()},
                "median_daily_notional_usd_oos": adv,
                "headline_ticket_vs_median_day": med_w * CAPITALS[HEADLINE] / adv if adv else None,
            }
        )
    return rows


def s_summary(s: pd.DataFrame) -> dict[str, Any]:
    x = s["s"].dropna()
    q = x.quantile([0.05, 0.5, 0.95])
    return {
        "months": len(x),
        "median": float(q[0.5]),
        "p05": float(q[0.05]),
        "p95": float(q[0.95]),
        "min": float(x.min()),
        "max": float(x.max()),
        "median_beta_old": float(s["beta_old"].median()),
        "median_beta_new": float(s["beta_new"].median()),
    }


def compute_scales(
    rc: pd.DataFrame, lc: dict[str, pd.Series], w: pd.DataFrame
) -> dict[str, pd.DataFrame]:
    months = _ak().months_of(w)
    return {
        "CABOND": scale_series(rc["CA_BOND"], lc[lname(XSB)], lc[lname(XBB)], months),
        "DEBOND": scale_series(rc["DE_BOND"], lc[lname(EXHC)], lc[lname(EXHD)], months),
    }


def strip_private(res: dict[str, Any]) -> dict[str, Any]:
    for rec in res["variants"].values():
        rec.pop("_wu", None)
    return res


def de_slip(rec: dict[str, Any]) -> float:
    fbl = rec["runs"]["oos"][HEADLINE]["fills_by_leg"]
    return float(
        sum(
            v["slippage_vs_close_bps_of_book_per_year"]
            for k, v in fbl.items()
            if k.startswith("DEBOND")
        )
    )


# ================================================================================ synthetic ==
def synthetic_world(
    *, thin_de: bool
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame], pd.DataFrame]:
    """podAK's synthetic world (podAC's planted ``rebal`` effect; XIU, XBB) plus a synthetic
    EXHD = 2x the DE_BOND leg's return + noise (true s ~ 0.5), and random-walk FX. ``thin_de``
    gives EXHC a real bar range and a thin volume so a $125k leg walks the bar."""
    close, w, bars = _ak().synthetic_world(thin_ca=False)
    rng = np.random.default_rng(23)
    xd = bars[lname(EXHC)].copy()
    r = pd.Series(xd["close"].to_numpy()).pct_change().fillna(0.0).to_numpy()
    px = 60.0 * np.cumprod(1.0 + 2.0 * r + rng.normal(0.0, 0.0005, len(r)))
    xd[["open", "high", "low", "close"]] = np.repeat(px[:, None], 4, axis=1)
    bars[lname(EXHD)] = xd
    if thin_de:
        b = bars[lname(EXHC)]
        c = b["close"].to_numpy()
        b["open"] = np.r_[c[0], c[:-1]]
        b["high"] = np.maximum(b["open"], c) * 1.004
        b["low"] = np.minimum(b["open"], c) * 0.996
        b["volume"] = 4_000.0
    idx = _naive(close.index).unique()
    fx = pd.DataFrame(
        {ccy: 1.3 * np.cumprod(1.0 + rng.normal(0.0, 0.004, len(idx))) for ccy in FX_SERIES},
        index=idx,
    )
    return close, w, bars, fx


def residual_unit_control() -> dict[str, Any]:
    """A constant net +0.1 local position and a currency that appreciates exactly 1 bp/day vs
    USD must book 0.1 bp/day of residual P&L."""
    idx = pd.bdate_range("2012-01-02", "2013-12-31")
    wu = pd.DataFrame({"CAEQ": 0.25, "CABOND": -0.15}, index=idx)
    fx = pd.Series(1.3 / np.cumprod(np.full(len(idx), 1.0001)), index=idx)
    rep = fx_residual(wu, fx, ("CAEQ", "CABOND"), "2012-01-02", "2013-12-31")
    expect = 0.1 * 1e-4 * (len(idx) / ((idx[-1] - idx[0]).days / 365.25)) * 1e4
    return {
        **{k: rep[k] for k in ("pnl_ann_bps", "abs_net_when_open", "open_row_share")},
        "expected_pnl_ann_bps": expect,
        "ok": bool(
            abs(rep["pnl_ann_bps"] - expect) < 0.02 * expect
            and abs(rep["abs_net_when_open"]["median"] - 0.1) < 1e-12
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--gate", action="store_true", help="local: run the engine on exec_inputs/")
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    sel = select_listing()
    assert sel == lname(EXHD), f"selection rule picks {sel}, README pre-registered EXHD"
    result: dict[str, Any] = {
        "pod": "podAL_dm4_de_bond",
        "ticket": "qs-2ytu.24",
        "parent_pods": {
            "podAC": "#748 (research)",
            "podAD": "#751 (execution, confirmed)",
            "podAK": "#758 (CA routing, variant A adopted)",
        },
        "family": FAMILY,
        "n_trials": N_TRIALS,
        "n_trials_new_this_pod": 0,
        "trial_accounting": "0-trial execution routing on the confirmed book: same weights, "
        "signal, cost, capital; DE_BOND listing only, at a PIT rate-matched notional; held-book "
        "drift > 0.5 pp TE is stopped at P0, never run; no ledger row",
        "pre_registration": "research/pods/podAL_dm4_de_bond/README.md",
        "selection": {
            "candidates": SELECTION,
            "incumbent": INCUMBENT,
            "selected": sel,
            "rule": "max committed median daily notional among Bund-named, != EXHC",
        },
        "variants": {
            k: {
                "listings": {kk: lname(x) for kk, x in variant_listings(k).items()},
                "scaled_columns": list(VARIANTS[k]["scale"]),
            }
            for k in VARIANTS
        },
        "thresholds": {
            "G1_min_e2_gap_shrink_bps": G1_MIN_GAP_SHRINK_BPS,
            "P0_G2_max_te_idx_rise": TE_TOL,
            "G3_podAD_gate": PODAD_GATE,
        },
        "fee_bps": FEE_BPS,
        "market": _ak().MARKET,
    }
    if args.synthetic:
        controls: dict[str, Any] = {}
        close, w, bars, fx = synthetic_world(thin_de=False)
        lc = {k: _ak().local_series(bars, lst) for k, lst in ((lname(x), x) for x in LOCAL_CLOSES)}
        scales = compute_scales(close, lc, w)
        ss = s_summary(scales["DEBOND"])
        controls["de_scale_recovery"] = {**ss, "ok": bool(abs(ss["median"] - 0.5) < 0.05)}
        controls["residual_unit"] = residual_unit_control()
        print("== synthetic pipeline (deep bars; P0 enforced)", flush=True)
        pipe = run_gate(w, close, bars, scales, {}, headline_only=True)
        pipe["fx_residual"] = residual_report(pipe, fx)
        controls["pipeline_deep"] = strip_private(pipe)
        controls["pipeline_deep"]["ok"] = pipe["variants"]["D"]["status"] == "RAN"
        print("== synthetic thin-EXHC control", flush=True)
        close_t, w_t, bars_t, _ = synthetic_world(thin_de=True)
        thin = run_gate(w_t, close_t, bars_t, scales, {}, headline_only=True)
        a0s, ds = de_slip(thin["variants"]["A0"]), de_slip(thin["variants"]["D"])
        controls["thin_de"] = {
            "de_slippage_bps_A0_exhc": a0s,
            "de_slippage_bps_D_exhd": ds,
            "verdict_D": thin["verdict_D"],
            # mechanism only, as podAK's thin-CA control (the synthetic gap is not evidence)
            "ok": bool(a0s > 0.5 and ds < a0s),
        }
        result["controls"] = controls
        result["controls_ok"] = all(
            c["ok"] for c in controls.values() if isinstance(c, dict) and "ok" in c
        )
        result["verdict"] = "SYNTHETIC (controls only -- not evidence)"
        out = HERE / "results_synthetic.json"
    elif args.gate:
        if not (INPUTS / "weights.parquet").exists():
            print(f"no inputs at {INPUTS}: run the fornax dump first (README Run)")
            return 1
        w = pd.read_parquet(INPUTS / "weights.parquet")
        rc = pd.read_parquet(INPUTS / "research_close.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        loc = pd.read_parquet(INPUTS / "local_close.parquet")
        fx = pd.read_parquet(INPUTS / "fx.parquet")
        meta = json.loads((INPUTS / "meta.json").read_text())
        bars = {
            str(c): g.drop(columns="listing").reset_index(drop=True)
            for c, g in long.groupby("listing")
        }
        lc = {
            str(c): pd.Series(g["close"].to_numpy(dtype=float), index=_naive(pd.Index(g["ts"])))
            for c, g in loc.groupby("listing")
        }
        scales = compute_scales(rc, lc, w)
        audit_worst = {k: a["worst"] for k, a in meta["audit_bars"].items()}
        res = run_gate(w, rc, bars, scales, audit_worst)
        res["fx_residual"] = residual_report(res, fx)
        spec_v = "D" if res["verdict_D"].startswith("ADOPT") else "A0"
        res["deployable_spec"] = {
            "variant": spec_v,
            "capital_headline_usd": CAPITALS[HEADLINE],
            "leverage_gross": _ak().LEVERAGE,
            "legs": deploy_spec(res["variants"][spec_v], bars, scales, VARIANTS[spec_v]["scale"]),
        }
        a0 = res["variants"]["A0"]["runs"]
        result.update(
            {
                "inputs_meta": meta,
                "scale_s_m": {k: s_summary(v) for k, v in scales.items()},
                "a0_rerun_vs_podAK_published_A": {
                    "published": PODAK_PUBLISHED_A,
                    "rerun": {
                        "e2_gap_bps": a0["oos"][HEADLINE]["gap_bps"],
                        "e1_gap_bps": a0["full"][HEADLINE]["gap_bps"],
                        "oos_e2e_sharpe": a0["oos"][HEADLINE]["e2e"]["sharpe"],
                    },
                },
                **strip_private(res),
                "verdict": res["verdict_D"],
            }
        )
        print(res["verdict_D"])
        out = HERE / "results_de_bond.json"
    else:
        return dump()
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
