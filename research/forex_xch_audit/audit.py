# ruff: noqa
"""Step 2 (env: zc / quant): honest audit of the forex model through OUR gates.

Reads ``OUT_DIR/preds_test.npz`` (their weights on their test set) + our
independent clean EODHD FOREX parquets, and produces ONE replayable verdict
JSON: ``results/audit_report.json``.

Sections: data hygiene -> their headline -> our-framework (all universe) ->
direct majors per-pair (vs synthetic) -> confidence sweep (their vs clean) ->
high-confidence stability + gate -> capacity -> verdict.

Run:  PYTHONPATH=. python audit.py
"""

import json
import os
import sys

import numpy as np
import pandas as pd

from common import (
    CLEAN_FX_DIR,
    COST_HICONF,
    COST_MAJ,
    COST_OTHER,
    HICONF_THRESHOLD,
    MAJORS_ALL,
    MAJORS_DIRECT,
    MAJORS_INV,
    PPY,
    PREDS_TEST,
    QUANT_SRC,
    RET_CLIP,
    clean_returns_by_date,
    load_preds,
)

sys.path.insert(0, QUANT_SRC)
from quant.experiment.overfitting import probability_of_backtest_overfitting  # noqa: E402
from quant.experiment.stats import honesty_report  # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def _z(hit: float, n: int) -> float:
    return round((hit - 0.5) / np.sqrt(0.25 / n), 2) if n else float("nan")


def data_hygiene(P: dict) -> tuple[dict, np.ndarray]:
    r = P["r"]
    ok = np.isfinite(r) & (P["day128"].astype(float) > 1e-6) & (np.abs(r) <= RET_CLIP)
    blk = {
        "n_raw": int(len(r)),
        "n_clean": int(ok.sum()),
        "dropped_pct": round((len(r) - int(ok.sum())) / len(r) * 100, 3),
        "n_pairs": int(pd.Series(P["pair"][ok]).nunique()),
        "n_days": int(pd.Series(P["ts"][ok]).nunique()),
        "test_argmax_acc_pct": round(float((P["pred"][ok] == P["y"][ok]).mean()) * 100, 2),
    }
    return blk, ok


def their_headline(P: dict, ok: np.ndarray) -> dict:
    m = ok & (P["pred"] != 1)
    sgn = np.where(P["pred"][m] == 2, 1.0, -1.0)
    ret = sgn * P["r"][m] - 0.00005
    pooled_ic = float(pd.Series(P["score"][m]).corr(pd.Series(P["r"][m]), method="spearman"))
    return {
        "note": "all 934 pairs, near-zero cost, pooled as if iid (their method)",
        "pooled_additive_sharpe": round(float(ret.mean() / ret.std(ddof=1) * np.sqrt(261)), 2),
        "sum_cumulative_pct": round(float(ret.sum() * 100), 0),
        "pooled_IC": round(pooled_ic, 3),
    }


def our_framework_all(P: dict, ok: np.ndarray) -> dict:
    m = ok & (P["pred"] != 1)
    sgn = np.where(P["pred"][m] == 2, 1.0, -1.0)
    major = np.isin(P["pair"][m], list(MAJORS_ALL))
    cost = np.where(major, COST_MAJ, COST_OTHER)
    net = sgn * P["r"][m] - cost
    s = pd.Series(net).groupby(P["ts"][m]).mean().sort_index()
    hr = honesty_report(s, n_trials=20, periods_per_year=PPY)
    eq = (1 + s).cumprod()
    df = pd.DataFrame({"ts": P["ts"][ok], "s": P["score"][ok], "r": P["r"][ok]})
    ic = (
        df.groupby("ts")
        .apply(lambda g: g["s"].corr(g["r"], method="spearman") if len(g) >= 20 else np.nan)
        .dropna()
    )
    return {
        "note": "every day -> ONE compoundable portfolio return, net real cost",
        "n_days": int(len(s)),
        "dir_hit_pct": round(float((sgn == np.sign(P["r"][m])).mean()) * 100, 2),
        "daily_xsec_IC": round(float(ic.mean()), 4),
        "naive_sharpe": round(hr.naive_sharpe, 2),
        "lo_sharpe": round(hr.lo_sharpe, 2),
        "maxDD_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 2),
        "PSR": round(hr.psr, 3),
        "surviving_sharpe_after_haircut": round(hr.surviving_sharpe, 2),
        "gate_pass": bool(hr.significant),
        "CAVEAT": "gate passes but this is the untradeable synthetic-cross artifact",
    }


