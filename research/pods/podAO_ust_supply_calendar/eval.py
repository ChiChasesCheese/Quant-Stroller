"""Pod AO -- US Treasury supply-calendar price pressure, two pre-registered arms (qs-2ytu.27).

Pre-registration: ``README.md`` in this directory (committed before any real-data run of this
file; the 0-trial data gate ``data_gate.py`` ran first and built no book).

Family ``ust_supply_calendar`` (new), ``n_trials = 2`` for both arms (honest k = 2, no
inherited trials, ``use_ledger_trials=False``):

* ``auction_dip`` (Lou-Yan-Zhang RFS 2013): per 2y / 5y / 10y sleeve, short the tenor's CMT
  excess return over the PIT pre-auction window and long it over the same-length post-auction
  window (``L = min(5, sessions since the announcement)``); book = sleeves / 3.
* ``month_end_extension`` (Hartley-Schwarz 2019): long the 10y CMT excess return over the last
  3 sessions of every month.

Each arm must also show **dose-response** (auction size; expected index extension) and beat a
**same-count random-day placebo** -- calendar dummies are on the ledger's do-not-run list, so the
money has to come from the mechanism.

    FORNAX_DIR=workspace/zc/pods-run-podAO scripts/pod_fleet.sh run podAO_ust_supply_calendar
    uv run python research/pods/podAO_ust_supply_calendar/eval.py --synthetic   # offline controls
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import supply as sp  # noqa: E402

from quant.backtest.engine import VectorEngine  # noqa: E402
from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.core.cost_model import cost_bps  # noqa: E402
from quant.data.quality import Severity  # noqa: E402
from quant.experiment.harness import run_experiment  # noqa: E402
from quant.experiment.stats import breakeven_sharpe  # noqa: E402

FAMILY = "ust_supply_calendar"
STACK = "alpha"
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows
MARKET = "us.stock"  # us.stock central = 2.8 bp one-way per leg (README "Cost")
COST_SCENARIO = "central"
PPY = 252
N_FOLDS = 5
N_TRIALS = 2  # admission k: auction_dip + month_end_extension (README)

# --- pre-registered thresholds (README "Pass criteria") -- nothing below is swept ----------
ADMIT_BREAKEVEN = 0.319  # breakeven_sharpe(2, 46y)
ADMIT_FLOOR = 0.17  # admission floor (2x cost bar)
WORST_FOLD_FLOOR = -0.5
DOSE_T = 1.65  # one-sided 5 %
PLACEBO_P = 0.05
N_PLACEBO = 1000
PLACEBO_SEED = 20261019
ARMS: dict[str, dict[str, Any]] = {
    "auction_dip": {"lookback": 10, "holding": 10, "split": "2013-08-01"},
    "month_end_extension": {"lookback": 5, "holding": sp.ME_T, "split": "2019-08-01"},
}
PODAC_FEE_BPS = 2.8


# ============================================================================ helpers ==
def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=PPY).sharpe)


def _ann(r: pd.Series) -> dict[str, float]:
    r = r.dropna()
    return {
        "sharpe": _sharpe(r),
        "ann_return": float(r.mean() * PPY) if len(r) else float("nan"),
        "ann_vol": float(r.std() * np.sqrt(PPY)) if len(r) > 1 else float("nan"),
        "years": len(r) / PPY,
    }


def _r(x: Any, nd: int = 4) -> Any:
    if x is None:
        return None
    try:
        xf = float(x)
    except (TypeError, ValueError):
        return x
    return round(xf, nd) if np.isfinite(xf) else None


def _rd(d: dict[str, Any], nd: int = 4) -> dict[str, Any]:
    return {k: (_rd(v, nd) if isinstance(v, dict) else _r(v, nd)) for k, v in d.items()}


def signal_factory(
    arm: str, cal: sp.BondCalendar, events: pd.DataFrame
) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """The arm's weight rule over whatever (possibly truncated) index the harness hands it.
    ``cal`` / ``events`` are announced-in-advance schedules (closure), never the price data."""
    if arm == "auction_dip":

        def auction_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return sp.auction_weights(events, cal, pd.DatetimeIndex(bundle["close"].index))

        return auction_signal

    def month_end_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return sp.month_end_weights(cal, pd.DatetimeIndex(bundle["close"].index))

    return month_end_signal


def full_path(
    sig: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    fee_frac: float,
) -> tuple[pd.Series, pd.DataFrame]:
    """The fixed rule on the whole sample (nothing fitted; report-only, never in the DSR)."""
    close = bundle["close"]
    w = sig(bundle).shift(1).fillna(0.0)
    rets = close.pct_change(fill_method=None).fillna(0.0)
    dw = w.diff().abs()
    dw.iloc[0] = w.iloc[0].abs()
    return (w * rets).sum(axis=1) - dw.sum(axis=1) * fee_frac, w


# ============================================================================== dose ==
def _logx(x: pd.Series) -> np.ndarray:
    return np.log(np.maximum(x.to_numpy(dtype=float), 0.1))


def dose_auction(events: pd.DataFrame, rets: pd.DataFrame, cal: sp.BondCalendar) -> dict[str, Any]:
    """Per PIT event (gross): ``pnl`` standardised within tenor vs ``log(size_ratio)`` demeaned
    within tenor (tenor fixed effects). Binding: slope > 0 and HC0 t >= DOSE_T."""
    ev = sp.event_pnl(events, rets, cal).dropna(subset=["size_ratio"])
    if ev.empty:
        return {"n": 0}
    y = ev.groupby("tenor")["pnl"].transform(lambda s: s / s.std(ddof=1))
    x = pd.Series(_logx(ev["size_ratio"]), index=ev.index)
    x = x - x.groupby(ev["tenor"]).transform("mean")
    fit = sp.ols_slope(y.to_numpy(), x.to_numpy())
    q = pd.qcut(x, 3, labels=["low", "mid", "high"])
    per_tenor = {}
    for c, g in ev.groupby("tenor"):
        xs = _logx(g["size_ratio"])
        per_tenor[str(c)] = {
            "n": len(g),
            "mean_pnl_bp": float(g["pnl"].mean() * 1e4),
            "t_nw12": sp.newey_west_t(g["pnl"].to_numpy(), 12),
            "mean_pre_bp": float(g["pre"].mean() * 1e4),
            "mean_post_bp": float(g["post"].mean() * 1e4),
            "mean_L": float(g["L"].mean()),
            "slope_raw_bp_per_log_size": sp.ols_slope(g["pnl"].to_numpy() * 1e4, xs)["slope"],
            "t_raw": sp.ols_slope(g["pnl"].to_numpy() * 1e4, xs)["t_hc0"],
        }
    return {
        "dose_variable": "log(offering / mean of prior 6 same-tenor offerings), within-tenor",
        "slope_std_pnl_per_log_size": fit["slope"],
        "t_hc0": fit["t_hc0"],
        "n_events": fit["n"],
        "std_pnl_by_size_tercile": {
            str(k): float(v) for k, v in y.groupby(q, observed=True).mean().items()
        },
        "per_tenor": per_tenor,
        "pass": bool(np.isfinite(fit["t_hc0"]) and fit["slope"] > 0 and fit["t_hc0"] >= DOSE_T),
    }


def month_window_returns(rets: pd.DataFrame, cal: sp.BondCalendar) -> pd.Series:
    """Per month: the gross 10y excess return the arm earns (sessions k = ME_T-1 .. 0)."""
    k = cal.k_from_month_end().to_numpy()
    r = rets.reindex(cal.sessions).fillna(0.0)[sp.ME_INSTRUMENT].to_numpy()
    m = k <= sp.ME_T - 1
    month = cal.sessions.tz_convert(None).to_period("M")
    return pd.Series(r[m], index=month[m]).groupby(level=0).sum()


def dose_month_end(
    auctions: pd.DataFrame, rets: pd.DataFrame, cal: sp.BondCalendar
) -> dict[str, Any]:
    """Per month (gross) window return vs ``log(ext_ratio)``. Binding: slope > 0, t >= DOSE_T."""
    ext = sp.month_extension(auctions, cal)
    y = month_window_returns(rets, cal)
    df = pd.DataFrame({"y": y}).join(ext, how="inner").dropna(subset=["y", "ext_ratio"])
    if df.empty:
        return {"n": 0}
    x = _logx(df["ext_ratio"])
    fit = sp.ols_slope(df["y"].to_numpy() * 1e4, x)
    q = pd.qcut(pd.Series(x, index=df.index), 3, labels=["low", "mid", "high"])
    ref = df.groupby("refunding_month")["y"].agg(["mean", "std", "count"])
    return {
        "dose_variable": "log(month's announced new-issue duration supply / prior-12m mean)",
        "slope_bp_per_log_ext": fit["slope"],
        "t_hc0": fit["t_hc0"],
        "n_months": fit["n"],
        "window_bp_by_ext_tercile": {
            str(k): float(v) * 1e4 for k, v in df["y"].groupby(q, observed=True).mean().items()
        },
        "refunding_vs_other_bp": {
            ("refunding" if bool(k) else "other"): {
                "mean_bp": float(v["mean"]) * 1e4,
                "n": int(v["count"]),
            }
            for k, v in ref.iterrows()
        },
        "ext_unannounced_at_entry_share": float(
            df["ext_unannounced_at_entry"].sum()
            / max(float((df["ext"] + df["ext_unannounced_at_entry"]).sum()), 1e-9)
        ),
        "pass": bool(np.isfinite(fit["t_hc0"]) and fit["slope"] > 0 and fit["t_hc0"] >= DOSE_T),
    }


# =========================================================================== placebo ==
def _gross_sharpe_from_w(w: np.ndarray, r: np.ndarray) -> float:
    """Gross daily path Sharpe of weight rows ``w`` (rows x cols) on returns ``r`` (1-bar lag)."""
    p = (w[:-1] * r[1:]).sum(axis=1)
    sd = p.std()
    return float(p.mean() / sd * np.sqrt(PPY)) if sd > 0 else float("nan")


def placebo(
    arm: str, events: pd.DataFrame, rets: pd.DataFrame, cal: sp.BondCalendar
) -> dict[str, Any]:
    """Same-count random-day placebo on the gross full-path Sharpe.

    ``auction_dip``: every event keeps its tenor and PIT length L but its auction session is
    drawn uniformly from the calendar. ``month_end_extension``: every month keeps one window of
    ME_T sessions, placed uniformly at random inside the month. p = (1 + #placebo >= real) /
    (1 + N_PLACEBO); binding p <= PLACEBO_P."""
    rng = np.random.default_rng(PLACEBO_SEED)
    r = rets.reindex(cal.sessions).fillna(0.0)[list(sp.TENORS)].to_numpy()
    n = len(cal.sessions)
    cols = list(sp.TENORS)
    if arm == "auction_dip":
        ev = events[events["L"] > 0]
        groups = [
            (cols.index(c), g["L"].to_numpy(dtype=int)) for c, g in ev.groupby("tenor", sort=True)
        ]

        def build(i0s: list[np.ndarray]) -> np.ndarray:
            w = np.zeros((n + 1, len(cols)))
            for (j, ls), i0 in zip(groups, i0s, strict=True):
                np.add.at(w[:, j], np.maximum(i0 - ls, 0), -1.0)
                np.add.at(w[:, j], i0, 2.0)
                np.add.at(w[:, j], np.minimum(i0 + ls, n), -1.0)
            return np.clip(np.cumsum(w, axis=0)[:n], -1.0, 1.0) / len(cols)

        real_i0 = [ev.loc[ev["tenor"] == cols[j], "i0"].to_numpy(dtype=int) for j, _ in groups]
        real = _gross_sharpe_from_w(build(real_i0), r)
        draws = []
        for _ in range(N_PLACEBO):
            i0s = [rng.integers(ls, n - ls) for _, ls in groups]
            draws.append(_gross_sharpe_from_w(build(i0s), r))
    else:
        j = cols.index(sp.ME_INSTRUMENT)
        month = cal.sessions.tz_convert(None).to_period("M")
        codes, uniq = pd.factorize(month)
        starts = np.searchsorted(codes, np.arange(len(uniq)), side="left")
        ends = np.searchsorted(codes, np.arange(len(uniq)), side="right")  # exclusive
        size = ends - starts

        def build_me(first_ret: np.ndarray) -> np.ndarray:
            w = np.zeros((n + 1, len(cols)))
            # earns returns first_ret .. first_ret + ME_T - 1 -> weight rows one bar earlier
            np.add.at(w[:, j], np.maximum(first_ret - 1, 0), 1.0)
            np.add.at(w[:, j], np.minimum(first_ret - 1 + sp.ME_T, n), -1.0)
            return np.clip(np.cumsum(w, axis=0)[:n], 0.0, 1.0)

        ok = size >= sp.ME_T + 1
        real_first = (ends - sp.ME_T)[ok]
        real = _gross_sharpe_from_w(build_me(real_first), r)
        draws = []
        for _ in range(N_PLACEBO):
            off = rng.integers(1, size[ok] - sp.ME_T + 1)  # first earned return inside the month
            draws.append(_gross_sharpe_from_w(build_me(starts[ok] + off), r))
    d = np.array(draws)
    p = float((1 + np.sum(d >= real)) / (1 + len(d)))
    return {
        "statistic": "gross full-path Sharpe",
        "real": real,
        "placebo_mean": float(np.nanmean(d)),
        "placebo_p95": float(np.nanpercentile(d, 95)),
        "p_value": p,
        "n_draws": len(d),
        "pass": bool(p <= PLACEBO_P),
    }


# ======================================================================== diagnostics ==
def month_end_overlap(events: pd.DataFrame, rets: pd.DataFrame, cal: sp.BondCalendar) -> dict:
    """Report-only: how much of arm 1's gross event P&L sits on events whose post window
    touches the month's last ME_T sessions (the HS window) -- the cross-arm confound."""
    ev = sp.event_pnl(events, rets, cal)
    if ev.empty:
        return {}
    k = cal.k_from_month_end().to_numpy()
    i0 = ev["i0"].to_numpy(dtype=int)
    ln = ev["L"].to_numpy(dtype=int)
    touch = np.array(
        [
            bool(np.any(k[a + 1 : min(a + b + 1, len(k))] <= sp.ME_T - 1))
            for a, b in zip(i0, ln, strict=True)
        ]
    )
    tot = float(ev["pnl"].sum())
    return {
        "share_events_touching_month_end": float(touch.mean()),
        "share_gross_pnl_from_touching": float(ev.loc[touch, "pnl"].sum() / tot) if tot else None,
        "mean_pnl_bp_touching": float(ev.loc[touch, "pnl"].mean() * 1e4) if touch.any() else None,
        "mean_pnl_bp_not_touching": float(ev.loc[~touch, "pnl"].mean() * 1e4)
        if (~touch).any()
        else None,
        "t_nw12_not_touching": sp.newey_west_t(ev.loc[~touch, "pnl"].to_numpy(), 12),
    }


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def dm4_returns() -> pd.Series:
    """The confirmed pension_rebal DM4 book (podAC weights, podAD-confirmed) research net
    returns at 2.8 bp -- report-only correlation target."""
    br = _load_mod("podac_breadth", HERE.parent / "podAC_pension_breadth" / "breadth.py")
    close, _ = br.build_panel(br.PRIMARY, "1996-03-01")
    w = br.pooled_weights(close, br.PRIMARY)
    ret = close.pct_change(fill_method=None).fillna(0.0)
    w = w.reindex(index=close.index).fillna(0.0)
    traded = (w - w.shift(1, fill_value=0.0)).abs()
    out = (w.shift(1, fill_value=0.0) * ret).sum(axis=1) - traded.sum(axis=1) * PODAC_FEE_BPS / 1e4
    out.index = sp._utc(pd.Index(out.index))
    return out


def _corr(a: pd.Series, b: pd.Series) -> dict[str, Any]:
    a = a.copy()
    b = b.copy()
    a.index = sp._utc(pd.Index(a.index))
    b.index = sp._utc(pd.Index(b.index))
    j = pd.concat([a.rename("a"), b.rename("b")], axis=1, join="inner").dropna()
    wk = j.groupby(pd.Grouper(freq="W-FRI")).sum()
    return {
        "daily": float(j["a"].corr(j["b"])) if len(j) > 20 else None,
        "weekly": float(wk["a"].corr(wk["b"])) if len(wk) > 20 else None,
        "n_days": len(j),
        "span": [str(j.index.min().date()), str(j.index.max().date())] if len(j) else None,
    }


# ========================================================================== evaluate ==
def evaluate(
    arm: str,
    bundle: dict[str, pd.DataFrame],
    cal: sp.BondCalendar,
    auctions: pd.DataFrame,
    label: str,
    ledger: Path,
) -> tuple[dict[str, Any], pd.Series]:
    cfg = ARMS[arm]
    events = sp.auction_events(auctions, cal)
    sig = signal_factory(arm, cal, events)
    fee_bps = cost_bps(MARKET, COST_SCENARIO)
    t0 = time.time()
    res = run_experiment(
        sig,
        bundle,
        family=FAMILY,
        stack=STACK,
        arm="strategy",  # ledger arm role; the pod arm name is in exp_id
        lookback=cfg["lookback"],
        holding=cfg["holding"],
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        # US rates via CMT legs: no price limits, lot 1, shortable -- the harness appends
        # us.stock's own MarketStructure; there is no venue limit panel (podZ precedent).
        construct=None,
        ledger_root=ledger,
        use_ledger_trials=False,  # new family: the honest count is passed explicitly
        exp_id=f"podAO_{arm}_{label}",
    )
    print(
        f"[{arm}] run_experiment: {res.verdict} sharpe={res.sharpe:.3f} ({time.time() - t0:.0f}s)"
    )
    oos: pd.Series = res.detail["oos_returns"]
    folds: list[dict[str, Any]] = []
    folds_obj = res.detail.get("folds")
    if folds_obj is not None:
        for a, b in folds_obj.spans:
            folds.append({"start": str(a.date()), "end": str(b.date()), **_ann(oos.loc[a:b])})
    fold_sr = [f["sharpe"] for f in folds]
    worst = float(np.nanmin(fold_sr)) if fold_sr and np.isfinite(fold_sr).any() else float("nan")

    eng = VectorEngine()
    emb = max(cfg["lookback"], cfg["holding"])
    r2, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=2 * fee_bps / 1e4)
    r1, w_oos, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=fee_bps / 1e4)
    r0, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=emb, fee=0.0)
    s2 = _sharpe(r2)

    full, w_full = full_path(sig, bundle, fee_bps / 1e4)
    full_gross, _ = full_path(sig, bundle, 0.0)
    split = pd.Timestamp(cfg["split"], tz="UTC")
    pre, post = full.loc[full.index < split], full.loc[full.index >= split]
    per_year = {str(y): _r(_sharpe(v), 3) for y, v in full.groupby(full.index.year)}

    rets = bundle["close"].pct_change(fill_method=None).fillna(0.0)
    if arm == "auction_dip":
        dose = dose_auction(events, rets, cal)
        extra = {"month_end_overlap": month_end_overlap(events, rets, cal)}
    else:
        dose = dose_month_end(auctions, rets, cal)
        extra = {}
    plc = placebo(arm, events, rets, cal)

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.319": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_-0.5": bool(np.isfinite(worst) and worst >= WORST_FOLD_FLOOR),
        "P4_2x_cost_ge_0.17": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_dose_response": bool(dose.get("pass", False)),
        "P6_placebo_p_le_0.05": bool(plc["pass"]),
        "P7_regimes_both_positive": bool(_sharpe(pre) > 0 and _sharpe(post) > 0),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    out = {
        "arm": arm,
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
        "sharpe_5f_oos_net": _r(sharpe),
        "dsr_prob_k2": _r(dsr_p),
        "oos_span": [str(oos.dropna().index.min().date()), str(oos.dropna().index.max().date())],
        "oos_years": _r(n_oos / PPY, 2),
        "breakeven_sharpe_k2_oos_window": _r(
            breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY), 3
        ),
        "breakeven_sharpe_k2_admission_46y": ADMIT_BREAKEVEN,
        "folds": [{k: _r(v) if isinstance(v, float) else v for k, v in f.items()} for f in folds],
        "per_fold_oos_sharpe": [_r(x) for x in fold_sr],
        "worst_fold": _r(worst),
        "sharpe_oos_engine_1x_recheck": _r(_sharpe(r1)),
        "sharpe_2x_cost": _r(s2),
        "sharpe_gross_no_cost_oos": _r(_sharpe(r0)),
        "max_dd_oos": _r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": _rd(_ann(oos)),
        "turnover_sides_per_year_oos": _r(float(w_oos.diff().abs().sum(axis=1).mean()) * PPY, 1),
        "full_path_net": _rd(_ann(full)),
        "full_path_gross": _rd(_ann(full_gross)),
        f"regime_pre_{cfg['split'][:4]}_net": _rd(_ann(pre)),
        f"regime_{cfg['split'][:4]}_end_net": _rd(_ann(post)),
        "per_year_full_path_net_sharpe": per_year,
        "dose_response": _rd(dose),
        "placebo": _rd(plc),
        "exposure_share_of_sessions_full_path": _r(float((w_full.abs().sum(axis=1) > 0).mean()), 3),
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps_per_leg": fee_bps,
            "x2_one_way_bps_per_leg": 2 * fee_bps,
        },
        **{k: _rd(v) for k, v in extra.items()},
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
    if "P2_oos_sharpe_ge_0.319" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_-0.5" in failed:
        parts.append(f"worst fold {worst:.2f} < {WORST_FOLD_FLOOR}")
    if "P4_2x_cost_ge_0.17" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < {ADMIT_FLOOR}")
    if "P5_dose_response" in failed:
        parts.append(
            f"dose-response slope t {dose.get('t_hc0', float('nan')):.2f} (need > {DOSE_T})"
        )
    if "P6_placebo_p_le_0.05" in failed:
        parts.append(f"random-day placebo p {plc['p_value']:.3f} (real gross SR {plc['real']:.2f})")
    if "P7_regimes_both_positive" in failed:
        parts.append(f"regime split {_sharpe(pre):.2f} / {_sharpe(post):.2f}")
    return "; ".join(parts)


