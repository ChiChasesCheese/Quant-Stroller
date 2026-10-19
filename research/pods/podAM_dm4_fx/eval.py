"""Pod AM -- DM4 book currency accounting: is the FX P&L inside the confirmed numbers? (qs-2ytu.25)

Pre-registration: ``README.md`` in this directory (committed and pushed before any real-data run).

0 alpha trials. The confirmed spec (podAL's A0 = podAK's variant A: XIU, XBB x s^CA, EXHC) is
re-measured three ways on podAL's dump recipe:

* ``FXIN``  -- the USD bars (podAD ``instruments.to_usd_bars``), exactly as confirmed (re-gate);
* ``FXOUT`` -- the same listings in LOCAL units (the exact inverse of ``to_usd_bars``): the
  counterfactual "FX left out", report + criterion T only;
* ``H``     -- FXIN plus a USD-priced CAD line ``CADH`` (USD value of 1,000 CAD) at weight
  ``-(w_CAEQ + w_CABOND)``: the CAD residual forward-hedged (execution rule H1-H3).

Family ``pension_rebal`` stays at k = 3; no ``run_experiment``, no ledger row.

    FORNAX_DIR=workspace/zc/pods-run-podAM scripts/pod_fleet.sh run podAM_dm4_fx   # dump
    uv run python research/pods/podAM_dm4_fx/eval.py --gate
    uv run python research/pods/podAM_dm4_fx/eval.py --synthetic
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
PODS = HERE.parent

FAMILY = "pension_rebal"
N_TRIALS = 3  # inherited (podAC #748 / podAD #751 / podAK #758 / podAL #763); this pod charges 0
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed

# --- pre-registered (README) -- nothing below is swept ----------------------------------------
OOS_START, PANEL_END = "2011-05-10", "2026-07-02"
FEE_BPS, FEE_2X_BPS = 2.8, 5.6
HEADLINE = "headline_usd_500k"
CAPITALS = {HEADLINE: 500_000.0, "diag_usd_100k": 100_000.0, "diag_usd_10m": 10_000_000.0}
PODAD_GATE = {"gap_bps": 200.0, "e3_sharpe": 0.304, "max_stale_share": 0.01}
T_MAX_TE_RISE = 0.005  # +0.5 pp: FXIN e2e TE_idx minus FXOUT e2e TE_idx (lineage tolerance)
H1_MAX_TE_CHANGE = -0.0005  # hedging must cut executed TE_idx by >= 0.05 pp
H2_MAX_GAP_WORSENING_BPS = 2.0  # |E2 gap(H)| - |E2 gap(FXIN)| <= +2 bps/yr
PODAL_PUBLISHED_A0 = {"e2_gap_bps": -2.31, "e1_gap_bps": 0.43, "oos_e2e_sharpe": 0.703}
FX_ALL = {"CAD": "USDCAD", "EUR": "USDEUR", "GBP": "USDGBP"}  # local units per USD (raw SOT)
VENUE_CCY = {"US": None, "LSE": "GBP", "TO": "CAD", "XETRA": "EUR"}
HEDGE_CODE, HEDGE_UNIT_CCY, HEDGE_VOLUME = "CADH", 1_000.0, 1e9
SLEEVES = {"CAD": ("CAEQ", "CABOND"), "GBP": ("UKEQ", "UKBOND"), "EUR": ("DEEQ", "DEBOND")}
#: forward-points bound (README): |USD - CAD short-rate differential| assumed <= 1.75 pp over
#: 2011-2026 (policy rates; an estimate, not a measured series)
RATE_DIFF_BOUND = 0.0175
VARIANTS = ("FXIN", "FXOUT", "H")


def _load(name: str, path: Path) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _al() -> Any:
    """podAL's eval (build_variant, fx_residual, compute_scales, dump); it loads podAK + podAD."""
    mod = _load("podal_eval", PODS / "podAL_dm4_de_bond" / "eval.py")
    mod.FX_SERIES = FX_ALL  # the one dump change (README "Inputs"): + USDGBP for the LSE legs
    return mod


