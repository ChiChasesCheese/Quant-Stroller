"""Pod AP — US dividend-month premium on PIT S&P 500 payers (qs-2ytu.28).

Pre-registration: ``README.md`` in this directory (committed before any real-data run).
Data gate (0 trials): ``data_gate.py`` -> ``results_data_gate.json``.

Mechanism (Hartzmark-Solomon 2013 JFE, "The dividend month premium"): dividend-seeking investors
(income funds, retail holders who treat a dividend as "free money") buy predictable payers ahead
of the ex-date regardless of price, pushing cum-dividend prices up in the month a dividend is
expected. HS 1927-2009 CRSP: stocks in their predicted dividend month beat payers outside it by
~37 bp/month. The predicted month is read from the ex-date observed 12 months earlier, so the
signal is public a year in advance and needs no forward ex-date.

ONE arm, family ``dividend_month_premium`` (new), ``n_trials = 1``. Book (``divmonth.book_weights``):
dollar-neutral, equal-weight; on the last session of month M-1, among PIT S&P 500 members that
paid a regular dividend in M-12..M-1, long (+0.5) the names with a regular ex-date in M-12, short
(-0.5) the rest; held through month M.

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podAP scripts/pod_fleet.sh run podAP_dividend_month

Offline smoke (positive + noise controls through the real ``run_experiment`` path)::

    uv run python research/pods/podAP_dividend_month/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))

from cn_lockup_supply import limit_aware_construct
from divmonth import (
    book_weights,
    event_yield_panel,
    exdiv_panel,
    monthly_flags,
    sessions_from_month_end,
    trailing_yield,
    xnys_sessions,
)

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_bps
from quant.core.market_structure import ConstructFn
from quant.data.quality import Severity, audit_panels
from quant.experiment.harness import run_experiment
from quant.experiment.stats import breakeven_sharpe

HERE = Path(__file__).resolve().parent
FAMILY = "dividend_month_premium"
STACK = "alpha"
ARM = "pred12_ls_ew"
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows
MARKET = "us.stock"
COST_SCENARIO = "central"
PPY = 252
N_FOLDS = 5

# --- pre-registered configuration (README) -- nothing below is swept ------------------------
START, END = "2000-01-03", "2026-07-25"  # admission window; first book month 2001-01
LOOKBACK = 260  # 12 months of ex-dates feed the signal
HOLDING = 21  # monthly book
REGIME_SPLIT = "2013-01-01"  # HS published (JFE 2013)

# --- trial accounting + bars ------------------------------------------------------------------
N_TRIALS = 1
ADMIT_BREAKEVEN = 0.43  # breakeven_sharpe(1, 25y) — admission bar
ADMIT_FLOOR = 0.28  # admission floor (2x-cost bar)
WORST_FOLD_FLOOR = -0.5  # ~1 SE below zero for a ~2.6y fold


def construct() -> ConstructFn:
    return limit_aware_construct(MARKET)


def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return book_weights(bundle)


def _effective(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The weights the harness trades: signal then the pre-registered construct."""
    return construct()(signal(bundle), bundle)


# =========================================================================== data loaders ==
def load_real() -> tuple[dict[str, pd.DataFrame], pd.DataFrame, dict[str, Any]]:
    from quant.data.panel import us_ohlcv_panels
    from quant.data.raw import raw_bars, raw_dividends

    t0 = time.time()
    # the us.stock builder behind ohlcv_panels(MARKET, ...) — called directly because the
    # dispatcher does not forward ``audit=`` to it (it always audits; see amendment A1)
    panels = us_ohlcv_panels(
        pd.Timestamp(START, tz="UTC"), pd.Timestamp(END, tz="UTC"), audit=False
    )
    panels, basis_dropped = _drop_basis_inconsistent(panels)
    audit_panels(panels).raise_if_failed()  # the full, unwaived panel gate on what we trade
    close = panels["close"]
    if close.empty:
        raise FileNotFoundError("us.stock raw panel empty — run on fornax")
    codes = [str(c) for c in close.columns]
    idx = pd.DatetimeIndex(close.index)
    print(f"panel {close.shape} ({time.time() - t0:.0f}s)", flush=True)
    events = {c: raw_dividends(c) for c in codes}
    raw_close: dict[str, pd.Series] = {}
    for c in codes:
        b = raw_bars("US", c, basis="raw", start="1999-01-01", end=END)
        if not b.empty:
            raw_close[c] = b.set_index("ts")["close"].astype(float)
    ex = exdiv_panel(events, idx, codes)
    evy = event_yield_panel(events, raw_close, idx, codes)
    print(f"events loaded ({time.time() - t0:.0f}s)", flush=True)
    diag = {
        "panel_shape": list(close.shape),
        "dropped_open_close_basis_inconsistent": basis_dropped,
        "span": [str(idx.min().date()), str(idx.max().date())],
        "names_with_regular_dividend_in_panel": int((ex.sum() > 0).sum()),
        "regular_ex_events_in_panel": int(ex.to_numpy().sum()),
    }
    return {"close": close, "exdiv": ex}, evy, diag


