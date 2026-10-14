"""Pod AC admission step 1 — cross-market drift-signal correlation study (qs-2ytu.14).

DATA + CORRELATIONS ONLY. No gate run, no ``run_experiment``, no intl Sharpe/mean is computed
or printed: the international markets' P&L stays unseen until the pre-registered gate run.
What this script is allowed to look at:

* the month-end drift signals per market (podZ's definition, each market on its own calendar)
  and their pairwise correlation (sign and level);
* the pairwise correlation of the per-market gross monthly window P&L ``s*x`` (a correlation
  carries no mean, so no intl Sharpe leaks);
* the per-market overlap of the drift sign with the equity-only MTD sign (the control);
* the US Sharpe, which podZ (#743) already published.

The pooled prior is ``SR_single * sqrt(N / (1 + (N-1) * rho_bar))`` with the SR_single choices
FIXED HERE before the script was first run (constants below), plus the unequal-vol version
``SR_single * sum(sigma_i) / sqrt(1' Sigma 1)`` from the monthly event covariance.

Run on fornax (data layer only)::

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        research/pods/podAC_pension_breadth/correlation_study.py
"""

from __future__ import annotations

import json
import sys
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from breadth import PRIMARY, build_panel, window_events

from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

HERE = Path(__file__).resolve().parent
PPY = 252
START = "1996-03-01"  # EWU (the UK equity leg) starts 1996-03-18; binds the primary panel
JP_START = "2007-06-01"  # JP10Y/JP5Y daily prints start 2007; JP is study-only

# --- SR_single, fixed before the first run (all US, all already published by podZ #743) ------
SR_SINGLE = {
    "central_us_full_path_net_1988_2026": 0.3626,
    "optimistic_us_oos_net_2007_2026": 0.5495,
    "pessimistic_us_pre2008_net": 0.1606,
}
DECISION_SR = "central_us_full_path_net_1988_2026"
N_TRIALS = 3
NOTE_BREAKEVEN_30Y, NOTE_FLOOR_30Y = 0.454, 0.304  # PM tick-5 note, T = 30.3y
NOTE_BREAKEVEN_16Y, NOTE_FLOOR_16Y = 0.629, 0.479  # PM tick-5 note, T = 15.8y


def _r(x: float, nd: int = 3) -> float | None:
    return round(float(x), nd) if np.isfinite(x) else None


def _pairwise(frame: pd.DataFrame) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for a, b in combinations(frame.columns, 2):
        sub = frame[[a, b]].dropna()
        out[f"{a}-{b}"] = _r(float(sub[a].corr(sub[b]))) if len(sub) > 24 else None
    return out


def _mean_offdiag(pairs: dict[str, float | None]) -> float:
    v = [x for x in pairs.values() if x is not None]
    return float(np.mean(v)) if v else float("nan")


def _signal_block(events: dict[str, pd.DataFrame]) -> dict[str, Any]:
    drift = pd.DataFrame({m: e["drift"] for m, e in events.items()})
    sign = pd.DataFrame({m: e["s"] for m, e in events.items()})
    pnl = pd.DataFrame({m: e["s"] * e["x"] for m, e in events.items()})
    common = pnl.dropna()
    cov = common.cov().to_numpy()
    sig = np.sqrt(np.diag(cov))
    mult = float(sig.sum() / np.sqrt(cov.sum())) if len(common) > 24 else float("nan")
    agree = {
        f"{a}-{b}": _r(float((sign[a] == sign[b])[sign[[a, b]].notna().all(axis=1)].mean()))
        for a, b in combinations(sign.columns, 2)
    }
    rho_drift = _pairwise(drift)
    rho_sign = _pairwise(sign)
    rho_pnl = _pairwise(pnl)
    return {
        "months_common": len(common),
        "months_span": [str(common.index.min()), str(common.index.max())] if len(common) else None,
        "rho_drift_level": rho_drift,
        "rho_drift_level_mean": _r(_mean_offdiag(rho_drift)),
        "rho_drift_sign": rho_sign,
        "rho_drift_sign_mean": _r(_mean_offdiag(rho_sign)),
        "sign_agreement": agree,
        "rho_monthly_strategy_pnl_gross": rho_pnl,
        "rho_bar_monthly_strategy_pnl": _r(_mean_offdiag(rho_pnl)),
        "breadth_multiplier_unequal_vol": _r(mult),
        "monthly_pnl_vol_bp": {m: _r(float(common[m].std()) * 1e4, 1) for m in common.columns},
    }