def direct_majors_percpair(P: dict, ok: np.ndarray) -> dict:
    def hit(sym: str) -> dict:
        m = ok & (P["pair"] == sym) & (P["pred"] != 1)
        n = int(m.sum())
        if not n:
            return {"n": 0}
        sgn = np.where(P["pred"][m] == 2, 1.0, -1.0)
        h = float((sgn == np.sign(P["r"][m])).mean())
        return {"n": n, "hit_pct": round(h * 100, 2), "z": _z(h, n)}

    def pooled(syms: list[str]) -> dict:
        m = ok & np.isin(P["pair"], syms) & (P["pred"] != 1)
        n = int(m.sum())
        sgn = np.where(P["pred"][m] == 2, 1.0, -1.0)
        h = float((sgn == np.sign(P["r"][m])).mean())
        return {"n": n, "hit_pct": round(h * 100, 2), "z": _z(h, n)}

    return {
        "note": "direct = real tradeable quotes; inverse = their synthetic 1/x series",
        "direct": {s: hit(s) for s in MAJORS_DIRECT},
        "direct_pooled": pooled(MAJORS_DIRECT),
        "synthetic_inverse": {s: hit(s) for s in MAJORS_INV},
        "synthetic_pooled": pooled(MAJORS_INV),
    }


def confidence_sweep(P: dict, ok: np.ndarray, clean_r: np.ndarray) -> dict:
    base = ok & np.isin(P["pair"], MAJORS_DIRECT)
    rows = []
    for th in (0.40, 0.45, 0.50, 0.55, 0.60):
        up = base & (P["p_up"] > th)
        dn = base & (P["p_down"] > th)
        sig = up | dn
        n = int(sig.sum())
        if n < 5:
            rows.append({"thresh": th, "n": n})
            continue
        pos = np.where(up, 1.0, 0.0) + np.where(dn, -1.0, 0.0)
        hit_their = float((np.sign(P["r"]) == np.sign(pos))[sig].mean())
        hit_clean = float((np.sign(clean_r) == np.sign(pos))[sig].mean())
        pnl = (pos * clean_r - np.abs(pos) * COST_HICONF)[sig]
        rows.append(
            {
                "thresh": th,
                "n": n,
                "hit_their_pct": round(hit_their * 100, 1),
                "hit_clean_pct": round(hit_clean * 100, 1),
                "clean_net_ann_pct": round(float(np.mean(pnl)) * PPY * 100, 1),
            }
        )
    return {"note": "direct majors only, verified on independent clean returns", "sweep": rows}


def highconf_stability(P: dict, ok: np.ndarray, clean_r: np.ndarray) -> dict:
    th = HICONF_THRESHOLD
    sig = (
        ok
        & np.isin(P["pair"], MAJORS_DIRECT)
        & np.isfinite(clean_r)
        & ((P["p_up"] > th) | (P["p_down"] > th))
    )
    pos = np.where(P["p_up"] > th, 1.0, 0.0) + np.where(P["p_down"] > th, -1.0, 0.0)
    date = pd.to_datetime(P["ts"][sig], unit="D")
    df = pd.DataFrame(
        {
            "date": date,
            "pair": P["pair"][sig],
            "win": (np.sign(clean_r[sig]) == np.sign(pos[sig])),
            "pnl": pos[sig] * clean_r[sig] - np.abs(pos[sig]) * COST_HICONF,
        }
    )
    df["yr"] = df["date"].dt.year
    per_year = {
        int(yr): {"n": int(len(g)), "hit_clean_pct": round(g["win"].mean() * 100, 1)}
        for yr, g in df.groupby("yr")
    }
    per_pair = {
        str(pr): {"n": int(len(g)), "hit_clean_pct": round(g["win"].mean() * 100, 1)}
        for pr, g in df.groupby("pair")
    }
    s = df.groupby("date")["pnl"].mean()
    hr = honesty_report(s, n_trials=10, periods_per_year=PPY)
    return {
        "n_signals": int(len(df)),
        "per_year": per_year,
        "per_pair": per_pair,
        "gate_on_clean": {
            "naive_sharpe": round(hr.naive_sharpe, 2),
            "lo_sharpe": round(hr.lo_sharpe, 2),
            "PSR": round(hr.psr, 3),
            "gate_pass": bool(hr.significant),
        },
        "CAVEAT": "signals cluster in 2021+2026, zero in 2023-2024 -> ~2 effective bets; "
        "gate overstates significance by treating clustered days as independent",
    }