def _drop_basis_inconsistent(
    panels: dict[str, pd.DataFrame],
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """README amendment A1: the canonical us.stock panel over 2000-2026 FAILs its own unwaivable
    ``panel_field_basis_consistency`` check (open vs close adjustment basis) on a handful of
    names. Drop exactly those names (an outcome-blind data-quality exclusion read off the audit,
    before any signal or return is computed), then the caller re-runs the FULL panel audit."""
    dropped: list[str] = []
    for _ in range(50):
        chk = next(
            c for c in audit_panels(panels).checks if c.name == "panel_field_basis_consistency"
        )
        if chk.severity is not Severity.FAIL:
            break
        cols = [str(c) for c in chk.detail.get("columns", [])]
        if not cols:
            break
        dropped += cols
        panels = {f: p.drop(columns=cols, errors="ignore") for f, p in panels.items()}
    return panels, sorted(dropped)


def synthetic_bundle(
    *, effect_bp: float, seed: int = 11
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """XNYS 2000-2026, 300 names: 20% non-payers, 80% quarterly payers on one of three cycles.

    ``effect_bp`` > 0 plants the mechanism: in a payer's ex-month every session earns an extra
    ``effect_bp/21`` x (yield / median yield) bp (so the premium scales with dividend size ->
    the dose-response check has something to find). 0 = pure noise (+ a common market factor).
    """
    rng = np.random.default_rng(seed)
    sess = xnys_sessions()
    sess = sess[(sess >= pd.Timestamp(START)) & (sess <= pd.Timestamp("2026-06-30"))]
    idx = pd.DatetimeIndex(sess).tz_localize("UTC")
    n, m = len(idx), 300
    codes = [f"S{i:03d}" for i in range(m)]
    payer = rng.random(m) < 0.8
    cycle = rng.integers(0, 3, m)
    yld = np.where(payer, rng.uniform(0.005, 0.05, m), 0.0)  # annual yield
    month = idx.tz_convert(None).to_period("M")
    mon_num = np.asarray(month.month)
    ex = np.zeros((n, m))
    k = sessions_from_month_end(idx).to_numpy()
    for j in range(m):
        if not payer[j]:
            continue
        in_cycle = (mon_num - 1) % 3 == cycle[j]
        mid = in_cycle & (k == 10)  # one ex-date mid-month
        ex[mid, j] = 1.0
    in_ex_month = pd.DataFrame(ex, index=month).groupby(level=0).transform("max").to_numpy()
    mkt = rng.normal(0.0003, 0.01, n)
    eps = rng.normal(0.0, 0.015, (n, m))
    rel = np.where(yld > 0, yld / np.median(yld[yld > 0]), 0.0)
    ret = 0.9 * mkt[:, None] + eps + in_ex_month * (effect_bp / 1e4 / 21.0) * rel[None, :]
    close = pd.DataFrame(100 * np.cumprod(1 + ret, axis=0), index=idx, columns=codes)
    exdf = pd.DataFrame(ex, index=idx, columns=codes)
    evy = exdf * (yld / 4.0)[None, :]
    return {"close": close, "exdiv": exdf}, evy


# ============================================================================== evaluation ==
def _sharpe(r: pd.Series, ppy: int = PPY) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=ppy).sharpe)