# ========================================================================== synthetic ==
def synthetic_world(
    *, auction: bool, month_end: str | None, seed: int = 27
) -> tuple[dict[str, pd.DataFrame], sp.BondCalendar, pd.DataFrame]:
    """Business-day calendar 1980->2026 with a regular auction schedule and noise returns.

    ``auction=True`` plants the LYZ dip: over each event's PIT window the tenor falls
    ``d x size_ratio`` before and recovers it after. ``month_end="dose"`` plants a month-end
    10y drift proportional to the month's index extension; ``"calendar"`` plants a constant
    month-end drift with NO extension information -- a pure calendar dummy P5 must reject."""
    rng = np.random.default_rng(seed)
    sess = pd.bdate_range("1980-01-02", "2026-06-30", tz="UTC")
    cal = sp.BondCalendar(sessions=sess)
    n = len(sess)
    month = sess.tz_convert(None).to_period("M")
    last = pd.Series(sess, index=month).groupby(level=0).last()
    rows = []
    for m, me in last.items():
        mpos = sess.get_loc(me)
        trend = 1.0 + 0.04 * (m.year - 1980)
        specs = [("2-Year", mpos - 4), ("5-Year", mpos - 3)]
        if m.month in (2, 5, 8, 11):
            specs += [("10-Year", mpos - 13), ("30-Year", mpos - 12)]
        for term, ipos in specs:
            yrs = int(term.split("-")[0])
            amt = float(rng.lognormal(np.log(10e9 * trend * (yrs / 2) ** 0.3), 0.25))
            auc = sess[ipos]
            issue = me if yrs in (2, 5) else sess[min(ipos + 5, n - 1)]
            rows.append(
                {
                    "cusip": f"S{m}{yrs}",
                    "security_type": "Bond" if yrs == 30 else "Note",
                    "security_term": term,
                    "original_security_term": term,
                    "announcemt_date": sess[ipos - 6],
                    "auction_date": auc,
                    "issue_date": issue,
                    "maturity_date": issue + pd.DateOffset(years=yrs),
                    "offering_amt": amt,
                    "total_accepted": amt,
                    "reopening": False,
                    "inflation_index_security": False,
                    "floating_rate": False,
                }
            )
    auctions = pd.DataFrame(rows).sort_values("auction_date").reset_index(drop=True)
    vol = {"UST2": 0.0010, "UST5": 0.0028, "UST10": 0.0050}
    r = pd.DataFrame({c: rng.normal(0.00005, v, n) for c, v in vol.items()}, index=sess)
    if auction:
        ev = sp.auction_events(auctions, cal)
        depth = {"UST2": 0.0012, "UST5": 0.0030, "UST10": 0.0050}
        for e in ev[ev["L"] > 0].itertuples():
            i0, ln, c = int(e.i0), int(e.L), str(e.tenor)
            if i0 - ln + 1 < 0 or i0 + ln >= n:
                continue
            d = depth[c] * float(np.nan_to_num(e.size_ratio, nan=1.0))
            r.iloc[i0 - ln + 1 : i0 + 1, r.columns.get_loc(c)] -= d / ln
            r.iloc[i0 + 1 : i0 + ln + 1, r.columns.get_loc(c)] += d / ln
    if month_end is not None:
        k = cal.k_from_month_end().to_numpy()
        win = k <= sp.ME_T - 1
        if month_end == "dose":
            ext = sp.month_extension(auctions, cal)["ext_ratio"].fillna(1.0)
            amp = 0.0011 * np.maximum(ext.reindex(month).to_numpy(), 0.0) ** 2
        else:
            amp = np.full(n, 0.0011)
        r.iloc[win, r.columns.get_loc("UST10")] += amp[win]
    close = 100.0 * (1.0 + r).cumprod()
    return {"close": close}, cal, auctions


