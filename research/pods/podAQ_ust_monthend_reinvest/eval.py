"""Pod AQ -- UST month-end premium, re-judged on a reinvestment-flow dose (qs-2ytu.29).

Pre-registration: ``README.md`` in this directory (committed before any real-data run of this
file; the 0-trial data gate ``data_gate.py`` read no return).

Family ``ust_supply_calendar`` (continued from podAO), ONE trial charged at the cumulative
``n_trials = 3`` (``use_ledger_trials=False``, podL pattern). The book is podAO's
``month_end_extension`` unchanged (long the 10y CMT excess return over the last 3 sessions of
every month), imported from podAO's code. What is new is the binding **dose test**: the month's
gross window return regressed on the coupon + maturing-principal cash that lands in the window
(``cashflow.py``), NW(12) ``t >= 1.65``, positive slope.

    FORNAX_DIR=workspace/zc/pods-run-podAQ scripts/pod_fleet.sh run podAQ_ust_monthend_reinvest
    uv run python research/pods/podAQ_ust_monthend_reinvest/eval.py --synthetic   # offline controls
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cashflow as cfm  # noqa: E402

from quant.backtest.engine import VectorEngine  # noqa: E402
from quant.core.cost_model import cost_bps  # noqa: E402
from quant.data.quality import Severity  # noqa: E402
from quant.experiment.harness import run_experiment  # noqa: E402
from quant.experiment.stats import breakeven_sharpe  # noqa: E402

sp = cfm.sp  # podAO's supply.py (calendar, panel, auction helpers)


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ao = _load_mod("podao_eval", cfm.PODAO / "eval.py")  # podAO's book, placebo and helpers

FAMILY = "ust_supply_calendar"
STACK = "alpha"
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows
MARKET = "us.stock"  # us.stock central = 2.8 bp one-way per leg (podAO, unchanged)
COST_SCENARIO = "central"
PPY = 252
N_FOLDS = 5
N_TRIALS = 3  # cumulative family count: podAO auction_dip + month_end_extension + this
BOOK_ARM = "month_end_extension"  # podAO's rule, unchanged
POD_ARM = "month_end_reinvest"
LOOKBACK, HOLDING = 5, sp.ME_T  # podAO's run_experiment call for this book
SPLIT = "2019-08-01"

# --- pre-registered thresholds (README "Pass criteria") -- nothing below is swept ----------
ADMIT_BREAKEVEN = 0.368  # breakeven_sharpe(3, 46.4y)
ADMIT_FLOOR = 0.22  # admission floor (2x cost bar)
WORST_FOLD_FLOOR = -0.5
DOSE_T = 1.65  # one-sided 5 %, Newey-West(12)
NW_LAGS = 12
PLACEBO_P = 0.05
ERAS = [("1990-01", "1997-12"), ("1998-01", "2008-12"), ("2009-01", "2026-12")]


# ============================================================================== dose ==
def _z(x: pd.Series) -> np.ndarray:
    v = x.to_numpy(dtype=float)
    sd = float(np.nanstd(v, ddof=1))
    return (v - np.nanmean(v)) / sd if sd > 0 else v * np.nan


def _diff_t(a: pd.Series, b: pd.Series) -> dict[str, Any]:
    """Mean of ``a`` minus mean of ``b`` (bp) with a Welch t."""
    a, b = a.dropna(), b.dropna()
    if len(a) < 3 or len(b) < 3:
        return {"n_a": len(a), "n_b": len(b)}
    se = float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
    d = float(a.mean() - b.mean())
    return {
        "mean_a_bp": float(a.mean()),
        "mean_b_bp": float(b.mean()),
        "diff_bp": d,
        "t_welch": d / se if se > 0 else float("nan"),
        "n_a": len(a),
        "n_b": len(b),
    }


def next_month_first_return(rets: pd.DataFrame, cal: sp.BondCalendar) -> pd.Series:
    """Per month M: the UST10 excess return of the FIRST session of month M+1 (where a rolled
    month-end payment actually lands). Report-only."""
    r = rets.reindex(cal.sessions).fillna(0.0)[sp.ME_INSTRUMENT]
    month = cal.sessions.tz_convert(None).to_period("M")
    first = pd.Series(r.to_numpy(), index=month).groupby(level=0).first()
    return first.shift(-1)


def dose_reinvest(
    auctions: pd.DataFrame, rets: pd.DataFrame, cal: sp.BondCalendar
) -> dict[str, Any]:
    """P5: per-month gross window return (bp) on the standardised reinvestment dose, NW(12) t.
    Binding: slope > 0 and t_nw >= DOSE_T. Everything else is report-only."""
    dose = cfm.month_cash_dose(auctions, cal)
    y = ao.month_window_returns(rets, cal).rename("y") * 1e4
    nxt = (next_month_first_return(rets, cal) * 1e4).rename("y_next_first")
    df = cfm.dose_sample(dose, cal).join(y, how="inner").join(nxt, how="left")
    df = df.dropna(subset=["y", "dose"])
    if len(df) < 24:
        return {"n_months": len(df), "pass": False}
    fit = cfm.ols_nw(df["y"].to_numpy(), _z(df["dose"]), NW_LAGS)

    # --- report-only ------------------------------------------------------------------
    yr = df.index.year
    y_w = df["y"] - df["y"].groupby(yr).transform("mean")
    d_w = df["dose"] - df["dose"].groupby(yr).transform("mean")
    within = cfm.ols_nw(y_w.to_numpy(), _z(d_w), NW_LAGS)
    whole = cfm.ols_nw(df["y"].to_numpy(), _z(df["dose_whole_month"]), NW_LAGS)
    zero = df["cash_window"] <= 0
    pos = df[~zero]
    terc = pd.qcut(pos["dose"].rank(method="first"), 3, labels=["low", "mid", "high"])
    eras: dict[str, Any] = {}
    for lo, hi in ERAS:
        g = df[(df.index >= pd.Period(lo, "M")) & (df.index <= pd.Period(hi, "M"))]
        gz = g["cash_window"] <= 0
        eras[f"{lo}..{hi}"] = {
            "mean_dose_pct": float(g["dose"].mean() * 100),
            "mean_window_bp": float(g["y"].mean()),
            "positive_minus_zero_dose": _diff_t(g.loc[~gz, "y"], g.loc[gz, "y"]),
        }
    try:
        ext = sp.month_extension(auctions, cal)["ext_ratio"]
        corr_ext = float(df["dose"].corr(ext.reindex(df.index)))
    except Exception as exc:  # report-only
        corr_ext = repr(exc)  # type: ignore[assignment]
    return {
        "dose_variable": "month-end-window coupon + maturing principal / outstanding "
        "(payment session k <= 3)",
        "sample_months": [str(df.index.min()), str(df.index.max()), len(df)],
        "slope_bp_per_sd_dose": fit["slope"],
        "t_nw12": fit["t_nw"],
        "t_hc0": fit["t_hc0"],
        "n_months": fit["n"],
        "pass": bool(np.isfinite(fit["t_nw"]) and fit["slope"] > 0 and fit["t_nw"] >= DOSE_T),
        "report_only": {
            "within_year_fe": {"slope_bp_per_sd": within["slope"], "t_nw12": within["t_nw"]},
            "whole_month_dose_podAO_contaminated": {
                "slope_bp_per_sd": whole["slope"],
                "t_nw12": whole["t_nw"],
            },
            "positive_minus_zero_dose_months": _diff_t(df.loc[~zero, "y"], df.loc[zero, "y"]),
            "share_zero_dose_months": float(zero.mean()),
            "window_bp_by_dose_tercile_positive_months": {
                str(k): float(v) for k, v in pos["y"].groupby(terc, observed=True).mean().items()
            },
            "next_month_first_session_bp_rolled_minus_not": _diff_t(
                df.loc[df["cash_rolled_out"] > 0, "y_next_first"],
                df.loc[df["cash_rolled_out"] <= 0, "y_next_first"],
            ),
            "by_era": eras,
            "corr_dose_vs_podAO_ext_ratio": corr_ext,
        },
    }


# ========================================================================== evaluate ==
def evaluate(
    bundle: dict[str, pd.DataFrame],
    cal: sp.BondCalendar,
    auctions: pd.DataFrame,
    label: str,
    ledger: Path,
) -> tuple[dict[str, Any], pd.Series]:
    sig = ao.signal_factory(BOOK_ARM, cal, pd.DataFrame())
    fee_bps = cost_bps(MARKET, COST_SCENARIO)
    t0 = time.time()
    res = run_experiment(
        sig,
        bundle,
        family=FAMILY,
        stack=STACK,
        arm="strategy",  # ledger arm role; the pod arm name is in exp_id
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        # US rates via a CMT leg: no price limits, lot 1 -- the harness appends us.stock's own
        # MarketStructure; there is no venue limit panel (podZ / podAO precedent).
        construct=None,
        ledger_root=ledger,
        use_ledger_trials=False,  # continuing family: the cumulative count is passed explicitly
        exp_id=f"podAQ_{POD_ARM}_{label}",
    )
    print(
        f"[{POD_ARM}] run_experiment: {res.verdict} sharpe={res.sharpe:.3f} "
        f"({time.time() - t0:.0f}s)",
        flush=True,
    )
    oos: pd.Series = res.detail["oos_returns"]
    folds: list[dict[str, Any]] = []
    folds_obj = res.detail.get("folds")
    if folds_obj is not None:
        for a, b in folds_obj.spans:
            folds.append({"start": str(a.date()), "end": str(b.date()), **ao._ann(oos.loc[a:b])})
    fold_sr = [f["sharpe"] for f in folds]
    worst = float(np.nanmin(fold_sr)) if fold_sr and np.isfinite(fold_sr).any() else float("nan")

    eng = VectorEngine()
    emb = max(LOOKBACK, HOLDING)
    r2, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=2 * fee_bps / 1e4)
    r1, w_oos, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=fee_bps / 1e4)
    r0, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=0.0)
    s2 = ao._sharpe(r2)

    full, w_full = ao.full_path(sig, bundle, fee_bps / 1e4)
    full_gross, _ = ao.full_path(sig, bundle, 0.0)
    split = pd.Timestamp(SPLIT, tz="UTC")
    pre, post = full.loc[full.index < split], full.loc[full.index >= split]
    per_year = {str(y): ao._r(ao._sharpe(v), 3) for y, v in full.groupby(full.index.year)}

    rets = bundle["close"].pct_change(fill_method=None).fillna(0.0)
    dose = dose_reinvest(auctions, rets, cal)
    plc = ao.placebo(BOOK_ARM, pd.DataFrame(), rets, cal)

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.368": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_-0.5": bool(np.isfinite(worst) and worst >= WORST_FOLD_FLOOR),
        "P4_2x_cost_ge_0.22": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_dose_response_nw_t_ge_1.65": bool(dose.get("pass", False)),
        "P6_placebo_p_le_0.05": bool(plc["pass"]),
        "P7_regimes_both_positive": bool(ao._sharpe(pre) > 0 and ao._sharpe(post) > 0),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    out = {
        "arm": POD_ARM,
        "book": f"podAO {BOOK_ARM} (unchanged)",
        "verdict": verdict,
        "verdict_label": (
            "research PASS -- NOT confirmed (execution gate pending)"
            if verdict == "PASS"
            else "REJECT"
        ),
        "death_cause": _death_cause(
            failed, res, sharpe, n_oos, dsr_p, worst, s2, pre, post, dose, plc
        ),
        "criteria": crit,
        "failed_criteria": failed,
        "harness_verdict": res.verdict,
        "gates": [
            {"name": g.name, "severity": g.severity.value, "message": g.message} for g in res.gates
        ],
        "n_trials": N_TRIALS,
        "sharpe_5f_oos_net": ao._r(sharpe),
        "dsr_prob_k3": ao._r(dsr_p),
        "oos_span": [str(oos.dropna().index.min().date()), str(oos.dropna().index.max().date())],
        "oos_years": ao._r(n_oos / PPY, 2),
        "breakeven_sharpe_k3_oos_window": ao._r(
            breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY), 3
        ),
        "breakeven_sharpe_k3_admission_46y": ADMIT_BREAKEVEN,
        "folds": [
            {k: ao._r(v) if isinstance(v, float) else v for k, v in f.items()} for f in folds
        ],
        "per_fold_oos_sharpe": [ao._r(x) for x in fold_sr],
        "worst_fold": ao._r(worst),
        "sharpe_oos_engine_1x_recheck": ao._r(ao._sharpe(r1)),
        "sharpe_2x_cost": ao._r(s2),
        "sharpe_gross_no_cost_oos": ao._r(ao._sharpe(r0)),
        "max_dd_oos": ao._r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": ao._rd(ao._ann(oos)),
        "turnover_sides_per_year_oos": ao._r(float(w_oos.diff().abs().sum(axis=1).mean()) * PPY, 1),
        "full_path_net": ao._rd(ao._ann(full)),
        "full_path_gross": ao._rd(ao._ann(full_gross)),
        f"regime_pre_{SPLIT[:4]}_net": ao._rd(ao._ann(pre)),
        f"regime_{SPLIT[:4]}_end_net": ao._rd(ao._ann(post)),
        "per_year_full_path_net_sharpe": per_year,
        "dose_response": ao._rd(dose),
        "placebo": ao._rd(plc),
        "exposure_share_of_sessions_full_path": ao._r(
            float((w_full.abs().sum(axis=1) > 0).mean()), 3
        ),
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps_per_leg": fee_bps,
            "x2_one_way_bps_per_leg": 2 * fee_bps,
        },
    }
    return out, full


def _death_cause(
    failed: list[str],
    res: Any,
    sharpe: float,
    n_oos: int,
    dsr_p: float,
    worst: float,
    s2: float,
    pre: pd.Series,
    post: pd.Series,
    dose: dict[str, Any],
    plc: dict[str, Any],
) -> str | None:
    if not failed:
        return None
    parts: list[str] = []
    if "P1_harness_verdict_PASS" in failed:
        bad = [g.name for g in res.gates if g.severity is Severity.FAIL]
        be = breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY)
        parts.append(
            f"harness {res.verdict} on {bad}: OOS net Sharpe {sharpe:.2f} vs DSR breakeven "
            f"{be:.2f} at k={N_TRIALS} over {n_oos / PPY:.1f}y (dsr p={dsr_p:.2f})"
        )
    if "P2_oos_sharpe_ge_0.368" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_-0.5" in failed:
        parts.append(f"worst fold {worst:.2f} < {WORST_FOLD_FLOOR}")
    if "P4_2x_cost_ge_0.22" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < {ADMIT_FLOOR}")
    if "P5_dose_response_nw_t_ge_1.65" in failed:
        parts.append(
            f"reinvestment dose slope {dose.get('slope_bp_per_sd_dose', float('nan')):+.2f} "
            f"bp/sd, NW t {dose.get('t_nw12', float('nan')):.2f} (need > 0 and >= {DOSE_T})"
        )
    if "P6_placebo_p_le_0.05" in failed:
        parts.append(f"random-window placebo p {plc['p_value']:.3f}")
    if "P7_regimes_both_positive" in failed:
        parts.append(f"regime split {ao._sharpe(pre):.2f} / {ao._sharpe(post):.2f}")
    return "; ".join(parts)


# ========================================================================== synthetic ==
def synthetic_world(
    month_end: str | None, seed: int = 29
) -> tuple[dict[str, pd.DataFrame], sp.BondCalendar, pd.DataFrame]:
    """podAO's synthetic world (noise returns, no planted auction dip) plus a coupon rate.

    ``month_end="dose"`` plants a month-end 10y drift proportional to this pod's dose;
    ``"calendar"`` a constant month-end drift with NO dose information (the calendar dummy P5
    must reject); ``None`` nothing."""
    bundle, cal, auctions = ao.synthetic_world(auction=False, month_end=None, seed=seed)
    rng = np.random.default_rng(seed + 1)
    auctions = auctions.assign(int_rate=np.round(rng.uniform(2.0, 8.0, len(auctions)), 3))
    if month_end is None:
        return bundle, cal, auctions
    close = bundle["close"]
    r = close.pct_change(fill_method=None).fillna(0.0)
    k = cal.k_from_month_end().to_numpy()
    win = k <= sp.ME_T - 1
    month = cal.sessions.tz_convert(None).to_period("M")
    if month_end == "dose":
        d = cfm.month_cash_dose(auctions, cal)["dose"]
        rel = (d / d.mean()).fillna(1.0)
        amp = 0.0011 * np.maximum(rel.reindex(month).fillna(1.0).to_numpy(), 0.0)
    else:
        amp = np.full(len(r), 0.0011)
    col = r.columns.get_loc(sp.ME_INSTRUMENT)
    r.iloc[win, col] += amp[win]
    out = 100.0 * (1.0 + r).cumprod()
    return {"close": out}, cal, auctions


# =============================================================================== main ==
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAQ_ust_monthend_reinvest",
        "ticket": "qs-2ytu.29",
        "family": FAMILY,
        "stack": STACK,
        "market": MARKET,
        "arms": [POD_ARM],
        "n_trials": N_TRIALS,
        "n_trials_inherited": 2,
        "n_trials_charged_this_pod": 1,
        "n_trials_run_this_pod": 1,
        "pre_registration": "research/pods/podAQ_ust_monthend_reinvest/README.md",
        "data_gate": "research/pods/podAQ_ust_monthend_reinvest/results_data_gate.json",
    }
    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podAQ_synth_"))
        controls: dict[str, Any] = {}
        worlds = {
            "positive_control": "dose",
            "negative_control_noise": None,
            "negative_control_calendar_only": "calendar",
        }
        for name, kind in worlds.items():
            bundle, cal, auctions = synthetic_world(kind)
            r, _ = evaluate(bundle, cal, auctions, f"synthetic_{name}", tmp / "ledger")
            controls[name] = r
            print(
                f"== {name}: sharpe={r['sharpe_5f_oos_net']} 2x={r['sharpe_2x_cost']} "
                f"worst={r['worst_fold']} dose_t={r['dose_response'].get('t_nw12')} "
                f"placebo_p={r['placebo']['p_value']} -> {r['verdict']} {r['failed_criteria']}",
                flush=True,
            )
        pos, noise, cal_only = (
            controls["positive_control"],
            controls["negative_control_noise"],
            controls["negative_control_calendar_only"],
        )
        result["controls"] = controls
        result["controls_ok"] = bool(
            pos["verdict"] == "PASS"
            and noise["verdict"] == "REJECT"
            and cal_only["verdict"] == "REJECT"
            and not cal_only["criteria"]["P5_dose_response_nw_t_ge_1.65"]
            and cal_only["criteria"]["P6_placebo_p_le_0.05"]  # month end IS special here...
            and (cal_only["full_path_gross"]["sharpe"] or 0) > 0  # ...and it makes money gross
        )
        result["verdict"] = "SYNTHETIC (controls only -- not evidence)"
        out = HERE / "results_synthetic.json"
        print(f"controls_ok={result['controls_ok']}")
    else:
        try:
            close, cal, auctions, diag = sp.load_real_inputs()
        except FileNotFoundError as exc:
            print(f"{exc} -- run on fornax; use --synthetic locally.")
            return 1
        print(f"panel: {diag}", flush=True)
        bundle = {"close": close}
        result["diagnostics"] = diag
        r, path = evaluate(bundle, cal, auctions, "ust_cmt", LEDGER)
        print(
            f"== {POD_ARM}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
            f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k3']} "
            f"dose={json.dumps(r['dose_response'], default=str)} placebo={r['placebo']} "
            f"-> {r['verdict']} ({r['death_cause']})",
            flush=True,
        )
        corr: dict[str, Any] = {}
        try:
            corr["vs_pension_rebal_dm4"] = ao._corr(path, ao.dm4_returns())
        except Exception as exc:  # report-only: never kill the verdict over a correlation
            corr["dm4_error"] = repr(exc)
        result["arms_results"] = {POD_ARM: r}
        result["correlations_full_path_net"] = corr
        result["verdict_by_arm"] = {POD_ARM: r["verdict"]}
        result["verdict"] = r["verdict"]
        out = HERE / "results_ust_cmt.json"
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