def _ak() -> Any:
    return _al()._ak()


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(pd.to_datetime(idx))
    return (d.tz_convert(None) if d.tz is not None else d).normalize()


def _fx_on(fx: pd.Series, dates: pd.DatetimeIndex) -> np.ndarray:
    """FX carried to ``dates`` (the last print at or before each), as ``to_usd_bars`` does."""
    f = fx.copy()
    f.index = _naive(f.index)
    f = f[~f.index.duplicated(keep="last")].dropna()
    return f.reindex(f.index.union(dates)).ffill().reindex(dates).to_numpy(dtype=float)


# ============================================================================== variants ==
def to_local_bars(
    bars_by_listing: dict[str, pd.DataFrame], fx: pd.DataFrame
) -> dict[str, pd.DataFrame]:
    """FXOUT: every non-US listing's USD OHLC x its venue FX on the listing's own date -- the
    exact inverse of podAD's ``to_usd_bars`` (local units; GBX already /100)."""
    out = {}
    for name, b in bars_by_listing.items():
        ccy = VENUE_CCY[name.split("/")[0]]
        if ccy is None:
            out[name] = b.copy()
            continue
        on = _fx_on(fx[ccy], _naive(pd.Index(b["ts"])))
        g = b.copy()
        for col in ("open", "high", "low", "close"):
            g[col] = g[col].to_numpy(dtype=float) * on
        out[name] = g
    return out


def hedge_bars(fx_cad: pd.Series, union: pd.DatetimeIndex) -> pd.DataFrame:
    """``CADH``: USD value of 1,000 CAD = 1000 / USDCAD carried onto the A0 union index."""
    px = HEDGE_UNIT_CCY / _fx_on(fx_cad, union)
    return pd.DataFrame(
        {
            "ts": union.tz_localize("UTC"),
            "open": px,
            "high": px,
            "low": px,
            "close": px,
            "volume": HEDGE_VOLUME,
        }
    )


def add_hedge(
    wu: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    stale: dict[str, set[pd.Timestamp]],
    union: pd.DatetimeIndex,
    fx_cad: pd.Series,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], dict[str, set[pd.Timestamp]]]:
    wh = wu.copy()
    wh[HEDGE_CODE] = -(wu["CAEQ"] + wu["CABOND"])
    return wh, {**bars, HEDGE_CODE: hedge_bars(fx_cad, union)}, {**stale, HEDGE_CODE: set()}


def build_all(
    w: pd.DataFrame,
    bars_usd: dict[str, pd.DataFrame],
    scales: dict[str, pd.DataFrame],
    fx: pd.DataFrame,
) -> dict[str, dict[str, Any]]:
    al = _al()
    wu, bars, stale, union, unscaled = al.build_variant("A0", w, bars_usd, scales)
    wl, bars_l, stale_l, union_l, _ = al.build_variant("A0", w, to_local_bars(bars_usd, fx), scales)
    assert union.equals(union_l) and wu.equals(wl), "FXOUT must hold FXIN's book on its index"
    wh, bars_h, stale_h = add_hedge(wu, bars, stale, union, fx["CAD"])
    full_start = max(al.B0_FULL_START, str(union.min().date()))
    common = {"union": union, "full_start": full_start, "unscaled": unscaled}
    return {
        "FXIN": {"wu": wu, "bars": bars, "stale": stale, **common},
        "FXOUT": {"wu": wl, "bars": bars_l, "stale": stale_l, **common},
        "H": {"wu": wh, "bars": bars_h, "stale": stale_h, **common},
    }