# =============================================================================== main ==
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAO_ust_supply_calendar",
        "ticket": "qs-2ytu.27",
        "family": FAMILY,
        "stack": STACK,
        "market": MARKET,
        "arms": list(ARMS),
        "n_trials": N_TRIALS,
        "n_trials_charged_this_pod": N_TRIALS,
        "n_trials_run_this_pod": len(ARMS),
        "pre_registration": "research/pods/podAO_ust_supply_calendar/README.md",
        "data_gate": "research/pods/podAO_ust_supply_calendar/results_data_gate.json",
    }
    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podAO_synth_"))
        controls: dict[str, Any] = {}
        worlds = {
            "positive_control": {"auction": True, "month_end": "dose"},
            "negative_control_noise": {"auction": False, "month_end": None},
            "negative_control_calendar_only": {"auction": False, "month_end": "calendar"},
        }
        for name, kw in worlds.items():
            bundle, cal, auctions = synthetic_world(**kw)
            controls[name] = {}
            for arm in ARMS:
                r, _ = evaluate(arm, bundle, cal, auctions, f"synthetic_{name}", tmp / "ledger")
                controls[name][arm] = r
                print(
                    f"== {name}/{arm}: sharpe={r['sharpe_5f_oos_net']} 2x={r['sharpe_2x_cost']} "
                    f"worst={r['worst_fold']} dose_t={r['dose_response'].get('t_hc0')} "
                    f"placebo_p={r['placebo']['p_value']} -> {r['verdict']} {r['failed_criteria']}",
                    flush=True,
                )
        pos, noise, cal_only = (
            controls["positive_control"],
            controls["negative_control_noise"],
            controls["negative_control_calendar_only"],
        )
        me_cal = cal_only["month_end_extension"]
        result["controls"] = controls
        result["controls_ok"] = bool(
            all(pos[a]["verdict"] == "PASS" for a in ARMS)
            and all(noise[a]["verdict"] == "REJECT" for a in ARMS)
            and me_cal["verdict"] == "REJECT"
            and not me_cal["criteria"]["P5_dose_response"]
            and me_cal["criteria"]["P6_placebo_p_le_0.05"]  # month end IS special here...
            and (me_cal["full_path_gross"]["sharpe"] or 0) > 0  # ...and it makes money gross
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
        arms_out: dict[str, Any] = {}
        paths: dict[str, pd.Series] = {}
        for arm in ARMS:
            arms_out[arm], paths[arm] = evaluate(arm, bundle, cal, auctions, "ust_cmt", LEDGER)
            r = arms_out[arm]
            print(
                f"== {arm}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
                f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k2']} dose={r['dose_response']} "
                f"placebo={r['placebo']} -> {r['verdict']} ({r['death_cause']})",
                flush=True,
            )
        corr: dict[str, Any] = {"auction_dip_vs_month_end": _corr(*paths.values())}
        try:
            dm4 = dm4_returns()
            for arm, p in paths.items():
                corr[f"{arm}_vs_pension_rebal_dm4"] = _corr(p, dm4)
        except Exception as exc:  # report-only: never kill the verdict over a correlation
            corr["dm4_error"] = repr(exc)
        result["arms_results"] = arms_out
        result["correlations_full_path_net"] = corr
        result["verdict_by_arm"] = {a: v["verdict"] for a, v in arms_out.items()}
        result["verdict"] = "PASS" if "PASS" in result["verdict_by_arm"].values() else "REJECT"
        out = HERE / "results_ust_cmt.json"
        print(json.dumps(corr, indent=1, default=str))
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