def _ann(r: pd.Series) -> dict[str, float]:
    r = r.dropna()
    return {
        "sharpe": _sharpe(r),
        "ann_return": float(r.mean() * PPY) if len(r) else float("nan"),
        "ann_vol": float(r.std() * np.sqrt(PPY)) if len(r) > 1 else float("nan"),
        "years": len(r) / PPY,
    }


def _r(x: float | None, nd: int = 4) -> float | None:
    if x is None or not np.isfinite(x):
        return None
    return round(float(x), nd)


def _t(x: pd.Series) -> float:
    x = x.dropna()
    if len(x) < 3 or float(x.std(ddof=1)) == 0.0:
        return float("nan")
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def _full_path(bundle: dict[str, pd.DataFrame], fee_frac: float) -> tuple[pd.Series, pd.DataFrame]:
    """The fixed rule on the whole sample (nothing fitted -> a legitimate report-only view; it
    never enters the DSR). Same one-bar lag and turnover cost as the engine."""
    close = bundle["close"]
    w = _effective(bundle).shift(1).fillna(0.0)
    rets = close.pct_change(fill_method=None).fillna(0.0)
    dw = w.diff().abs()
    dw.iloc[0] = w.iloc[0].abs()
    return (w * rets).sum(axis=1) - dw.sum(axis=1) * fee_frac, w


def monthly_events(bundle: dict[str, pd.DataFrame], evyield: pd.DataFrame) -> pd.DataFrame:
    """One row per (target month M, eligible payer): M's month-end-to-month-end return (both
    month-end closes printed; gross), predicted flag, trailing-12m yield tercile at decision."""
    close = bundle["close"]
    idx = pd.DatetimeIndex(close.index)
    k = sessions_from_month_end(idx)
    me_idx = idx[(k == 0).to_numpy()]
    me_close = close.loc[me_idx]
    me_month = me_idx.tz_convert(None).to_period("M")
    me_close.index = me_month
    tmon = me_month + 1
    ex = bundle["exdiv"].reindex(index=idx, columns=close.columns).fillna(0.0)
    pred, payer = monthly_flags(ex, pd.PeriodIndex(tmon))
    ty = trailing_yield(
        evyield.reindex(index=idx, columns=close.columns).fillna(0.0), pd.PeriodIndex(tmon)
    )
    fwd = me_close.shift(-1) / me_close - 1.0  # row M-1 -> return over month M
    rows: list[pd.DataFrame] = []
    for m_prev, m in zip(me_month, tmon, strict=True):
        if m not in payer.index:
            continue
        live = me_close.loc[m_prev].notna()
        pay = payer.loc[m].reindex(close.columns).fillna(0.0) > 0
        elig = live & pay
        if elig.sum() < 20:
            continue
        r = fwd.loc[m_prev][elig]
        y = ty.loc[m].reindex(close.columns)[elig]
        frame = pd.DataFrame(
            {
                "month": m,
                "code": r.index,
                "ret": r.to_numpy(),
                "pred": (pred.loc[m].reindex(close.columns)[elig] > 0).to_numpy(),
                "yield": y.to_numpy(),
            }
        )
        frame["tercile"] = pd.qcut(frame["yield"].rank(method="first"), 3, labels=False)
        rows.append(frame.dropna(subset=["ret"]))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def _spread_stats(ev: pd.DataFrame) -> dict[str, Any]:
    if ev.empty:
        return {"n_months": 0}
    g = ev.groupby(["month", "pred"])["ret"].mean().unstack()
    if True not in g.columns or False not in g.columns:
        return {"n_months": 0}
    s = (g[True] - g[False]).dropna()
    allp = ev.groupby("month")["ret"].mean()
    tilt = (g[True] - allp.reindex(g.index)).dropna()
    return {
        "n_months": len(s),
        "spread_pred_minus_nonpred_bp_per_month": _r(float(s.mean()) * 1e4, 2),
        "spread_t": _r(_t(s), 2),
        "long_only_tilt_pred_minus_all_payers_bp": _r(float(tilt.mean()) * 1e4, 2),
        "long_only_tilt_t": _r(_t(tilt), 2),
        "frac_months_positive": _r(float((s > 0).mean()), 3),
    }