# ================================================================================== gate ==
def run_variant(
    v: dict[str, Any],
    w: pd.DataFrame,
    rc: pd.DataFrame,
    leg_names: dict[str, str],
    *,
    headline_only: bool = False,
) -> tuple[dict[str, Any], pd.Series | None]:
    ak = _ak()
    runs: dict[str, Any] = {"full": {}, "oos": {}}
    e2e_oos = None
    tiers = {HEADLINE: CAPITALS[HEADLINE]} if headline_only else CAPITALS
    for win, start in (("full", v["full_start"]), ("oos", OOS_START)):
        for name, cap in tiers.items():
            tgt = ak.index_target(rc, w, start, PANEL_END, FEE_BPS)
            r, e2e_r = ak.run_engine(
                v["wu"],
                v["bars"],
                v["stale"],
                start,
                PANEL_END,
                capital=cap,
                fee=FEE_BPS,
                target=tgt,
                leg_names=leg_names,
            )
            runs[win][name] = r
            if win == "oos" and name == HEADLINE:
                e2e_oos = e2e_r
        if not headline_only:
            runs[win]["diag_headline_2x_cost"], _ = ak.run_engine(
                v["wu"],
                v["bars"],
                v["stale"],
                start,
                PANEL_END,
                capital=CAPITALS[HEADLINE],
                fee=FEE_2X_BPS,
                target=ak.index_target(rc, w, start, PANEL_END, FEE_2X_BPS),
                leg_names=leg_names,
            )
    return runs, e2e_oos