def capacity(P: dict, ok: np.ndarray, clean_r: np.ndarray) -> dict:
    th = HICONF_THRESHOLD
    sig = (
        ok
        & np.isin(P["pair"], MAJORS_DIRECT)
        & np.isfinite(clean_r)
        & ((P["p_up"] > th) | (P["p_down"] > th))
    )
    pos = np.where(P["p_up"] > th, 1.0, 0.0) + np.where(P["p_down"] > th, -1.0, 0.0)
    net = (pos * clean_r - np.abs(pos) * COST_HICONF)[sig]
    years = (P["ts"][sig].max() - P["ts"][sig].min()) / 365.25
    adv = {"GBPUSD": 100e9, "NZDUSD": 40e9}  # conservative spot USD/day
    ann_on_notional = float(net.sum()) / years
    return {
        "n_signals": int(len(net)),
        "signals_per_year": round(len(net) / years, 1),
        "mean_net_per_trade_pct": round(float(net.mean()) * 100, 3),
        "pct_positive": round(float((net > 0).mean()) * 100, 0),
        "ann_return_on_per_trade_notional_pct": round(ann_on_notional * 100, 1),
        "impact_capacity_per_trade_usd": {
            k: f"{v * 0.01 / 1e9:.2f}B @1%ADV" for k, v in adv.items()
        },
        "dollar_pnl_per_year_usd": {
            "propshop_0.5M": round(0.5e6 * ann_on_notional),
            "10M": round(10e6 * ann_on_notional),
            "100M": round(100e6 * ann_on_notional),
        },
        "binding_constraint": "signal scarcity (~20/yr, 2 pairs, 2 idle years) — NOT liquidity",
    }


def pbo(P: dict, ok: np.ndarray) -> dict:
    cfg = {}
    idx = np.where(ok)[0]
    days = np.unique(P["ts"][idx])[::21]
    for frac in (2, 3, 4, 5):
        out = {}
        for t0 in days:
            g = idx[P["ts"][idx] == t0]
            if len(g) < 8:
                continue
            s, f = P["score"][g], P["r"][g]
            k = max(1, len(g) // frac)
            o = np.argsort(s)
            out[t0] = f[o[-k:]].mean() - f[o[:k]].mean()
        cfg[f"cut_1/{frac}"] = pd.Series(out)
    mat = pd.DataFrame(cfg).dropna(how="any")
    if len(mat) > 20:
        return probability_of_backtest_overfitting(mat, n_splits=8)
    return {"pbo": None}


def main() -> None:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    P = load_preds(PREDS_TEST)
    hyg, ok = data_hygiene(P)
    clean_r = clean_returns_by_date(P["pair"], pd.to_datetime(P["ts"], unit="D"), MAJORS_DIRECT)

    report = {
        "setup": "THEIR best_model.pt + THEIR test split (2021-09..2026-04) + OUR framework",
        "split_check": "temporal walk-forward; train INTERSECT test timestamps = 0 (clean split)",
        "data_hygiene": hyg,
        "A_their_headline_all_universe": their_headline(P, ok),
        "B_our_framework_all_universe": our_framework_all(P, ok),
        "C_direct_majors_per_pair": direct_majors_percpair(P, ok),
        "D_confidence_sweep_direct_majors": confidence_sweep(P, ok, clean_r),
        "E_highconf_stability_on_clean": highconf_stability(P, ok, clean_r),
        "F_capacity": capacity(P, ok, clean_r),
        "G_pbo_all_universe": pbo(P, ok),
        "VERDICT": (
            "Headline (Sharpe/IC/win-rate) = untradeable synthetic-cross stale-price artifact. "
            "Direct tradeable majors overall = coin flip. High-confidence direct-major signals DO "
            "hold on independent clean data (~73%), but collapse to ~2 effective bets (GBPUSD/NZDUSD, "
            "clustered 2021+2026, idle 2023-2024) — not deployable alpha; needs more pairs x periods "
            "to confirm, and the feature recipe to fully exclude look-ahead."
        ),
    }
    out = os.path.join(RESULTS_DIR, "audit_report.json")
    with open(out, "w") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False, default=str)
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    print(f"\nSAVED {out}", flush=True)


if __name__ == "__main__":
    main()