def _control_overlap(events: dict[str, pd.DataFrame]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m, e in events.items():
        disagree = e["s"] != e["s_ctrl"]
        out[m] = {
            "months": len(e),
            "share_sign_drift_eq_sign_eq_mtd": _r(float((~disagree).mean())),
            "disagreement_months": int(disagree.sum()),
            "rho_drift_vs_eq_mtd": _r(float(e["drift"].corr(e["eq_mtd"]))),
            "rho_pnl_drift_book_vs_eq_only_book": _r(
                float((e["s"] * e["x"]).corr(e["s_ctrl"] * e["x"]))
            ),
        }
    total = sum(v["disagreement_months"] for v in out.values())
    out["pooled_disagreement_months"] = total
    return out


def _daily_rho(close: pd.DataFrame, markets: tuple[str, ...]) -> dict[str, Any]:
    from breadth import bond_col, eq_col, market_weights

    rets = close.pct_change(fill_method=None).fillna(0.0)
    daily = pd.DataFrame(
        {
            m: (
                market_weights(close, m).shift(1).fillna(0.0)[[eq_col(m), bond_col(m)]]
                * rets[[eq_col(m), bond_col(m)]]
            ).sum(axis=1)
            for m in markets
        }
    )
    pairs = _pairwise(daily)
    return {"rho_daily_strategy_gross": pairs, "rho_bar_daily": _r(_mean_offdiag(pairs))}


def _prior(n: int, rho_bar: float, mult: float) -> dict[str, Any]:
    f = float(np.sqrt(n / (1 + (n - 1) * rho_bar)))
    return {
        "N": n,
        "rho_bar": _r(rho_bar),
        "sqrt_N_over_1_plus_Nm1_rho": _r(f),
        "breadth_multiplier_unequal_vol": _r(mult),
        "pooled_prior_formula": {k: _r(v * f) for k, v in SR_SINGLE.items()},
        "pooled_prior_unequal_vol": {k: _r(v * mult) for k, v in SR_SINGLE.items()},
    }


def main() -> int:
    close, diag = build_panel(PRIMARY, START)
    print(f"primary panel: {diag['panel']}", flush=True)
    events = {m: window_events(close, m) for m in PRIMARY}
    sig = _signal_block(events)
    ctrl = _control_overlap(events)
    daily = _daily_rho(close, PRIMARY)
    prior = _prior(
        len(PRIMARY),
        float(sig["rho_bar_monthly_strategy_pnl"]),
        float(sig["breadth_multiplier_unequal_vol"]),
    )

    n_rows = diag["panel"]["n_rows"]
    oos_bars = n_rows - n_rows // 2
    oos_years = oos_bars / PPY
    bars = {
        "panel_rows": n_rows,
        "panel_years_calendar": diag["panel"]["years"],
        "harness_oos_rows_back_half": oos_bars,
        "harness_oos_years": _r(oos_years, 2),
        "note_breakeven_k3_30.3y": NOTE_BREAKEVEN_30Y,
        "note_floor_k3_30.3y": NOTE_FLOOR_30Y,
        "verify_breakeven_k3_30.3y": _r(breakeven_sharpe(N_TRIALS, round(30.3 * PPY))),
        "verify_breakeven_k3_15.8y": _r(breakeven_sharpe(N_TRIALS, round(15.8 * PPY))),
        "harness_binding_breakeven_k3_oos_half": _r(breakeven_sharpe(N_TRIALS, oos_bars)),
        "harness_binding_floor_k3_oos_half": _r(breakeven_sharpe(N_TRIALS, oos_bars) - 0.15),
        "alt_design_2010_oos_years": _r(15.8 / 2, 2),
        "alt_design_2010_breakeven_k3_oos_half": _r(
            breakeven_sharpe(N_TRIALS, round(15.8 / 2 * PPY))
        ),
        "min_gate_years_k3_at_prior": {
            k: _r(minimum_gate_length(N_TRIALS, v) / PPY, 1)
            for k, v in prior["pooled_prior_formula"].items()
            if v is not None
        },
    }
    decision_prior = prior["pooled_prior_formula"][DECISION_SR]
    admit_note = decision_prior is not None and decision_prior >= NOTE_FLOOR_30Y
    admit_harness = (
        decision_prior is not None and decision_prior >= bars["harness_binding_floor_k3_oos_half"]
    )

    # JP: study-only (daily JGB yields start 2007), signals and P&L rho over 2007-06 ->
    try:
        close_jp, diag_jp = build_panel((*PRIMARY, "JP"), JP_START)
        ev_jp = {m: window_events(close_jp, m) for m in (*PRIMARY, "JP")}
        jp = {"panel": diag_jp["panel"], "JP_data": diag_jp["JP"], **_signal_block(ev_jp)}
    except FileNotFoundError as exc:  # pragma: no cover - fornax only
        jp = {"error": str(exc)}

    out = {
        "pod": "podAC_pension_breadth",
        "ticket": "qs-2ytu.14",
        "step": "admission step 1 — correlation study (no gate run; no intl Sharpe computed)",
        "family": "pension_rebal",
        "markets_primary": list(PRIMARY),
        "data": diag,
        "signals_and_pnl_correlation": sig,
        "daily": daily,
        "control_overlap_equity_only_mtd": ctrl,
        "pooled_prior": prior,
        "decision_sr_single": DECISION_SR,
        "decision_pooled_prior": decision_prior,
        "bars": bars,
        "admit_vs_note_floor_0.304": bool(admit_note),
        "admit_vs_harness_binding_floor": bool(admit_harness),
        "jp_study_only_2007": jp,
    }
    path = HERE / "results_correlation_study.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {
                k: out[k]
                for k in (
                    "signals_and_pnl_correlation",
                    "daily",
                    "control_overlap_equity_only_mtd",
                    "pooled_prior",
                    "bars",
                    "admit_vs_note_floor_0.304",
                    "admit_vs_harness_binding_floor",
                )
            },
            indent=2,
            default=str,
        )
    )
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