def dose_response(ev: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for t, name in ((0, "low_yield"), (1, "mid_yield"), (2, "high_yield")):
        sub = ev[ev["tercile"] == t]
        st = _spread_stats(sub)
        st["median_trailing_yield"] = _r(float(sub["yield"].median()), 4) if len(sub) else None
        out[name] = st
    hi = out["high_yield"].get("spread_pred_minus_nonpred_bp_per_month")
    lo = out["low_yield"].get("spread_pred_minus_nonpred_bp_per_month")
    out["high_minus_low_bp"] = _r(hi - lo, 2) if hi is not None and lo is not None else None
    # paired monthly difference of the two tercile spreads -> t-stat
    g = ev.groupby(["month", "tercile", "pred"])["ret"].mean().unstack()
    if True in g.columns and False in g.columns:
        sp = (g[True] - g[False]).unstack()
        if 0 in sp.columns and 2 in sp.columns:
            out["high_minus_low_t"] = _r(_t(sp[2] - sp[0]), 2)
    return out


def evaluate(
    bundle: dict[str, pd.DataFrame], evyield: pd.DataFrame, label: str, ledger: Path
) -> dict[str, Any]:
    fee_bps = cost_bps(MARKET, COST_SCENARIO)
    t0 = time.time()
    res = run_experiment(
        signal,
        bundle,
        family=FAMILY,
        stack=STACK,
        arm="strategy",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        construct=construct(),
        ledger_root=ledger,
        use_ledger_trials=False,  # new family: the honest count is passed explicitly
        exp_id=f"podAP_{ARM}_{label}",
    )
    print(f"run_experiment: {res.verdict} sharpe={res.sharpe:.3f} ({time.time() - t0:.0f}s)")
    oos: pd.Series = res.detail["oos_returns"]
    folds_obj = res.detail.get("folds")
    folds: list[dict[str, Any]] = []
    if folds_obj is not None:
        for (a, b), _sh in zip(folds_obj.spans, folds_obj.sharpes, strict=True):
            folds.append({"start": str(a.date()), "end": str(b.date()), **_ann(oos.loc[a:b])})
    fold_sr = [f["sharpe"] for f in folds]
    worst = float(np.nanmin(fold_sr)) if fold_sr and np.isfinite(fold_sr).any() else float("nan")

    eng = VectorEngine()
    embargo = max(LOOKBACK, HOLDING)
    r2, _, _ = eng.oos_returns(
        _effective, bundle, n_folds=N_FOLDS, embargo=embargo, fee=2 * fee_bps / 1e4
    )
    r1, w_oos, _ = eng.oos_returns(
        _effective, bundle, n_folds=N_FOLDS, embargo=embargo, fee=fee_bps / 1e4
    )
    r0, _, _ = eng.oos_returns(_effective, bundle, n_folds=N_FOLDS, embargo=embargo, fee=0.0)
    s2 = _sharpe(r2)

    full, w_full = _full_path(bundle, fee_bps / 1e4)
    full_gross, _ = _full_path(bundle, 0.0)
    active = full.loc[w_full.abs().sum(axis=1).gt(0).idxmax() :] if len(full) else full
    split = pd.Timestamp(REGIME_SPLIT, tz="UTC")
    pre, post = active.loc[active.index < split], active.loc[active.index >= split]
    per_year = {str(y): _r(_sharpe(v), 3) for y, v in active.groupby(active.index.year)}

    ev = monthly_events(bundle, evyield)
    spread_full = _spread_stats(ev)
    oos_start = oos.dropna().index.min()
    m_oos = pd.Period(oos_start.tz_convert(None), freq="M")
    m_split = pd.Period(REGIME_SPLIT[:7], freq="M")
    spread_regimes = {
        "pre_2013": _spread_stats(ev[ev["month"] < m_split]) if len(ev) else {},
        "post_2013": _spread_stats(ev[ev["month"] >= m_split]) if len(ev) else {},
        "oos_window": _spread_stats(ev[ev["month"] >= m_oos]) if len(ev) else {},
    }
    dose = dose_response(ev) if len(ev) else {}
    dose_oos = dose_response(ev[ev["month"] >= m_oos]) if len(ev) else {}

    # realized beta / factor share vs the EW PIT member basket (daily, OOS window)
    mkt = bundle["close"].pct_change(fill_method=None).mean(axis=1)
    common = oos.dropna().index
    o, mk = oos.reindex(common), mkt.reindex(common).fillna(0.0)
    beta = float(np.cov(o, mk)[0, 1] / np.var(mk, ddof=1)) if len(common) > 20 else float("nan")
    corr = float(o.corr(mk))
    resid = o - beta * mk

    # long-only tilt book (report-only, not charged, never run through run_experiment)
    w_long = _effective(bundle).clip(lower=0.0)
    gross_long = w_long.sum(axis=1).replace(0.0, np.nan)
    w_long = w_long.div(gross_long, axis=0).fillna(0.0)
    rets = bundle["close"].pct_change(fill_method=None).fillna(0.0)
    wl = w_long.shift(1).fillna(0.0)
    dwl = wl.diff().abs().fillna(0.0)
    long_only = ((wl * rets).sum(axis=1) - dwl.sum(axis=1) * fee_bps / 1e4).loc[common]
    long_excess = long_only - mkt.reindex(common).fillna(0.0)

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    hml = dose.get("high_minus_low_bp")
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.43": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_-0.5": bool(np.isfinite(worst) and worst >= WORST_FOLD_FLOOR),
        "P4_2x_cost_ge_0.28": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_regimes_both_positive": bool(_sharpe(pre) > 0 and _sharpe(post) > 0),
        "P6_dose_high_gt_low_yield": bool(hml is not None and hml > 0),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    return {
        "arm": ARM,
        "verdict": verdict,
        "verdict_label": (
            "research PASS — NOT confirmed until book_e2e_check passes"
            if verdict == "PASS"
            else "REJECT"
        ),
        "death_cause": _death_cause(failed, res, sharpe, n_oos, dsr_p, worst, s2, pre, post, dose),
        "criteria": crit,
        "failed_criteria": failed,
        "harness_verdict": res.verdict,
        "gates": [
            {"name": g.name, "severity": g.severity.value, "message": g.message} for g in res.gates
        ],
        "sharpe_5f_oos_net": _r(sharpe),
        "dsr_prob_k1": _r(dsr_p),
        "oos_span": [str(oos.dropna().index.min().date()), str(oos.dropna().index.max().date())],
        "oos_n_bars": n_oos,
        "oos_years": _r(n_oos / PPY, 2),
        "breakeven_sharpe_k1_oos_window": _r(
            breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY), 3
        ),
        "breakeven_sharpe_k1_admission_25y": ADMIT_BREAKEVEN,
        "folds": [{k: (_r(v) if isinstance(v, float) else v) for k, v in f.items()} for f in folds],
        "per_fold_oos_sharpe": [_r(x) for x in fold_sr],
        "worst_fold": _r(worst),
        "sharpe_oos_engine_1x_recheck": _r(_sharpe(r1)),
        "sharpe_2x_cost": _r(s2),
        "sharpe_gross_no_cost_oos": _r(_sharpe(r0)),
        "max_dd_oos": _r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": {k: _r(v) for k, v in _ann(oos).items()},
        "realized_beta_vs_ew_members_oos": _r(beta),
        "corr_vs_ew_members_oos": _r(corr),
        "factor_share_r2_ew_members_oos": _r(corr**2),
        "alpha_sharpe_after_beta_oos": _r(_sharpe(resid)),
        "turnover_sides_per_year_oos": _r(float(w_oos.diff().abs().sum(axis=1).mean()) * PPY, 1),
        "full_path_net": {k: _r(v) for k, v in _ann(active).items()},
        "full_path_gross": {
            k: _r(v) for k, v in _ann(full_gross.loc[active.index.min() :]).items()
        },
        "regime_pre_2013_net": {k: _r(v) for k, v in _ann(pre).items()},
        "regime_2013_end_net": {k: _r(v) for k, v in _ann(post).items()},
        "per_year_full_path_net_sharpe": per_year,
        "monthly_spread_gross_full": spread_full,
        "monthly_spread_gross_regimes": spread_regimes,
        "dose_response_full": dose,
        "dose_response_oos": dose_oos,
        "long_only_tilt_oos_report_only": {
            "net_sharpe": _r(_sharpe(long_only)),
            "excess_vs_ew_members_sharpe": _r(_sharpe(long_excess)),
            "excess_ann_return": _r(float(long_excess.mean()) * PPY),
            "charged": False,
        },
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps": fee_bps,
            "x2_one_way_bps": 2 * fee_bps,
        },
    }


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
) -> str | None:
    if not failed:
        return None
    parts: list[str] = []
    if "P1_harness_verdict_PASS" in failed:
        bad = [g.name for g in res.gates if g.severity is Severity.FAIL]
        be = breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY)
        parts.append(
            f"harness {res.verdict} on {bad}: OOS net Sharpe {sharpe:.2f} vs DSR breakeven "
            f"{be:.2f} at k={N_TRIALS} over {n_oos / PPY:.1f}y OOS (dsr p={dsr_p:.2f})"
        )
    if "P2_oos_sharpe_ge_0.43" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < admission breakeven {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_-0.5" in failed:
        parts.append(f"worst fold {worst:.2f} < {WORST_FOLD_FLOOR}")
    if "P4_2x_cost_ge_0.28" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < floor {ADMIT_FLOOR}")
    if "P5_regimes_both_positive" in failed:
        parts.append(f"regime split pre-2013 {_sharpe(pre):.2f} / 2013+ {_sharpe(post):.2f}")
    if "P6_dose_high_gt_low_yield" in failed:
        parts.append(f"dose-response high-minus-low yield {dose.get('high_minus_low_bp')} bp <= 0")
    return "; ".join(parts)


# =================================================================================== main ==
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAP_dividend_month",
        "ticket": "qs-2ytu.28",
        "family": FAMILY,
        "arm": ARM,
        "stack": STACK,
        "market": MARKET,
        "n_trials": N_TRIALS,
        "n_trials_charged_this_pod": N_TRIALS,
        "pre_registration": "research/pods/podAP_dividend_month/README.md",
    }
    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podAP_synth_"))
        controls: dict[str, Any] = {}
        for name, eff in (("positive_control", 40.0), ("negative_control_noise", 0.0)):
            bundle, evy = synthetic_bundle(effect_bp=eff)
            r = evaluate(bundle, evy, f"synthetic_{name}", tmp / "ledger")
            controls[name] = r
            print(
                f"== {name}: sharpe={r['sharpe_5f_oos_net']} 2x={r['sharpe_2x_cost']} "
                f"worst={r['worst_fold']} dsr={r['dsr_prob_k1']} "
                f"dose={r['dose_response_full'].get('high_minus_low_bp')} -> {r['verdict']}",
                flush=True,
            )
        result["controls"] = controls
        result["controls_ok"] = bool(
            controls["positive_control"]["verdict"] == "PASS"
            and controls["negative_control_noise"]["verdict"] == "REJECT"
        )
        result["verdict"] = "SYNTHETIC (controls only — not evidence)"
        out = HERE / "results_synthetic.json"
    else:
        try:
            bundle, evy, diag = load_real()
        except FileNotFoundError as exc:
            print(f"{exc} -- run on fornax; use --synthetic locally.")
            return 1
        print(f"panel: {diag}", flush=True)
        result["diagnostics"] = diag
        r = evaluate(bundle, evy, "us_sp500", LEDGER)
        result.update(r)
        out = HERE / "results_us_sp500.json"
        print(
            f"== {ARM}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
            f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k1']} "
            f"spread={r['monthly_spread_gross_full']} dose={r['dose_response_full']} "
            f"pre={r['regime_pre_2013_net']} post={r['regime_2013_end_net']} -> {r['verdict']} "
            f"({r['death_cause']})",
            flush=True,
        )
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