def podad_gate(runs: dict[str, Any], audit_worst: dict[str, str]) -> dict[str, bool]:
    full, oos = runs["full"][HEADLINE], runs["oos"][HEADLINE]
    return {
        "E1_full_abs_gap_le_200": abs(full["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E2_oos_abs_gap_le_200": abs(oos["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E3_oos_e2e_sr_ge_0.304": oos["e2e"]["sharpe"] >= PODAD_GATE["e3_sharpe"],
        "E4_no_denials": all(
            h["denied_or_rejected"] == 0 and h["risk_denied"] == 0 and h["lot_skips"] == 0
            for h in (full, oos)
        ),
        "V1_no_audit_fail": all(a != "fail" for a in audit_worst.values()),
        "V2_stale_le_1pct": max(full["stale_fill_share"], oos["stale_fill_share"])
        <= PODAD_GATE["max_stale_share"],
    }


def judge_regate(res: dict[str, Any], audit_worst: dict[str, str]) -> tuple[str, dict[str, Any]]:
    fxin, fxout = res["FXIN"]["runs"], res["FXOUT"]["runs"]
    te_in = fxin["oos"][HEADLINE]["te_idx_weekly"]
    te_out = fxout["oos"][HEADLINE]["te_idx_weekly"]
    checks = {
        **podad_gate(fxin, audit_worst),
        "T_te_idx_fxin_minus_fxout_le_0.5pp": te_in - te_out <= T_MAX_TE_RISE,
    }
    failed = [k for k, ok in checks.items() if not ok]
    detail = {
        "checks": checks,
        "te_idx_fxin": te_in,
        "te_idx_fxout": te_out,
        "te_idx_fx_rise_pp": (te_in - te_out) * 100,
    }
    if failed:
        return f"FLIP => DM4 confirmation re-opened (failed {', '.join(failed)})", detail
    return (
        "PASS-unchanged (FX is in the confirmed numbers; E1-E4, V1, V2, T hold with FX in)",
        detail,
    )


def judge_hedge(res: dict[str, Any], audit_worst: dict[str, str]) -> tuple[str, dict[str, Any]]:
    h, fxin = res["H"]["runs"], res["FXIN"]["runs"]
    ho, fo = h["oos"][HEADLINE], fxin["oos"][HEADLINE]
    te_change = ho["te_idx_weekly"] - fo["te_idx_weekly"]
    gap_worse = abs(ho["gap_bps"]) - abs(fo["gap_bps"])
    g = podad_gate(h, audit_worst)
    g.pop("V1_no_audit_fail")  # H adds no listing: V1 is FXIN's
    checks = {
        "H1_te_idx_change_le_-0.05pp": te_change <= H1_MAX_TE_CHANGE,
        "H2_abs_e2_gap_worsening_le_2bps": gap_worse <= H2_MAX_GAP_WORSENING_BPS,
        "H3_podAD_gate_holds": all(g.values()),
    }
    failed = [k for k, ok in checks.items() if not ok]
    detail = {
        "checks": checks,
        "h3_detail": g,
        "te_idx_change_pp": te_change * 100,
        "abs_e2_gap_worsening_bps": gap_worse,
    }
    if failed:
        return f"HOLD-UNHEDGED (failed {', '.join(failed)})", detail
    return "HEDGE (forward-hedge / CAD-fund the residual)", detail


# =========================================================================== report-only ==
def fx_pnl_inside(res: dict[str, Any]) -> dict[str, Any]:
    """e2e CAGR(FXIN) - e2e CAGR(FXOUT) and CAGR(FXIN) - CAGR(H), bps/yr, per window x tier."""
    out: dict[str, Any] = {}
    for win in ("full", "oos"):
        out[win] = {}
        for tier, r_in in res["FXIN"]["runs"][win].items():
            r_out, r_h = res["FXOUT"]["runs"][win][tier], res["H"]["runs"][win][tier]
            out[win][tier] = {
                "e2e_fxin_minus_fxout_bps": (r_in["e2e_cagr"] - r_out["e2e_cagr"]) * 1e4,
                "vector_fxin_minus_fxout_bps": (r_in["vector_cagr"] - r_out["vector_cagr"]) * 1e4,
                "e2e_fxin_minus_h_bps": (r_in["e2e_cagr"] - r_h["e2e_cagr"]) * 1e4,
                "vector_fxin_minus_h_bps": (r_in["vector_cagr"] - r_h["vector_cagr"]) * 1e4,
            }
    return out


def residuals(built: dict[str, Any], fx: pd.DataFrame) -> dict[str, Any]:
    al = _al()
    v = built["FXIN"]
    rep = {
        ccy: {
            win: al.fx_residual(v["wu"], fx[ccy], cols, start, PANEL_END)
            for win, start in (("oos", OOS_START), ("full", v["full_start"]))
        }
        for ccy, cols in SLEEVES.items()
    }
    avg = rep["CAD"]["oos"]["time_avg_abs_net"]
    rep["forward_points_bound_bps_per_year"] = {
        "time_avg_abs_net_cad_oos": avg,
        "assumed_max_abs_rate_diff": RATE_DIFF_BOUND,
        "bound_bps": avg * RATE_DIFF_BOUND * 1e4,
    }
    return rep


def hedge_line_stats(res: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for tier, r in res["H"]["runs"]["oos"].items():
        hit = {k: x for k, x in r["fills_by_leg"].items() if k.startswith(HEDGE_CODE)}
        out[tier] = hit
    return out


def local_receipt(
    bars_usd: dict[str, pd.DataFrame], lc: dict[str, pd.Series], fx: pd.DataFrame
) -> dict[str, Any]:
    """The FXOUT reconstruction must reproduce the dumped local closes (XBB/XSB/EXHC/EXHD)."""
    loc = to_local_bars({k: bars_usd[k] for k in lc if k in bars_usd}, fx)
    out = {}
    for k, s in lc.items():
        if k not in loc:
            continue
        rc = pd.Series(loc[k]["close"].to_numpy(dtype=float), index=_naive(pd.Index(loc[k]["ts"])))
        ratio = (rc / s.reindex(rc.index)).dropna()
        out[k] = {"rows": len(ratio), "max_abs_dev": float((ratio - 1.0).abs().max())}
    return out


def strip(res: dict[str, Any]) -> dict[str, Any]:
    return {k: {kk: vv for kk, vv in v.items() if kk == "runs"} for k, v in res.items()}


def gate(
    w: pd.DataFrame,
    rc: pd.DataFrame,
    bars_usd: dict[str, pd.DataFrame],
    scales: dict[str, pd.DataFrame],
    fx: pd.DataFrame,
    audit_worst: dict[str, str],
    *,
    headline_only: bool = False,
) -> dict[str, Any]:
    built = build_all(w, bars_usd, scales, fx)
    legs = _al().variant_listings("A0")
    leg_names = {leg.replace("_", ""): f"{x[0]}/{x[1]}" for leg, x in legs.items()}
    leg_names[HEDGE_CODE] = "USD value of 1,000 CAD (1000/USDCAD)"
    res: dict[str, Any] = {}
    for name in VARIANTS:
        print(f"== {name}", flush=True)
        runs, _ = run_variant(built[name], w, rc, leg_names, headline_only=headline_only)
        res[name] = {"runs": runs}
    out: dict[str, Any] = {"variants": strip(res)}
    if not headline_only:
        out["regate_verdict"], out["regate"] = judge_regate(res, audit_worst)
        out["hedge_rule"], out["hedge"] = judge_hedge(res, audit_worst)
        out["fx_pnl_inside_engine"] = fx_pnl_inside(res)
    out["fx_residuals_fxin"] = residuals(built, fx)
    out["hedge_line_fills"] = hedge_line_stats(res)
    out["unscalable_held_rows"] = built["FXIN"]["unscaled"]
    out["full_start"] = built["FXIN"]["full_start"]
    return out


# ============================================================================= synthetic ==
def hedge_unit_control() -> dict[str, Any]:
    """The probe's sleeve (flat local prices, CAD -6.25%): unhedged books net x r_CAD on the
    e2e NAV; with ``CADH`` at -net the FX P&L must vanish (the hedge line's unit and sign)."""
    from quant.backtest.book_engine import BookNautilusEngine
    from quant.experiment.book_e2e import book_e2e_check

    inst = _load("podad_instruments", PODS / "podAD_pension_exec" / "instruments.py")
    idx = pd.date_range("2024-01-02", periods=40, freq="B", tz="UTC")
    fx = pd.Series(np.where(np.arange(40) < 20, 1.25, 1.25 / 0.9375), index=idx.tz_localize(None))
    bars = {}
    for code, px in (("CAEQ", 100.0), ("CABOND", 50.0)):
        b = pd.DataFrame({"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e9})
        bars[code] = inst.to_usd_bars(b, "TO", fx={"USDCAD": fx})[0]
    wu = pd.DataFrame({"CAEQ": 0.25, "CABOND": -0.1}, index=idx.tz_localize(None))
    expect = 0.15 * (0.9375 - 1.0)

    def booked(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> float:
        r = book_e2e_check(
            w,
            b,
            market="us.stock",
            fee_bps=0.0,
            starting_balance=1e6,
            periods_per_year=252,
            engine=BookNautilusEngine(starting_balance=1e6, commission_bps=0.0, min_fee=0.0),
        )
        eq = r.book.equity
        return float(eq.iloc[-1] / eq.iloc[0] - 1.0)

    wh, bh, _ = add_hedge(wu, bars, {}, _naive(idx), fx)
    unhedged, hedged = booked(wu, bars), booked(wh, bh)
    return {
        "expected_unhedged": expect,
        "unhedged": unhedged,
        "hedged": hedged,
        "ok": bool(abs(unhedged / expect - 1.0) < 0.02 and abs(hedged) < 0.02 * abs(expect)),
    }


def local_inverse_control() -> dict[str, Any]:
    """``to_local_bars`` inverts ``to_usd_bars`` on a random-walk listing and FX."""
    inst = _load("podad_instruments", PODS / "podAD_pension_exec" / "instruments.py")
    rng = np.random.default_rng(5)
    idx = pd.date_range("2020-01-01", periods=300, freq="B", tz="UTC")
    px = 30.0 * np.cumprod(1.0 + rng.normal(0, 0.01, 300))
    b = pd.DataFrame({"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e6})
    fx = pd.Series(1.3 * np.cumprod(1.0 + rng.normal(0, 0.004, 300)), index=idx.tz_localize(None))
    usd = inst.to_usd_bars(b, "TO", fx={"USDCAD": fx})[0]
    back = to_local_bars({"TO/X": usd}, pd.DataFrame({"CAD": fx}))["TO/X"]
    dev = float(np.abs(back["close"].to_numpy() / px - 1.0).max())
    return {"max_abs_dev": dev, "ok": dev < 1e-12}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--gate", action="store_true", help="local: run the engine on exec_inputs/")
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    al = _al()
    result: dict[str, Any] = {
        "pod": "podAM_dm4_fx",
        "ticket": "qs-2ytu.25",
        "parent_pods": {
            "podAC": "#748 (research)",
            "podAD": "#751 (execution, confirmed)",
            "podAK": "#758 (CA routing, variant A adopted)",
            "podAL": "#763 (DE routing NO-ADOPT; CAD residual reported)",
        },
        "family": FAMILY,
        "n_trials": N_TRIALS,
        "n_trials_new_this_pod": 0,
        "trial_accounting": "0-trial measurement audit of the confirmed DM4 book: the spec "
        "re-measured with FX in (as confirmed), FX out (counterfactual) and the CAD residual "
        "forward-hedged (execution rule); no run_experiment, no ledger row",
        "pre_registration": "research/pods/podAM_dm4_fx/README.md",
        "thresholds": {
            "podAD_gate": PODAD_GATE,
            "T_max_te_idx_rise_fxin_vs_fxout": T_MAX_TE_RISE,
            "H1_max_te_idx_change": H1_MAX_TE_CHANGE,
            "H2_max_abs_e2_gap_worsening_bps": H2_MAX_GAP_WORSENING_BPS,
        },
        "hedge_line": {
            "code": HEDGE_CODE,
            "price": "1000 / USDCAD, carried to the A0 union index",
            "weight": "-(w_CAEQ + w_CABOND after s^CA)",
            "volume": HEDGE_VOLUME,
            "fee_bps": FEE_BPS,
            "forward_points": "not modelled (book cash yield 0); bounded in the report",
        },
        "fee_bps": FEE_BPS,
        "market": _ak().MARKET,
    }
    if args.synthetic:
        controls: dict[str, Any] = {
            "hedge_unit": hedge_unit_control(),
            "local_inverse": local_inverse_control(),
        }
        print("== synthetic pipeline (FXIN / FXOUT / H, headline only)", flush=True)
        close, w, bars, fx = al.synthetic_world(thin_de=False)
        lc = {
            k: _ak().local_series(bars, lst)
            for k, lst in ((al.lname(x), x) for x in al.LOCAL_CLOSES)
        }
        scales = al.compute_scales(close, lc, w)
        pipe = gate(w, close, bars, scales, fx, {}, headline_only=True)
        ran = all(HEADLINE in pipe["variants"][v]["runs"]["oos"] for v in VARIANTS)
        controls["pipeline"] = {**pipe, "ok": bool(ran)}
        result["controls"] = controls
        result["controls_ok"] = all(c["ok"] for c in controls.values())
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
        missing = [c for c in FX_ALL if c not in fx.columns or fx[c].dropna().empty]
        if missing:
            result["verdict"] = f"DATA-BLOCKED (FX series missing: {missing})"
            (HERE / "results_fx_audit.json").write_text(json.dumps(result, indent=2))
            print(result["verdict"])
            return 0
        bars = {
            str(c): g.drop(columns="listing").reset_index(drop=True)
            for c, g in long.groupby("listing")
        }
        lc = {
            str(c): pd.Series(g["close"].to_numpy(dtype=float), index=_naive(pd.Index(g["ts"])))
            for c, g in loc.groupby("listing")
        }
        scales = al.compute_scales(rc, lc, w)
        audit_worst = {
            k: a["worst"]
            for k, a in meta["audit_bars"].items()
            if k in {al.lname(x) for x in al.variant_listings("A0").values()}
        }
        res = gate(w, rc, bars, scales, fx, audit_worst)
        a0 = res["variants"]["FXIN"]["runs"]
        result.update(
            {
                "inputs_meta": meta,
                "fxout_local_close_receipt": local_receipt(bars, lc, fx),
                "fxin_rerun_vs_podAL_published_A0": {
                    "published": PODAL_PUBLISHED_A0,
                    "rerun": {
                        "e2_gap_bps": a0["oos"][HEADLINE]["gap_bps"],
                        "e1_gap_bps": a0["full"][HEADLINE]["gap_bps"],
                        "oos_e2e_sharpe": a0["oos"][HEADLINE]["e2e"]["sharpe"],
                    },
                },
                **res,
                "verdict": res["regate_verdict"],
            }
        )
        print(res["regate_verdict"])
        print(res["hedge_rule"])
        out = HERE / "results_fx_audit.json"
    else:
        al.INPUTS = INPUTS
        INPUTS.mkdir(exist_ok=True)
        return int(al.dump())
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
